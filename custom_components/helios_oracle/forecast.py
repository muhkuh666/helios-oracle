"""PV model and time-series helpers for Helios Oracle.

Pure Python on purpose (no Home Assistant imports) so it can be unit-tested
and later reused by the self-learning correction.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from math import asin, atan2, cos, degrees, radians, sin, tan
from typing import Any

STC_IRRADIANCE = 1000.0  # W/m²
STC_TEMPERATURE = 25.0  # °C
# Faiman cell-temperature model (typical open-rack values)
FAIMAN_U0 = 25.0  # W/(m²·K)
FAIMAN_U1 = 6.84  # W·s/(m³·K)


@dataclass(frozen=True, slots=True)
class PlaneConfig:
    """One PV plane (module field with a single orientation)."""

    name: str
    tilt: float  # 0 = flat, 90 = vertical
    azimuth: float  # compass: 0 = N, 90 = E, 180 = S, 270 = W
    kwp: float
    inverter_kw: float = 0.0  # 0 = no clipping
    losses: float = 14.0  # system losses in %
    temp_coeff: float = -0.35  # power temperature coefficient in %/K
    correction: float = 100.0  # manual correction factor in %

    @property
    def open_meteo_azimuth(self) -> float:
        """Convert compass azimuth to Open-Meteo convention (0 = S, -90 = E, 90 = W)."""
        value = (self.azimuth - 180.0) % 360.0
        return value - 360.0 if value > 180.0 else value

    @classmethod
    def from_mapping(cls, name: str, data: Mapping[str, Any]) -> PlaneConfig:
        """Build from config-subentry data."""
        return cls(
            name=name,
            tilt=float(data["tilt"]),
            azimuth=float(data["azimuth"]),
            kwp=float(data["kwp"]),
            inverter_kw=float(data.get("inverter_kw", 0.0)),
            losses=float(data.get("losses", 14.0)),
            temp_coeff=float(data.get("temp_coeff", -0.35)),
            correction=float(data.get("correction", 100.0)),
        )


@dataclass(frozen=True, slots=True)
class Interval:
    """Mean power over [start, end)."""

    start: datetime
    end: datetime
    watts: float
    beam: float = 1.0  # share of direct (beam) light in the plane's irradiance, 0..1
    snow: bool = False  # snow on the ground (modules possibly covered) → no learning


def plane_power(
    plane: PlaneConfig,
    gti: float | None,
    t_air: float | None,
    wind: float | None,
    clip: bool = True,
) -> float:
    """AC power in W for one plane from tilted irradiance, air temperature and wind."""
    if gti is None or gti <= 0 or plane.kwp <= 0:
        return 0.0
    t_air = 15.0 if t_air is None else t_air
    wind = 1.0 if wind is None else max(wind, 0.0)
    t_cell = t_air + gti / (FAIMAN_U0 + FAIMAN_U1 * wind)
    temp_factor = 1.0 + plane.temp_coeff / 100.0 * (t_cell - STC_TEMPERATURE)
    watts = (
        gti
        / STC_IRRADIANCE
        * plane.kwp
        * 1000.0
        * temp_factor
        * (1.0 - plane.losses / 100.0)
        * plane.correction
        / 100.0
    )
    if clip:
        watts = clip_power(plane, watts)
    return max(watts, 0.0)


def clip_power(plane: PlaneConfig, watts: float) -> float:
    """Apply the plane's inverter limit."""
    if plane.inverter_kw > 0:
        return min(watts, plane.inverter_kw * 1000.0)
    return watts


def sun_position(when: datetime, latitude: float, longitude: float) -> tuple[float, float]:
    """Approximate sun position (±0.5°): (compass azimuth 0 = N / 90 = E, elevation in degrees)."""
    n = when.timestamp() / 86400.0 + 2440587.5 - 2451545.0  # days since J2000
    mean_lon = (280.460 + 0.9856474 * n) % 360.0
    anomaly = radians((357.528 + 0.9856003 * n) % 360.0)
    ecl_lon = radians(mean_lon + 1.915 * sin(anomaly) + 0.020 * sin(2 * anomaly))
    obliquity = radians(23.439 - 0.0000004 * n)
    right_asc = atan2(cos(obliquity) * sin(ecl_lon), cos(ecl_lon))
    declination = asin(sin(obliquity) * sin(ecl_lon))
    gmst_hours = (18.697374558 + 24.06570982441908 * n) % 24.0
    hour_angle = radians(gmst_hours * 15.0 + longitude) - right_asc
    lat = radians(latitude)
    elevation = asin(sin(lat) * sin(declination) + cos(lat) * cos(declination) * cos(hour_angle))
    azimuth = atan2(-sin(hour_angle), cos(lat) * tan(declination) - sin(lat) * cos(hour_angle))
    return degrees(azimuth) % 360.0, degrees(elevation)


def apply_correction(
    plane: PlaneConfig,
    raw: ForecastResult,
    factor_fn: Callable[[Interval], float] | None = None,
) -> ForecastResult:
    """Corrected, clipped series from an unclipped raw series."""
    return ForecastResult(
        [
            Interval(
                item.start,
                item.end,
                max(clip_power(plane, item.watts * (factor_fn(item) if factor_fn and item.watts > 0 else 1.0)), 0.0),
                item.beam,
                item.snow,
            )
            for item in raw.intervals
        ]
    )


Row = tuple[datetime, datetime, float | None, float | None, float | None, float | None, float | None]
# start, end, gti, temperature, wind, dni, snow depth (m)

SNOW_PRESENT = 0.01  # m of snow on the ground: pause learning
SNOW_COVER = 0.02  # m of snow and frost: modules assumed (partly) covered


def _hourly_snow(payload: Mapping[str, Any]) -> dict[int, float]:
    """Snow depth per hour (key = unix time of the hour's end)."""
    hourly = payload.get("hourly") or {}
    return {
        int(stamp): float(depth)
        for stamp, depth in zip(hourly.get("time") or [], hourly.get("snow_depth") or [], strict=False)
        if depth is not None
    }


def _rows_from_block(block: Mapping[str, Any], step: timedelta, snow: Mapping[int, float] | None = None) -> list[Row]:
    times = block.get("time") or []
    count = len(times)

    def col(name: str) -> list[Any]:
        values = list(block.get(name) or [])
        return values + [None] * (count - len(values))

    gti, temp, wind, dni = (
        col(name)
        for name in ("global_tilted_irradiance", "temperature_2m", "wind_speed_10m", "direct_normal_irradiance")
    )
    rows = []
    for i, stamp in enumerate(times):
        # Open-Meteo radiation values are means over the *preceding* step.
        end = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
        depth = None
        if snow:
            hour_end = int(stamp) + (-int(stamp)) % 3600  # value of the hour this step belongs to
            depth = snow.get(hour_end)
        rows.append((end - step, end, gti[i], temp[i], wind[i], dni[i], depth))
    return rows


def parse_open_meteo(payload: Mapping[str, Any]) -> list[Row]:
    """Extract (start, end, gti, temp, wind, dni) rows; prefer 15-minutely data, fall back to hourly.

    Expects the request to use ``timeformat=unixtime``.
    """
    for name, step in (("minutely_15", timedelta(minutes=15)), ("hourly", timedelta(hours=1))):
        block = payload.get(name)
        if not block:
            continue
        values = block.get("global_tilted_irradiance") or []
        if not any(v is not None for v in values):
            continue
        return _rows_from_block(block, step, _hourly_snow(payload))
    raise ValueError("Open-Meteo response contains no global_tilted_irradiance data")


def incidence_cos(plane: PlaneConfig, sun_azimuth: float, sun_elevation: float) -> float:
    """Cosine of the angle between the sun and the plane's normal (≤ 0: sun behind the plane)."""
    el, tilt = radians(sun_elevation), radians(plane.tilt)
    return sin(el) * cos(tilt) + cos(el) * sin(tilt) * cos(radians(sun_azimuth - plane.azimuth))


def beam_share(
    plane: PlaneConfig, gti: float | None, dni: float | None, sun_azimuth: float, sun_elevation: float
) -> float:
    """Share of direct sunlight in the irradiance on the plane (rest = diffuse sky + ground)."""
    if not gti or gti <= 0 or dni is None or sun_elevation <= 0:
        return 0.0
    beam = max(dni, 0.0) * max(incidence_cos(plane, sun_azimuth, sun_elevation), 0.0)
    return min(max(beam / gti, 0.0), 1.0)


SunFn = Callable[[datetime], tuple[float, float]]


def build_series(
    plane: PlaneConfig,
    payload: Mapping[str, Any],
    clip: bool = True,
    sun: SunFn | None = None,
    snow_factor: float | None = None,
) -> ForecastResult:
    """Turn one Open-Meteo response into a power series for a plane.

    ``clip=False`` gives the raw series the self-learning correction works on.
    With ``sun`` (and DNI in the response) every interval also gets its direct-light share.
    With ``snow_factor`` the output is scaled down while snow probably covers the modules.
    """
    intervals = []
    for start, end, gti, temp, wind, dni, depth in parse_open_meteo(payload):
        share = 1.0
        if sun is not None and dni is not None:
            share = beam_share(plane, gti, dni, *sun(start + (end - start) / 2))
        watts = plane_power(plane, gti, temp, wind, clip=clip)
        if snow_factor is not None and depth is not None and depth >= SNOW_COVER and (temp if temp is not None else 0.0) <= 1.0:
            watts *= snow_factor
        intervals.append(Interval(start, end, watts, share, depth is not None and depth >= SNOW_PRESENT))
    return ForecastResult(intervals)


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def ensemble_ratios(payload: Mapping[str, Any], variable: str = "shortwave_radiation") -> dict[datetime, tuple[float, float]]:
    """P10/mean and P90/mean of the ensemble per hour (key = start of the hour, UTC).

    Members come as ``variable`` and ``variable_memberNN``; hours with almost no light are left out.
    """
    hourly = payload.get("hourly") or {}
    columns = [v for k, v in hourly.items() if k == variable or k.startswith(f"{variable}_member")]
    ratios: dict[datetime, tuple[float, float]] = {}
    if len(columns) < 3:
        return ratios
    for i, stamp in enumerate(hourly.get("time") or []):
        values = [float(col[i]) for col in columns if i < len(col) and col[i] is not None]
        if len(values) < 3:
            continue
        mean = sum(values) / len(values)
        if mean < 10.0:
            continue
        start = datetime.fromtimestamp(int(stamp), tz=timezone.utc) - timedelta(hours=1)
        ratios[start] = (
            min(max(_percentile(values, 0.1) / mean, 0.0), 1.0),
            min(max(_percentile(values, 0.9) / mean, 1.0), 3.0),
        )
    return ratios


def apply_band(
    series: ForecastResult, ratios: Mapping[datetime, tuple[float, float]], limit_w: float = 0.0
) -> tuple[ForecastResult, ForecastResult]:
    """Pessimistic (P10) and optimistic (P90) versions of a series."""
    low, high = [], []
    for item in series.intervals:
        lo, hi = ratios.get(item.start.replace(minute=0, second=0, microsecond=0), (1.0, 1.0))
        top = item.watts * hi
        if limit_w > 0:
            top = min(top, limit_w)
        low.append(Interval(item.start, item.end, item.watts * lo, item.beam, item.snow))
        high.append(Interval(item.start, item.end, max(top, item.watts), item.beam, item.snow))
    return ForecastResult(low), ForecastResult(high)


def combine(results: Iterable[ForecastResult], ac_limit_kw: float = 0.0) -> ForecastResult:
    """Sum several plane series (same model → same time grid) and apply a total AC limit."""
    buckets: dict[datetime, list[Any]] = {}
    for result in results:
        for item in result.intervals:
            bucket = buckets.setdefault(item.start, [item.end, 0.0])
            bucket[1] += item.watts
    limit = ac_limit_kw * 1000.0 if ac_limit_kw and ac_limit_kw > 0 else None
    return ForecastResult(
        [
            Interval(start, end, min(watts, limit) if limit is not None else watts)
            for start, (end, watts) in buckets.items()
        ]
    )


@dataclass(slots=True)
class ForecastResult:
    """A sorted power time series with query helpers."""

    intervals: list[Interval] = field(default_factory=list)
    _starts: list[datetime] = field(init=False, repr=False, default_factory=list)

    def __post_init__(self) -> None:
        self.intervals.sort(key=lambda item: item.start)
        self._starts = [item.start for item in self.intervals]

    def power_at(self, when: datetime) -> float:
        """Mean power (W) of the interval containing ``when``."""
        idx = bisect_right(self._starts, when) - 1
        if idx >= 0 and self.intervals[idx].end > when:
            return self.intervals[idx].watts
        return 0.0

    def energy_between(self, start: datetime, end: datetime) -> float:
        """Energy in Wh between two instants (partial intervals are prorated)."""
        if end <= start:
            return 0.0
        total = 0.0
        idx = max(bisect_right(self._starts, start) - 1, 0)
        for item in self.intervals[idx:]:
            if item.start >= end:
                break
            overlap = (min(item.end, end) - max(item.start, start)).total_seconds()
            if overlap > 0:
                total += item.watts * overlap / 3600.0
        return total

    def peak_between(self, start: datetime, end: datetime) -> tuple[float, datetime | None]:
        """Highest mean power and the midpoint of its interval within [start, end)."""
        best: Interval | None = None
        for item in self.intervals:
            if item.start < start or item.start >= end:
                continue
            if best is None or item.watts > best.watts:
                best = item
        if best is None or best.watts <= 0:
            return 0.0, None
        return best.watts, best.start + (best.end - best.start) / 2

    def beam_between(self, start: datetime, end: datetime) -> float:
        """Energy-weighted direct-light share between two instants."""
        weighted = total = 0.0
        for item in self.intervals:
            overlap = (min(item.end, end) - max(item.start, start)).total_seconds()
            if overlap > 0 and item.watts > 0:
                weighted += item.beam * item.watts * overlap
                total += item.watts * overlap
        return weighted / total if total > 0 else 0.0

    def snow_between(self, start: datetime, end: datetime) -> bool:
        return any(item.snow for item in self.intervals if item.end > start and item.start < end)

    def window(self, start: datetime, end: datetime) -> list[Interval]:
        """Intervals that start within [start, end)."""
        return [item for item in self.intervals if start <= item.start < end]

    def hourly_wh(self) -> dict[datetime, float]:
        """Energy per full UTC hour (key = hour start), as needed by the energy dashboard."""
        hours: dict[datetime, float] = {}
        for item in self.intervals:
            hour = item.start.replace(minute=0, second=0, microsecond=0)
            hours[hour] = hours.get(hour, 0.0) + item.watts * (item.end - item.start).total_seconds() / 3600.0
        return hours

    @property
    def last_end(self) -> datetime | None:
        """End of the forecast horizon."""
        return self.intervals[-1].end if self.intervals else None
