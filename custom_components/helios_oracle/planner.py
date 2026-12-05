"""Energy planning helpers for Helios Oracle: load profile, battery, best time window.

Pure Python (no Home Assistant imports) so it can be unit-tested.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .forecast import ForecastResult, Interval

SLOTS_PER_DAY = 96
BATTERY_EFFICIENCY = 0.95  # one way (charge or discharge)

LoadFn = Callable[["Interval"], float]  # mean household load in W during an interval


@dataclass(slots=True)
class LoadProfile:
    """Typical household load per local 15-minute slot of the day, learned with exponential smoothing."""

    half_life_days: float = 14.0
    watts: list[float | None] = field(default_factory=lambda: [None] * SLOTS_PER_DAY)

    @property
    def alpha(self) -> float:
        # one sample per slot and day → reach half weight after half_life_days samples
        return 1.0 - 0.5 ** (1.0 / max(self.half_life_days, 1.0))

    def add(self, slot: int, watts: float) -> None:
        old = self.watts[slot % SLOTS_PER_DAY]
        watts = max(watts, 0.0)
        self.watts[slot % SLOTS_PER_DAY] = watts if old is None else old + self.alpha * (watts - old)

    def value(self, slot: int, fallback: float) -> float:
        value = self.watts[slot % SLOTS_PER_DAY]
        return fallback if value is None else value

    @property
    def learned_slots(self) -> int:
        return sum(1 for w in self.watts if w is not None)

    def to_dict(self) -> dict[str, Any]:
        return {"watts": [None if w is None else round(w, 1) for w in self.watts]}

    @classmethod
    def from_dict(cls, half_life_days: float, data: dict[str, Any] | None) -> LoadProfile:
        profile = cls(half_life_days=half_life_days)
        values = (data or {}).get("watts") or []
        if len(values) == SLOTS_PER_DAY:
            profile.watts = [None if w is None else float(w) for w in values]
        return profile


def _overlap_hours(item: Interval, start: datetime, end: datetime) -> float:
    return max((min(item.end, end) - max(item.start, start)).total_seconds(), 0.0) / 3600.0


def surplus_between(pv: ForecastResult, load: LoadFn, start: datetime, end: datetime) -> float:
    """Expected PV energy above the household load (Wh) between two instants."""
    total = 0.0
    for item in pv.intervals:
        if item.end <= start or item.start >= end:
            continue
        total += max(item.watts - load(item), 0.0) * _overlap_hours(item, start, end)
    return total


@dataclass(frozen=True, slots=True)
class Window:
    start: datetime
    end: datetime
    pv_wh: float
    surplus_wh: float


def best_window(
    pv: ForecastResult, load: LoadFn, start: datetime, end: datetime, hours: float
) -> Window | None:
    """The block of ``hours`` within [start, end) with the most surplus (ties: most PV).

    Candidates start on interval boundaries; returns None if no sun is expected.
    """
    items = [item for item in pv.intervals if item.end > start and item.start < end]
    if not items:
        return None
    length = timedelta(hours=hours)
    best: Window | None = None
    for item in items:
        w_start = max(item.start, start)
        w_end = w_start + length
        if w_end > end:
            break
        pv_wh = pv.energy_between(w_start, w_end)
        if pv_wh <= 0:
            continue
        surplus = surplus_between(pv, load, w_start, w_end)
        if best is None or (surplus, pv_wh) > (best.surplus_wh, best.pv_wh):
            best = Window(w_start, w_end, pv_wh, surplus)
    return best


@dataclass(frozen=True, slots=True)
class BatteryPlan:
    full_at: datetime | None  # None: not full within the horizon
    soc_curve: list[tuple[datetime, float]]  # (time, %) at interval ends


def simulate_battery(
    pv: ForecastResult,
    load: LoadFn,
    now: datetime,
    soc_percent: float,
    capacity_wh: float,
    max_power_w: float,
    horizon_end: datetime,
    full_percent: float = 100.0,
) -> BatteryPlan:
    """Charge with PV above the load and discharge to cover the load, from now until ``horizon_end``."""
    capacity = max(capacity_wh, 1.0)
    target = capacity * min(max(full_percent, 1.0), 100.0) / 100.0
    soc = capacity * min(max(soc_percent, 0.0), 100.0) / 100.0
    if soc >= target:
        return BatteryPlan(now, [(now, soc / capacity * 100.0)])
    limit = max_power_w if max_power_w > 0 else float("inf")
    curve: list[tuple[datetime, float]] = []
    for item in pv.intervals:
        if item.end <= now or item.start >= horizon_end:
            continue
        seg_start, seg_end = max(item.start, now), min(item.end, horizon_end)
        hours = (seg_end - seg_start).total_seconds() / 3600.0
        if hours <= 0:
            continue
        net = item.watts - load(item)
        if net > 0:
            power = min(net, limit) * BATTERY_EFFICIENCY
            if soc + power * hours >= target:
                reached = seg_start + timedelta(hours=(target - soc) / power)
                curve.append((reached, target / capacity * 100.0))
                return BatteryPlan(reached, curve)
            soc += power * hours
        else:
            soc = max(soc - min(-net, limit) / BATTERY_EFFICIENCY * hours, 0.0)
        curve.append((seg_end, soc / capacity * 100.0))
    return BatteryPlan(None, curve)
