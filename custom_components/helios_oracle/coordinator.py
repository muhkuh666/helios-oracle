"""Data update coordinator for Helios Oracle (forecast + self-learning)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_URL,
    API_VARIABLES,
    CLIP_MARGIN,
    CONF_AC_LIMIT,
    CONF_ACTUAL_SENSOR,
    CONF_BAND,
    CONF_SNOW,
    CONF_API_KEY,
    CONF_BASE_LOAD,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_LOAD_SENSOR,
    CONF_SOC_FULL,
    CONF_SOC_MIN,
    CONF_WINDOW_HOURS,
    CONF_FORECAST_DAYS,
    CONF_HALF_LIFE,
    CONF_LEARNING,
    CONF_MODEL,
    CONF_UPDATE_INTERVAL,
    CUSTOMER_API_URL,
    CUSTOMER_ENSEMBLE_URL,
    DEFAULT_OPTIONS,
    DOMAIN,
    ENSEMBLE_MAX_AGE,
    ENSEMBLE_MODELS,
    ENSEMBLE_URL,
    HOURLY_EXTRA,
    LOGGER,
    MIN_COVERAGE,
    MIN_POWER_SHARE,
    SAVE_DELAY,
    SNOW_FACTOR,
    STALE_AFTER,
    STORAGE_VERSION,
    SUBENTRY_PLANE,
)
from .forecast import (
    ForecastResult,
    Interval,
    PlaneConfig,
    apply_band,
    apply_correction,
    build_series,
    combine,
    ensemble_ratios,
    sun_position,
)
from .learning import SLOT, PlaneLearner, PowerIntegrator, slot_floor
from .planner import (
    BatteryPlan,
    LoadProfile,
    PlanSlot,
    Window,
    best_window,
    plan_modes,
    simulate_battery,
    surplus_between,
)

type HeliosOracleConfigEntry = ConfigEntry[HeliosOracleCoordinator]

POWER_UNITS = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}


class OpenMeteoError(Exception):
    """Open-Meteo returned an error."""


@dataclass(slots=True)
class HeliosOracleData:
    """Forecast for the whole site and every plane."""

    total: ForecastResult
    planes: dict[str, ForecastResult]  # corrected + clipped, key = subentry_id
    raw: dict[str, ForecastResult]  # physical model only, unclipped
    fetched_at: datetime
    model: str
    low: ForecastResult | None = None  # pessimistic (P10) total
    high: ForecastResult | None = None  # optimistic (P90) total


def storage_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}"


def state_to_watts(state: State | None) -> float | None:
    """Power sensor state → W (supports W / kW / MW)."""
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    return max(value * POWER_UNITS.get(state.attributes.get("unit_of_measurement", "W"), 1.0), 0.0)


class HeliosOracleCoordinator(DataUpdateCoordinator[HeliosOracleData]):
    """Fetches Open-Meteo irradiance, runs the PV model and learns from actual production."""

    config_entry: HeliosOracleConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> None:
        self.options: dict[str, Any] = {**DEFAULT_OPTIONS, **entry.options}
        super().__init__(
            hass,
            LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(minutes=int(self.options[CONF_UPDATE_INTERVAL])),
        )
        self._session = async_get_clientsession(hass)
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, storage_key(entry.entry_id))
        self._stored: dict[str, Any] = {}
        self.learners: dict[str, PlaneLearner] = {}
        self._integrators: dict[str, PowerIntegrator] = {}
        self._sensor_planes: dict[str, list[str]] = {}
        self._curtailed: set[datetime] = set()
        self.load_profile = LoadProfile()
        self._load_integrator: PowerIntegrator | None = None
        self._ensemble: dict[datetime, tuple[float, float]] = {}
        self._ensemble_at: datetime | None = None
        self._ensemble_model: str | None = None

    # ------------------------------------------------------------------ setup

    @property
    def planes(self) -> dict[str, PlaneConfig]:
        """Configured planes keyed by subentry id."""
        return {
            subentry_id: PlaneConfig.from_mapping(subentry.title, subentry.data)
            for subentry_id, subentry in self.config_entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_PLANE
        }

    @property
    def learning_enabled(self) -> bool:
        return bool(self.options[CONF_LEARNING])

    def actual_sensor(self, subentry_id: str) -> str | None:
        subentry = self.config_entry.subentries.get(subentry_id)
        return subentry.data.get(CONF_ACTUAL_SENSOR) if subentry else None

    @property
    def load_sensor(self) -> str | None:
        return self.options.get(CONF_LOAD_SENSOR) or None

    @property
    def soc_sensor(self) -> str | None:
        return self.options.get(CONF_BATTERY_SOC) or None

    def soc_percent(self) -> float | None:
        state = self.hass.states.get(self.soc_sensor) if self.soc_sensor else None
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    async def async_setup_learning(self) -> None:
        """Load the learned data and start following the actual power and load sensors."""
        stored = await self._store.async_load() or {}
        self._stored = stored.get("planes", {})
        self.load_profile = LoadProfile.from_dict(14.0, stored.get("load"))
        half_life = float(self.options[CONF_HALF_LIFE])
        for subentry_id, plane in self.planes.items():
            sensor = self.actual_sensor(subentry_id)
            if not sensor:
                continue
            self.learners[subentry_id] = PlaneLearner.from_dict(plane.kwp, half_life, self._stored.get(subentry_id))
            self._integrators[subentry_id] = PowerIntegrator()
            self._sensor_planes.setdefault(sensor, []).append(subentry_id)

        now = dt_util.utcnow()
        tracked = list(self._sensor_planes)
        if self.load_sensor:
            self._load_integrator = PowerIntegrator()
            self._load_integrator.update(now, state_to_watts(self.hass.states.get(self.load_sensor)))
            if self.load_sensor not in tracked:
                tracked.append(self.load_sensor)
        if not tracked:
            return
        for entity_id, subentry_ids in self._sensor_planes.items():
            watts = state_to_watts(self.hass.states.get(entity_id))
            for subentry_id in subentry_ids:
                self._integrators[subentry_id].update(now, watts)
        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, tracked, self._async_sensor_changed)
        )

    @callback
    def _async_sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        watts = state_to_watts(event.data["new_state"])
        now = dt_util.utcnow()
        if self._load_integrator is not None and event.data["entity_id"] == self.load_sensor:
            self._load_integrator.update(now, watts)
        for subentry_id in self._sensor_planes.get(event.data["entity_id"], []):
            self._integrators[subentry_id].update(now, watts)

    # ------------------------------------------------------------- forecast

    async def _async_update_data(self) -> HeliosOracleData:
        planes = self.planes
        try:
            payloads = await asyncio.gather(*(self._fetch(plane) for plane in planes.values()))
            snow = SNOW_FACTOR if self.options[CONF_SNOW] else None
            raw = {
                subentry_id: build_series(plane, payload, clip=False, sun=self.sun, snow_factor=snow)
                for (subentry_id, plane), payload in zip(planes.items(), payloads, strict=True)
            }
        except (aiohttp.ClientError, TimeoutError, OpenMeteoError, ValueError) as err:
            if self.data is not None and dt_util.utcnow() - self.data.fetched_at < STALE_AFTER:
                LOGGER.warning("Open-Meteo update failed, keeping previous forecast: %s", err)
                return self.data
            raise UpdateFailed(f"Error fetching Open-Meteo data: {err}") from err

        total, corrected = self._apply_learning(raw)
        data = HeliosOracleData(
            total=total,
            planes=corrected,
            raw=raw,
            fetched_at=dt_util.utcnow(),
            model=self.options[CONF_MODEL],
        )
        if self.options[CONF_BAND]:
            await self._async_update_ensemble()
            self._apply_band(data)
        return data

    async def _async_update_ensemble(self) -> None:
        """Ensemble spread of the global radiation (one request per site, cached)."""
        now = dt_util.utcnow()
        if self._ensemble_at is not None and now - self._ensemble_at < ENSEMBLE_MAX_AGE:
            return
        params: dict[str, str] = {
            "latitude": f"{self.config_entry.data[CONF_LATITUDE]:.4f}",
            "longitude": f"{self.config_entry.data[CONF_LONGITUDE]:.4f}",
            "hourly": "shortwave_radiation",
            "forecast_days": str(min(int(self.options[CONF_FORECAST_DAYS]), 7)),
            "timezone": self.hass.config.time_zone,
            "timeformat": "unixtime",
        }
        url = ENSEMBLE_URL
        if api_key := self.options.get(CONF_API_KEY):
            params["apikey"] = api_key
            url = CUSTOMER_ENSEMBLE_URL
        models = [self._ensemble_model] if self._ensemble_model else list(ENSEMBLE_MODELS)
        for model in models:
            try:
                async with self._session.get(
                    url, params={**params, "models": model}, timeout=aiohttp.ClientTimeout(total=30)
                ) as resp:
                    data = await resp.json(content_type=None)
                if resp.status != 200 or data.get("error"):
                    LOGGER.debug("Ensemble model %s refused: %s", model, data.get("reason"))
                    continue
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                LOGGER.debug("Ensemble request failed: %s", err)
                return  # keep the previous band
            ratios = ensemble_ratios(data)
            if ratios:
                self._ensemble, self._ensemble_at, self._ensemble_model = ratios, now, model
                return
        LOGGER.debug("No usable ensemble data – forecast band unavailable")

    def _apply_band(self, data: HeliosOracleData) -> None:
        if not self._ensemble:
            data.low = data.high = None
            return
        data.low, data.high = apply_band(data.total, self._ensemble, float(self.options[CONF_AC_LIMIT]) * 1000.0)

    async def _fetch(self, plane: PlaneConfig) -> dict[str, Any]:
        variables = ",".join(API_VARIABLES)
        params: dict[str, str] = {
            "latitude": f"{self.config_entry.data[CONF_LATITUDE]:.4f}",
            "longitude": f"{self.config_entry.data[CONF_LONGITUDE]:.4f}",
            "tilt": f"{plane.tilt:g}",
            "azimuth": f"{plane.open_meteo_azimuth:g}",
            "minutely_15": variables,
            "hourly": ",".join((*API_VARIABLES, *HOURLY_EXTRA)),
            "forecast_days": str(int(self.options[CONF_FORECAST_DAYS])),
            "models": self.options[CONF_MODEL],
            "timezone": self.hass.config.time_zone,
            "timeformat": "unixtime",
            "wind_speed_unit": "ms",
        }
        url = API_URL
        if api_key := self.options.get(CONF_API_KEY):
            params["apikey"] = api_key
            url = CUSTOMER_API_URL

        async with self._session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            try:
                data = await resp.json(content_type=None)
            except ValueError as err:
                raise OpenMeteoError(f"invalid response (HTTP {resp.status})") from err
            if resp.status != 200 or data.get("error"):
                raise OpenMeteoError(data.get("reason") or f"HTTP {resp.status}")
            return data

    # ------------------------------------------------------------- learning

    def sun(self, when: datetime) -> tuple[float, float]:
        return sun_position(when, self.config_entry.data[CONF_LATITUDE], self.config_entry.data[CONF_LONGITUDE])

    def beam_now(self, subentry_id: str) -> float:
        """Expected direct-light share on a plane right now (1.0 without forecast data)."""
        raw = self.data.raw.get(subentry_id) if self.data else None
        if raw is None:
            return 1.0
        now = dt_util.utcnow()
        return raw.beam_between(slot_floor(now), slot_floor(now) + SLOT) if raw.power_at(now) > 0 else 1.0

    def factor_now(self, subentry_id: str) -> float | None:
        """Learned total correction for the current sun position and light (None at night / without learner)."""
        learner = self.learners.get(subentry_id)
        if learner is None:
            return None
        now = dt_util.utcnow()
        azimuth, elevation = self.sun(now)
        if elevation <= 0:
            return None
        return learner.multiplier(azimuth, elevation, self.beam_now(subentry_id), now)

    def _factor_fn(self, learner: PlaneLearner, now: datetime) -> Callable[[Interval], float]:
        def factor(item: Interval) -> float:
            azimuth, elevation = self.sun(item.start + (item.end - item.start) / 2)
            return learner.multiplier(azimuth, elevation, item.beam, now)

        return factor

    def _apply_learning(self, raw: dict[str, ForecastResult]) -> tuple[ForecastResult, dict[str, ForecastResult]]:
        planes = self.planes
        now = dt_util.utcnow()
        corrected: dict[str, ForecastResult] = {}
        for subentry_id, series in raw.items():
            learner = self.learners.get(subentry_id) if self.learning_enabled else None
            factor_fn = self._factor_fn(learner, now) if learner is not None and learner.samples else None
            corrected[subentry_id] = apply_correction(planes[subentry_id], series, factor_fn)
        return combine(corrected.values(), float(self.options[CONF_AC_LIMIT])), corrected

    def _learn_slot(self, subentry_id: str, slot_start: datetime, actual_wh: float, covered: float) -> bool:
        """Compare one finished 15-min slot with the forecast. Returns True if anything changed."""
        data = self.data
        learner = self.learners.get(subentry_id)
        plane = self.planes.get(subentry_id)
        if data is None or learner is None or plane is None or covered < MIN_COVERAGE * SLOT.total_seconds():
            return False
        raw, forecast = data.raw.get(subentry_id), data.planes.get(subentry_id)
        slot_end = slot_start + SLOT
        if raw is None or forecast is None or not raw.intervals:
            return False
        if slot_start < raw.intervals[0].start or slot_end > raw.intervals[-1].end:
            return False

        actual_wh *= SLOT.total_seconds() / covered  # extrapolate small gaps
        raw_wh = raw.energy_between(slot_start, slot_end)
        forecast_wh = forecast.energy_between(slot_start, slot_end)
        learner.add_daily(dt_util.as_local(slot_start).date().isoformat(), raw_wh, forecast_wh, actual_wh)
        if not self.learning_enabled:
            return True

        slots_per_hour = 3600.0 / SLOT.total_seconds()
        raw_w, actual_w = raw_wh * slots_per_hour, actual_wh * slots_per_hour
        if raw_w < MIN_POWER_SHARE * plane.kwp * 1000.0:
            return True
        # Battery full → the inverter may have curtailed: says nothing about the plane.
        if slot_start in self._curtailed:
            return True
        # Snow on the modules says nothing about shading.
        if raw.snow_between(slot_start, slot_end):
            return True
        # Clipped slots say nothing about the plane – clipping is modelled anyway.
        if plane.inverter_kw > 0 and max(raw_w, actual_w) >= CLIP_MARGIN * plane.inverter_kw * 1000.0:
            return True
        ac_limit = float(self.options[CONF_AC_LIMIT])
        if ac_limit > 0:
            site_raw_w = sum(series.energy_between(slot_start, slot_end) for series in data.raw.values()) * slots_per_hour
            if site_raw_w >= CLIP_MARGIN * ac_limit * 1000.0:
                return True

        azimuth, elevation = self.sun(slot_start + SLOT / 2)
        beam = raw.beam_between(slot_start, slot_end)
        learner.add_sample(azimuth, elevation, raw_wh, actual_wh, dt_util.utcnow(), beam_share=beam)
        return True

    @callback
    def async_tick(self, _now: datetime) -> None:
        """Every minute: close finished slots, learn, refresh time-dependent sensor values."""
        now = dt_util.utcnow()
        changed = False
        soc = self.soc_percent()
        if soc is not None and soc >= float(self.options[CONF_SOC_FULL]):
            self._curtailed.add(slot_floor(now))
        self._curtailed = {slot for slot in self._curtailed if now - slot < timedelta(hours=2)}
        if self._load_integrator is not None:
            self._load_integrator.advance(now)
            for slot_start, energy, covered in self._load_integrator.pop_finished():
                if covered >= MIN_COVERAGE * SLOT.total_seconds():
                    self.load_profile.add(self._slot_of_day(slot_start), energy * SLOT.total_seconds() / covered * 4.0)
                    changed = True
        for subentry_id, integrator in self._integrators.items():
            integrator.advance(now)
            for slot_start, energy, covered in integrator.pop_finished():
                changed |= self._learn_slot(subentry_id, slot_start, energy, covered)

        if self.data is None:
            return
        if changed:
            self.data.total, self.data.planes = self._apply_learning(self.data.raw)
            if self.options[CONF_BAND]:
                self._apply_band(self.data)
            self._store.async_delay_save(self._data_to_save, SAVE_DELAY)
        self.async_update_listeners()

    def async_reset_learning(self, subentry_id: str) -> None:
        """Forget everything learned for one plane."""
        if (learner := self.learners.get(subentry_id)) is None:
            return
        learner.reset()
        if self.data is not None:
            self.data.total, self.data.planes = self._apply_learning(self.data.raw)
            if self.options[CONF_BAND]:
                self._apply_band(self.data)
        self._store.async_delay_save(self._data_to_save, 1)
        self.async_update_listeners()

    @callback
    def _data_to_save(self) -> dict[str, Any]:
        existing = set(self.config_entry.subentries)
        planes = {k: v for k, v in self._stored.items() if k in existing and k not in self.learners}
        planes.update({k: learner.to_dict() for k, learner in self.learners.items()})
        return {"planes": planes, "load": self.load_profile.to_dict()}

    async def async_save(self) -> None:
        """Write learned data immediately (on unload / reload)."""
        if self.learners or self._load_integrator is not None:
            await self._store.async_save(self._data_to_save())

    # ------------------------------------------------------------- planning

    @staticmethod
    def _slot_of_day(when: datetime) -> int:
        local = dt_util.as_local(when)
        return local.hour * 4 + local.minute // 15

    def load_w(self, item: Interval) -> float:
        """Expected household load (W) during an interval: learned profile, else base load."""
        fallback = float(self.options[CONF_BASE_LOAD])
        if item.end - item.start <= SLOT:
            return self.load_profile.value(self._slot_of_day(item.start), fallback)
        slots = int((item.end - item.start) / SLOT)
        return sum(self.load_profile.value(self._slot_of_day(item.start + SLOT * i), fallback) for i in range(slots)) / slots

    def _day_bounds(self, offset: int) -> tuple[datetime, datetime]:
        day = dt_util.as_local(dt_util.utcnow()).date() + timedelta(days=offset)
        return dt_util.start_of_local_day(day), dt_util.start_of_local_day(day + timedelta(days=1))

    def best_window(self, offset: int) -> Window | None:
        """Sunniest block (most surplus over the household load) today (0, from now on) or tomorrow (1)."""
        if self.data is None:
            return None
        start, end = self._day_bounds(offset)
        if offset == 0:
            start = max(start, slot_floor(dt_util.utcnow()) + SLOT)
        return best_window(self.data.total, self.load_w, start, end, float(self.options[CONF_WINDOW_HOURS]))

    def surplus_remaining_today(self) -> float | None:
        if self.data is None:
            return None
        return surplus_between(self.data.total, self.load_w, dt_util.utcnow(), self._day_bounds(0)[1])

    def operating_plan(self) -> list[PlanSlot]:
        """Expected operating mode for today and tomorrow (48 h energy clock)."""
        if self.data is None:
            return []
        capacity = float(self.options[CONF_BATTERY_CAPACITY])
        soc = self.soc_percent() if capacity > 0 else None
        return plan_modes(
            self.data.total,
            self.load_w,
            self._day_bounds(0)[0],
            self._day_bounds(1)[1],
            dt_util.utcnow(),
            soc,
            capacity * 1000.0,
            float(self.options[CONF_BATTERY_POWER]) * 1000.0,
            float(self.options[CONF_SOC_FULL]),
            float(self.options[CONF_SOC_MIN]),
        )

    def battery_plan(self) -> BatteryPlan | None:
        capacity = float(self.options[CONF_BATTERY_CAPACITY])
        soc = self.soc_percent()
        if self.data is None or capacity <= 0 or soc is None:
            return None
        return simulate_battery(
            self.data.total,
            self.load_w,
            dt_util.utcnow(),
            soc,
            capacity * 1000.0,
            float(self.options[CONF_BATTERY_POWER]) * 1000.0,
            self._day_bounds(1)[1],
            float(self.options[CONF_SOC_FULL]),
        )
