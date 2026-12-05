"""Self-learning correction for Helios Oracle.

Pure Python (no Home Assistant imports) so it can be unit-tested.

Idea
----
Forecast errors caused by the weather are random and average out. Errors
caused by the site itself are *systematic*. Two kinds are learned apart:

* Direct sunlight (beam) is blocked by a tree, the neighbour's roof or a
  chimney only when the sun is in a certain spot. Beam errors go into a
  sky map (sun azimuth × sun elevation); each bin holds the ratio
  actual / predicted of the beam part.
* Diffuse light comes from the whole sky and is hardly affected by such
  obstacles. A single diffuse factor per plane catches the rest (soiling,
  a too optimistic kWp value, model bias on overcast days).

Every finished 15-minute slot, the measured energy is compared with the
raw forecast: with little direct light it updates the diffuse factor,
with plenty of direct light it updates the sky-map bin of the sun's
position (after taking the diffuse part out). A future interval with
direct share s is corrected by (1 − s) · diffuse + s · beam(sun).
Factors start at 1.0 and only move with enough evidence; old knowledge
fades with a configurable half-life, so the map follows the seasons.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

AZ_STEP = 10.0  # degrees per azimuth bin
EL_STEP = 5.0  # degrees per elevation bin
MIN_ELEVATION = 3.0  # below this: no learning, factor 1
FACTOR_MIN = 0.05
FACTOR_MAX = 2.0
SAMPLE_RATIO_CAP = 2.0  # one sample may count at most 2× the prediction
NEIGHBOUR_WEIGHT = 0.25
PRIOR_WH_PER_KWP = 100.0  # evidence (Wh per kWp) it takes to move halfway away from 1.0
DAILY_HISTORY_DAYS = 31
SLOT = timedelta(minutes=15)
DATA_VERSION = 2  # 2 = separate beam map + diffuse factor
BEAM_MIN_SHARE = 0.35  # at least this much direct light → learn the sky map
DIFFUSE_MAX_SHARE = 0.2  # at most this much direct light → learn the diffuse factor


def _bin_index(azimuth: float, elevation: float) -> tuple[int, int]:
    return int((azimuth % 360.0) // AZ_STEP), int(max(elevation, 0.0) // EL_STEP)


def _key(az_idx: int, el_idx: int) -> str:
    return f"{az_idx}_{el_idx}"


@dataclass(slots=True)
class _Bin:
    actual: float = 0.0  # Wh (decayed)
    predicted: float = 0.0  # Wh (decayed)
    updated: float = 0.0  # unix time of last decay


@dataclass(slots=True)
class PlaneLearner:
    """Learned correction map and accuracy history for one plane."""

    kwp: float
    half_life_days: float = 30.0
    bins: dict[str, _Bin] = field(default_factory=dict)
    diffuse: _Bin = field(default_factory=_Bin)
    samples: int = 0
    daily: dict[str, list[float]] = field(default_factory=dict)  # date → [raw, forecast, actual] Wh

    # ---- correction map -------------------------------------------------

    def _decay(self, item: _Bin, now: float) -> tuple[float, float]:
        if item.updated <= 0 or now <= item.updated:
            return item.actual, item.predicted
        factor = 0.5 ** ((now - item.updated) / (self.half_life_days * 86400.0))
        return item.actual * factor, item.predicted * factor

    @property
    def prior_wh(self) -> float:
        return max(self.kwp, 0.1) * PRIOR_WH_PER_KWP

    def factor(self, azimuth: float, elevation: float, now: datetime) -> float:
        """Correction factor for a sun position (1.0 = no correction)."""
        if elevation < MIN_ELEVATION or not self.bins:
            return 1.0
        ts = now.timestamp()
        az_idx, el_idx = _bin_index(azimuth, elevation)
        n_az = int(360.0 // AZ_STEP)
        actual = predicted = 0.0
        for d_az in (-1, 0, 1):
            for d_el in (-1, 0, 1):
                item = self.bins.get(_key((az_idx + d_az) % n_az, el_idx + d_el))
                if item is None:
                    continue
                weight = 1.0 if d_az == 0 and d_el == 0 else NEIGHBOUR_WEIGHT
                a, p = self._decay(item, ts)
                actual += weight * a
                predicted += weight * p
        prior = self.prior_wh
        return min(max((actual + prior) / (predicted + prior), FACTOR_MIN), FACTOR_MAX)

    def diffuse_factor(self, now: datetime) -> float:
        """Correction for diffuse light (whole plane, independent of the sun's position)."""
        a, p = self._decay(self.diffuse, now.timestamp())
        prior = self.prior_wh
        return min(max((a + prior) / (p + prior), FACTOR_MIN), FACTOR_MAX)

    def multiplier(self, azimuth: float, elevation: float, beam_share: float, now: datetime) -> float:
        """Total correction for an interval with the given direct-light share."""
        share = min(max(beam_share, 0.0), 1.0)
        return (1.0 - share) * self.diffuse_factor(now) + share * self.factor(azimuth, elevation, now)

    def _accumulate(self, item: _Bin, predicted_wh: float, actual_wh: float, ts: float) -> None:
        actual_wh = min(max(actual_wh, 0.0), predicted_wh * SAMPLE_RATIO_CAP)
        a, p = self._decay(item, ts)
        item.actual, item.predicted, item.updated = a + actual_wh, p + predicted_wh, ts

    def add_sample(
        self,
        azimuth: float,
        elevation: float,
        predicted_wh: float,
        actual_wh: float,
        now: datetime,
        beam_share: float = 1.0,
    ) -> bool:
        """Learn from one finished slot. Returns True if the sample was used."""
        if elevation < MIN_ELEVATION or predicted_wh <= 0:
            return False
        ts = now.timestamp()
        if beam_share <= DIFFUSE_MAX_SHARE:
            self._accumulate(self.diffuse, predicted_wh, actual_wh, ts)
        elif beam_share >= BEAM_MIN_SHARE:
            diffuse_wh = predicted_wh * (1.0 - beam_share)
            beam_actual = actual_wh - diffuse_wh * self.diffuse_factor(now)
            key = _key(*_bin_index(azimuth, elevation))
            self._accumulate(self.bins.setdefault(key, _Bin()), predicted_wh * beam_share, beam_actual, ts)
        else:
            return False  # mixed light: says little about either part
        self.samples += 1
        return True

    def reset(self) -> None:
        self.bins.clear()
        self.diffuse = _Bin()
        self.samples = 0
        self.daily.clear()

    def sky_map(self, now: datetime) -> dict[str, float]:
        """Learned factor per bin ("azimuth_elevation" in degrees → factor) for cards/diagnostics."""
        result = {}
        prior = self.prior_wh
        for key, item in self.bins.items():
            a, p = self._decay(item, now.timestamp())
            az_idx, el_idx = (int(x) for x in key.split("_"))
            result[f"{int(az_idx * AZ_STEP)}_{int(el_idx * EL_STEP)}"] = round(
                min(max((a + prior) / (p + prior), FACTOR_MIN), FACTOR_MAX), 3
            )
        return result

    def cells(self, now: datetime) -> list[tuple[float, float, float, float]]:
        """Per bin: (azimuth start, elevation start, factor, confidence 0..1) for drawing the sky map."""
        result = []
        prior = self.prior_wh
        for key, item in self.bins.items():
            a, p = self._decay(item, now.timestamp())
            if p <= 0:
                continue
            az_idx, el_idx = (int(x) for x in key.split("_"))
            factor = min(max((a + prior) / (p + prior), FACTOR_MIN), FACTOR_MAX)
            result.append((az_idx * AZ_STEP, el_idx * EL_STEP, factor, p / (p + prior)))
        return result

    # ---- accuracy history ----------------------------------------------

    def add_daily(self, day: str, raw_wh: float, forecast_wh: float, actual_wh: float) -> None:
        entry = self.daily.setdefault(day, [0.0, 0.0, 0.0])
        entry[0] += raw_wh
        entry[1] += forecast_wh
        entry[2] += actual_wh
        if len(self.daily) > DAILY_HISTORY_DAYS:
            for old in sorted(self.daily)[: len(self.daily) - DAILY_HISTORY_DAYS]:
                del self.daily[old]

    def daily_error(self, day: str, raw: bool = False) -> float | None:
        """Forecast error of a day in % of actual energy (positive = forecast too high)."""
        entry = self.daily.get(day)
        if not entry or entry[2] < 50.0:  # less than 50 Wh produced: not meaningful
            return None
        forecast = entry[0] if raw else entry[1]
        return (forecast - entry[2]) / entry[2] * 100.0

    # ---- persistence ----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": DATA_VERSION,
            "samples": self.samples,
            "diffuse": [round(self.diffuse.actual, 2), round(self.diffuse.predicted, 2), self.diffuse.updated],
            "bins": {k: [round(b.actual, 2), round(b.predicted, 2), b.updated] for k, b in self.bins.items()},
            "daily": {k: [round(v, 1) for v in vals] for k, vals in self.daily.items()},
        }

    @classmethod
    def from_dict(cls, kwp: float, half_life_days: float, data: dict[str, Any] | None) -> PlaneLearner:
        learner = cls(kwp=kwp, half_life_days=half_life_days)
        if not data:
            return learner
        learner.daily = {k: [float(x) for x in v] for k, v in (data.get("daily") or {}).items()}
        if data.get("v") != DATA_VERSION:
            return learner  # older map mixed direct and diffuse light: start the map fresh, keep history
        learner.samples = int(data.get("samples", 0))
        for key, (actual, predicted, updated) in (data.get("bins") or {}).items():
            learner.bins[key] = _Bin(float(actual), float(predicted), float(updated))
        if diffuse := data.get("diffuse"):
            learner.diffuse = _Bin(*(float(x) for x in diffuse))
        return learner


def slot_floor(when: datetime) -> datetime:
    """Start of the 15-minute slot containing ``when``."""
    return when.replace(minute=when.minute - when.minute % 15, second=0, microsecond=0)


@dataclass(slots=True)
class PowerIntegrator:
    """Integrates a power signal (left Riemann sum) into finished 15-minute slots."""

    value: float | None = None
    time: datetime | None = None
    slot_start: datetime | None = None
    energy: float = 0.0  # Wh in current slot
    covered: float = 0.0  # seconds with a known value in current slot
    finished: list[tuple[datetime, float, float]] = field(default_factory=list)

    def update(self, now: datetime, watts: float | None) -> None:
        """New measurement (None = unavailable)."""
        self.advance(now)
        self.value = None if watts is None else max(watts, 0.0)

    def advance(self, now: datetime) -> None:
        """Integrate the current value up to ``now`` and close finished slots."""
        if self.time is None or self.slot_start is None:
            self.time, self.slot_start = now, slot_floor(now)
            return
        t = self.time
        while True:
            slot_end = self.slot_start + SLOT
            seg_end = min(now, slot_end)
            if self.value is not None and seg_end > t:
                seconds = (seg_end - t).total_seconds()
                self.energy += self.value * seconds / 3600.0
                self.covered += seconds
            if now < slot_end:
                break
            self.finished.append((self.slot_start, self.energy, self.covered))
            self.slot_start, self.energy, self.covered, t = slot_end, 0.0, 0.0, slot_end
            if len(self.finished) > 8:  # long gap (e.g. HA paused) – keep only recent slots
                self.finished = self.finished[-8:]
        self.time = now

    def pop_finished(self) -> list[tuple[datetime, float, float]]:
        done, self.finished = self.finished, []
        return done


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)
