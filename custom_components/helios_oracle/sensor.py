"""Sensors for Helios Oracle."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_FORECAST,
    ATTRIBUTION,
    CONF_BAND,
    CONF_BASE_LOAD,
    CONF_BATTERY_CAPACITY,
    CONF_LOAD_SENSOR,
    SUBENTRY_PLANE,
)
from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator
from .entity import plane_device_info, site_device_info
from .forecast import ForecastResult

ONE_HOUR = timedelta(hours=1)
SERIES_DAYS = 3  # today .. day after tomorrow in the forecast attribute


def _day_bounds(now: datetime, offset: int) -> tuple[datetime, datetime]:
    day = dt_util.as_local(now).date() + timedelta(days=offset)
    return dt_util.start_of_local_day(day), dt_util.start_of_local_day(day + timedelta(days=1))


def _kwh(wh: float) -> float:
    return round(wh / 1000.0, 3)


def _energy_day(offset: int) -> Callable[[ForecastResult, datetime], float]:
    def value(result: ForecastResult, now: datetime) -> float:
        return _kwh(result.energy_between(*_day_bounds(now, offset)))

    return value


def _remaining_today(result: ForecastResult, now: datetime) -> float:
    return _kwh(result.energy_between(now, _day_bounds(now, 0)[1]))


def _current_hour(result: ForecastResult, now: datetime) -> float:
    start = dt_util.as_local(now).replace(minute=0, second=0, microsecond=0)
    return _kwh(result.energy_between(start, start + ONE_HOUR))


def _peak_power(offset: int) -> Callable[[ForecastResult, datetime], float]:
    def value(result: ForecastResult, now: datetime) -> float:
        return round(result.peak_between(*_day_bounds(now, offset))[0])

    return value


def _peak_time(offset: int) -> Callable[[ForecastResult, datetime], datetime | None]:
    def value(result: ForecastResult, now: datetime) -> datetime | None:
        return result.peak_between(*_day_bounds(now, offset))[1]

    return value


@dataclass(frozen=True, kw_only=True)
class HeliosOracleSensorDescription(SensorEntityDescription):
    """Sensor description with a value function."""

    value_fn: Callable[[ForecastResult, datetime], StateType | datetime]
    with_series: bool = False


def _power(key: str, fn: Callable[[ForecastResult, datetime], StateType], **kwargs: Any) -> HeliosOracleSensorDescription:
    return HeliosOracleSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value_fn=fn,
        **kwargs,
    )


def _energy(key: str, fn: Callable[[ForecastResult, datetime], StateType], **kwargs: Any) -> HeliosOracleSensorDescription:
    return HeliosOracleSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=fn,
        **kwargs,
    )


def _timestamp(key: str, fn: Callable[[ForecastResult, datetime], datetime | None]) -> HeliosOracleSensorDescription:
    return HeliosOracleSensorDescription(
        key=key, translation_key=key, device_class=SensorDeviceClass.TIMESTAMP, value_fn=fn
    )


POWER_NOW = _power(
    "power_now",
    lambda r, now: round(r.power_at(now)),
    state_class=SensorStateClass.MEASUREMENT,
    with_series=True,
)

TOTAL_SENSORS: tuple[HeliosOracleSensorDescription, ...] = (
    POWER_NOW,
    _power("power_next_hour", lambda r, now: round(r.power_at(now + ONE_HOUR))),
    _energy("energy_current_hour", _current_hour),
    _energy("energy_next_hour", lambda r, now: _kwh(r.energy_between(now, now + ONE_HOUR))),
    _energy("energy_today", _energy_day(0)),
    _energy("energy_today_remaining", _remaining_today),
    _energy("energy_tomorrow", _energy_day(1)),
    _energy("energy_day_after_tomorrow", _energy_day(2)),
    _power("peak_power_today", _peak_power(0)),
    _timestamp("peak_time_today", _peak_time(0)),
    _power("peak_power_tomorrow", _peak_power(1)),
    _timestamp("peak_time_tomorrow", _peak_time(1)),
)

PLANE_SENSORS: tuple[HeliosOracleSensorDescription, ...] = (
    POWER_NOW,
    _energy("energy_today", _energy_day(0)),
    _energy("energy_today_remaining", _remaining_today),
    _energy("energy_tomorrow", _energy_day(1)),
    _timestamp("peak_time_today", _peak_time(0)),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeliosOracleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up total and per-plane sensors."""
    coordinator = entry.runtime_data
    site_device = site_device_info(coordinator)
    async_add_entities(
        HeliosOracleSensor(coordinator, description, None, site_device) for description in TOTAL_SENSORS
    )
    planning = [d for d in PLANNING_SENSORS if d.key != "battery_full_time"]
    if coordinator.soc_sensor and float(coordinator.options[CONF_BATTERY_CAPACITY]) > 0:
        planning += [d for d in PLANNING_SENSORS if d.key == "battery_full_time"]
    if coordinator.options[CONF_BAND]:
        planning += list(BAND_SENSORS)
    async_add_entities(HeliosOracleSiteSensor(coordinator, d, site_device) for d in planning)

    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_PLANE:
            continue
        device = plane_device_info(coordinator, subentry_id)
        entities: list[SensorEntity] = [
            HeliosOracleSensor(coordinator, description, subentry_id, device) for description in PLANE_SENSORS
        ]
        if subentry_id in coordinator.learners:
            entities += [
                HeliosOracleLearningSensor(coordinator, description, subentry_id, device)
                for description in LEARNING_SENSORS
            ]
        async_add_entities(entities, config_subentry_id=subentry_id)


class HeliosOracleSensor(CoordinatorEntity[HeliosOracleCoordinator], SensorEntity):
    """A forecast value for the whole site or a single plane."""

    entity_description: HeliosOracleSensorDescription
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    _unrecorded_attributes = frozenset({ATTR_FORECAST})

    def __init__(
        self,
        coordinator: HeliosOracleCoordinator,
        description: HeliosOracleSensorDescription,
        subentry_id: str | None,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._subentry_id = subentry_id
        scope = subentry_id or "total"
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{scope}_{description.key}"
        self._attr_device_info = device_info

    def _result(self) -> ForecastResult | None:
        data = self.coordinator.data
        if data is None:
            return None
        return data.total if self._subentry_id is None else data.planes.get(self._subentry_id)

    @property
    def available(self) -> bool:
        return super().available and self._result() is not None

    @property
    def native_value(self) -> StateType | datetime:
        result = self._result()
        return None if result is None else self.entity_description.value_fn(result, dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.entity_description.with_series or (result := self._result()) is None:
            return None
        now = dt_util.utcnow()
        start = _day_bounds(now, 0)[0]
        end = _day_bounds(now, SERIES_DAYS - 1)[1]
        data = self.coordinator.data
        band = self._subentry_id is None and data.low is not None and data.high is not None
        low = {i.start: i.watts for i in data.low.intervals} if band else {}
        high = {i.start: i.watts for i in data.high.intervals} if band else {}
        points = []
        for item in result.window(start, end):
            point: dict[str, Any] = {"t": item.start.isoformat(), "w": round(item.watts)}
            if band and item.start in low:
                point["lo"] = round(low[item.start])
                point["hi"] = round(high[item.start])
            points.append(point)
        return {
            ATTR_FORECAST: points,
            "fetched_at": data.fetched_at.isoformat(),
            "snow_today": result.snow_between(*_day_bounds(now, 0)),
            "snow_tomorrow": result.snow_between(*_day_bounds(now, 1)),
        }


# ---------------------------------------------------------------- learning


def _yesterday(coordinator: HeliosOracleCoordinator) -> str:
    return (dt_util.as_local(dt_util.utcnow()).date() - timedelta(days=1)).isoformat()


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _factor_value(coordinator: HeliosOracleCoordinator, subentry_id: str) -> StateType:
    factor = coordinator.factor_now(subentry_id)
    return None if factor is None else round(factor * 100.0, 1)


def _factor_attrs(coordinator: HeliosOracleCoordinator, subentry_id: str) -> dict[str, Any]:
    learner = coordinator.learners[subentry_id]
    azimuth, elevation = coordinator.sun(dt_util.utcnow())
    return {
        "direct_light_share": round(coordinator.beam_now(subentry_id) * 100.0),
        "diffuse_factor": round(learner.diffuse_factor(dt_util.utcnow()) * 100.0, 1),
        "sun_azimuth": round(azimuth, 1),
        "sun_elevation": round(elevation, 1),
        "learning_active": coordinator.learning_enabled,
        "sky_map": learner.sky_map(dt_util.utcnow()),
    }


def _error_value(coordinator: HeliosOracleCoordinator, subentry_id: str) -> StateType:
    return _round(coordinator.learners[subentry_id].daily_error(_yesterday(coordinator)))


def _error_attrs(coordinator: HeliosOracleCoordinator, subentry_id: str) -> dict[str, Any]:
    learner = coordinator.learners[subentry_id]
    yesterday = _yesterday(coordinator)
    return {
        "error_without_learning": _round(learner.daily_error(yesterday, raw=True)),
        "history": [
            {
                "date": day,
                "forecast_kwh": round(values[1] / 1000.0, 2),
                "forecast_without_learning_kwh": round(values[0] / 1000.0, 2),
                "actual_kwh": round(values[2] / 1000.0, 2),
            }
            for day, values in sorted(learner.daily.items())[-14:]
        ],
    }


@dataclass(frozen=True, kw_only=True)
class HeliosOracleLearningDescription(SensorEntityDescription):
    """Description for a self-learning sensor."""

    value_fn: Callable[[HeliosOracleCoordinator, str], StateType]
    attrs_fn: Callable[[HeliosOracleCoordinator, str], dict[str, Any]] | None = None


LEARNING_SENSORS: tuple[HeliosOracleLearningDescription, ...] = (
    HeliosOracleLearningDescription(
        key="learned_factor",
        translation_key="learned_factor",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=_factor_value,
        attrs_fn=_factor_attrs,
    ),
    HeliosOracleLearningDescription(
        key="forecast_error_yesterday",
        translation_key="forecast_error_yesterday",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value_fn=_error_value,
        attrs_fn=_error_attrs,
    ),
    HeliosOracleLearningDescription(
        key="learning_samples",
        translation_key="learning_samples",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda coordinator, subentry_id: coordinator.learners[subentry_id].samples,
    ),
)


class HeliosOracleLearningSensor(CoordinatorEntity[HeliosOracleCoordinator], SensorEntity):
    """Learned correction / forecast accuracy for one plane."""

    entity_description: HeliosOracleLearningDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"sky_map", "history"})

    def __init__(
        self,
        coordinator: HeliosOracleCoordinator,
        description: HeliosOracleLearningDescription,
        subentry_id: str,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._subentry_id = subentry_id
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{subentry_id}_{description.key}"
        self._attr_device_info = device_info

    @property
    def available(self) -> bool:
        # Learning works from the actual sensor, independent of the forecast API.
        return self._subentry_id in self.coordinator.learners

    @property
    def native_value(self) -> StateType:
        return self.entity_description.value_fn(self.coordinator, self._subentry_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator, self._subentry_id)


# ---------------------------------------------------------------- planning


def _window_value(offset: int) -> Callable[[HeliosOracleCoordinator], datetime | None]:
    def value(coordinator: HeliosOracleCoordinator) -> datetime | None:
        window = coordinator.best_window(offset)
        return None if window is None else window.start

    return value


def _window_attrs(offset: int) -> Callable[[HeliosOracleCoordinator], dict[str, Any]]:
    def attrs(coordinator: HeliosOracleCoordinator) -> dict[str, Any]:
        window = coordinator.best_window(offset)
        if window is None:
            return {}
        return {
            "end": window.end.isoformat(),
            "pv_kwh": round(window.pv_wh / 1000.0, 2),
            "surplus_kwh": round(window.surplus_wh / 1000.0, 2),
            "load_learned": bool(coordinator.options.get(CONF_LOAD_SENSOR)),
        }

    return attrs


def _surplus_value(coordinator: HeliosOracleCoordinator) -> StateType:
    surplus = coordinator.surplus_remaining_today()
    return None if surplus is None else _kwh(surplus)


def _surplus_attrs(coordinator: HeliosOracleCoordinator) -> dict[str, Any]:
    base = float(coordinator.options[CONF_BASE_LOAD])
    return {
        "load_profile_slots": coordinator.load_profile.learned_slots,
        # typical household load per local 15-min slot of the day (W), base load where not learned yet
        "load_profile": [round(coordinator.load_profile.value(slot, base)) for slot in range(96)],
        # 48 h operating plan for the energy clock: one entry per forecast interval (today + tomorrow)
        "plan": [
            {
                "t": slot.start.isoformat(),
                "m": slot.mode,
                "pv": round(slot.pv_w),
                "load": round(slot.load_w),
                "soc": None if slot.soc is None else round(slot.soc, 1),
            }
            for slot in coordinator.operating_plan()
        ],
    }


def _band_value(offset: int, high: bool) -> Callable[[HeliosOracleCoordinator], StateType]:
    def value(coordinator: HeliosOracleCoordinator) -> StateType:
        data = coordinator.data
        series = None if data is None else (data.high if high else data.low)
        if series is None:
            return None
        return _kwh(series.energy_between(*_day_bounds(dt_util.utcnow(), offset)))

    return value


def _battery_value(coordinator: HeliosOracleCoordinator) -> datetime | None:
    plan = coordinator.battery_plan()
    return None if plan is None else plan.full_at


def _battery_attrs(coordinator: HeliosOracleCoordinator) -> dict[str, Any]:
    plan = coordinator.battery_plan()
    if plan is None:
        return {}
    hourly = [(t, soc) for t, soc in plan.soc_curve if t.minute == 0]
    return {
        "soc_forecast": [{"t": t.isoformat(), "soc": round(soc, 1)} for t, soc in hourly],
        "soc_now": coordinator.soc_percent(),
    }


@dataclass(frozen=True, kw_only=True)
class HeliosOracleSiteDescription(SensorEntityDescription):
    """Description for a planning sensor of the whole site."""

    value_fn: Callable[[HeliosOracleCoordinator], StateType | datetime]
    attrs_fn: Callable[[HeliosOracleCoordinator], dict[str, Any]] | None = None


PLANNING_SENSORS: tuple[HeliosOracleSiteDescription, ...] = (
    HeliosOracleSiteDescription(
        key="best_window_today",
        translation_key="best_window_today",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_window_value(0),
        attrs_fn=_window_attrs(0),
    ),
    HeliosOracleSiteDescription(
        key="best_window_tomorrow",
        translation_key="best_window_tomorrow",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_window_value(1),
        attrs_fn=_window_attrs(1),
    ),
    HeliosOracleSiteDescription(
        key="surplus_today_remaining",
        translation_key="surplus_today_remaining",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=_surplus_value,
        attrs_fn=_surplus_attrs,
    ),
    HeliosOracleSiteDescription(
        key="battery_full_time",
        translation_key="battery_full_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_battery_value,
        attrs_fn=_battery_attrs,
    ),
)


def _band(key: str, offset: int, high: bool) -> HeliosOracleSiteDescription:
    return HeliosOracleSiteDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value_fn=_band_value(offset, high),
    )


BAND_SENSORS: tuple[HeliosOracleSiteDescription, ...] = (
    _band("energy_today_low", 0, False),
    _band("energy_today_high", 0, True),
    _band("energy_tomorrow_low", 1, False),
    _band("energy_tomorrow_high", 1, True),
)


class HeliosOracleSiteSensor(CoordinatorEntity[HeliosOracleCoordinator], SensorEntity):
    """Planning value for the whole site (time window, surplus, battery)."""

    entity_description: HeliosOracleSiteDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"soc_forecast", "load_profile", "plan"})

    def __init__(
        self,
        coordinator: HeliosOracleCoordinator,
        description: HeliosOracleSiteDescription,
        device_info: DeviceInfo,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_total_{description.key}"
        self._attr_device_info = device_info

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator)
