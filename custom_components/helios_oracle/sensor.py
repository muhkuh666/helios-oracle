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
from homeassistant.const import UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import ATTR_FORECAST, ATTRIBUTION, DOMAIN, SUBENTRY_PLANE
from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator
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
    total_device = DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Helios Oracle",
        model=f"Open-Meteo · {coordinator.options['model']}",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://open-meteo.com",
    )
    async_add_entities(
        HeliosOracleSensor(coordinator, description, None, total_device) for description in TOTAL_SENSORS
    )

    planes = coordinator.planes
    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_PLANE:
            continue
        plane = planes[subentry_id]
        device = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{subentry_id}")},
            name=subentry.title,
            manufacturer="Helios Oracle",
            model=f"{plane.tilt:g}° · {plane.azimuth:g}° · {plane.kwp:g} kWp",
            entry_type=DeviceEntryType.SERVICE,
            via_device=(DOMAIN, entry.entry_id),
        )
        async_add_entities(
            (HeliosOracleSensor(coordinator, description, subentry_id, device) for description in PLANE_SENSORS),
            config_subentry_id=subentry_id,
        )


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
        return {
            ATTR_FORECAST: [
                {"t": item.start.isoformat(), "w": round(item.watts)} for item in result.window(start, end)
            ],
            "fetched_at": self.coordinator.data.fetched_at.isoformat(),
        }
