"""Config flow for Helios Oracle.

* Config entry  = site (name + location), options = forecast settings
* Subentries    = PV planes, each one added / edited / deleted in the UI
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    LocationSelector,
    LocationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_AC_LIMIT,
    CONF_ACTUAL_SENSOR,
    CONF_API_KEY,
    CONF_AZIMUTH,
    CONF_BAND,
    CONF_BASE_LOAD,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CORRECTION,
    CONF_FORECAST_DAYS,
    CONF_HALF_LIFE,
    CONF_INVERTER_KW,
    CONF_KWP,
    CONF_LEARNING,
    CONF_LOAD_SENSOR,
    CONF_LOCATION,
    CONF_LOSSES,
    CONF_MODEL,
    CONF_SNOW,
    CONF_SOC_FULL,
    CONF_SOC_MIN,
    CONF_TEMP_COEFF,
    CONF_TILT,
    CONF_UPDATE_INTERVAL,
    CONF_WINDOW_HOURS,
    DEFAULT_OPTIONS,
    DOMAIN,
    MODELS,
    PLANE_DEFAULTS,
    SUBENTRY_PLANE,
)

PLANE_NUMBER_FIELDS = (CONF_TILT, CONF_AZIMUTH, CONF_KWP, CONF_INVERTER_KW, CONF_LOSSES, CONF_TEMP_COEFF, CONF_CORRECTION)


def _number(minimum: float, maximum: float, step: float, unit: str, slider: bool = False) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.SLIDER if slider else NumberSelectorMode.BOX,
        )
    )


PLANE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): TextSelector(),
        vol.Required(CONF_TILT, default=PLANE_DEFAULTS[CONF_TILT]): _number(0, 90, 1, "°", slider=True),
        vol.Required(CONF_AZIMUTH, default=PLANE_DEFAULTS[CONF_AZIMUTH]): _number(0, 359, 1, "°"),
        vol.Required(CONF_KWP, default=PLANE_DEFAULTS[CONF_KWP]): _number(0.01, 1000, 0.005, "kWp"),
        vol.Required(CONF_INVERTER_KW, default=PLANE_DEFAULTS[CONF_INVERTER_KW]): _number(0, 1000, 0.01, "kW"),
        vol.Required(CONF_LOSSES, default=PLANE_DEFAULTS[CONF_LOSSES]): _number(0, 50, 0.5, "%"),
        vol.Required(CONF_TEMP_COEFF, default=PLANE_DEFAULTS[CONF_TEMP_COEFF]): _number(-1, 0, 0.01, "%/K"),
        vol.Required(CONF_CORRECTION, default=PLANE_DEFAULTS[CONF_CORRECTION]): _number(10, 200, 1, "%"),
        vol.Optional(CONF_ACTUAL_SENSOR): EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.POWER)
        ),
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MODEL): SelectSelector(
            SelectSelectorConfig(options=MODELS, translation_key=CONF_MODEL, mode=SelectSelectorMode.DROPDOWN)
        ),
        vol.Required(CONF_FORECAST_DAYS): _number(1, 16, 1, "d"),
        vol.Required(CONF_UPDATE_INTERVAL): _number(15, 180, 5, "min"),
        vol.Required(CONF_AC_LIMIT): _number(0, 1000, 0.01, "kW"),
        vol.Required(CONF_LEARNING): BooleanSelector(),
        vol.Required(CONF_HALF_LIFE): _number(7, 180, 1, "d"),
        vol.Required(CONF_BAND): BooleanSelector(),
        vol.Required(CONF_SNOW): BooleanSelector(),
        vol.Optional(CONF_API_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)


ENERGY_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_BATTERY_SOC): EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.BATTERY)
        ),
        vol.Required(CONF_BATTERY_CAPACITY): _number(0, 500, 0.1, "kWh"),
        vol.Required(CONF_BATTERY_POWER): _number(0, 100, 0.1, "kW"),
        vol.Required(CONF_SOC_FULL): _number(50, 100, 1, "%"),
        vol.Required(CONF_SOC_MIN): _number(0, 50, 1, "%"),
        vol.Optional(CONF_LOAD_SENSOR): EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.POWER)
        ),
        vol.Required(CONF_BASE_LOAD): _number(0, 20000, 10, "W"),
        vol.Required(CONF_WINDOW_HOURS): _number(0.5, 6, 0.5, "h"),
    }
)


def _clean_energy(user_input: Mapping[str, Any]) -> dict[str, Any]:
    options: dict[str, Any] = {
        CONF_BATTERY_CAPACITY: float(user_input[CONF_BATTERY_CAPACITY]),
        CONF_BATTERY_POWER: float(user_input[CONF_BATTERY_POWER]),
        CONF_SOC_FULL: int(user_input[CONF_SOC_FULL]),
        CONF_SOC_MIN: int(user_input[CONF_SOC_MIN]),
        CONF_BASE_LOAD: int(user_input[CONF_BASE_LOAD]),
        CONF_WINDOW_HOURS: float(user_input[CONF_WINDOW_HOURS]),
    }
    for key in (CONF_BATTERY_SOC, CONF_LOAD_SENSOR):
        if value := user_input.get(key):
            options[key] = value
    return options


def _clean_plane(user_input: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    name = str(user_input.get(CONF_NAME, "")).strip()
    if not name:
        errors[CONF_NAME] = "name_required"
    data: dict[str, Any] = {CONF_NAME: name}
    for key in PLANE_NUMBER_FIELDS:
        data[key] = float(user_input[key])
    if sensor := user_input.get(CONF_ACTUAL_SENSOR):
        data[CONF_ACTUAL_SENSOR] = sensor
    return data, errors


def _clean_options(user_input: Mapping[str, Any]) -> dict[str, Any]:
    options = {
        CONF_MODEL: user_input[CONF_MODEL],
        CONF_FORECAST_DAYS: int(user_input[CONF_FORECAST_DAYS]),
        CONF_UPDATE_INTERVAL: int(user_input[CONF_UPDATE_INTERVAL]),
        CONF_AC_LIMIT: float(user_input[CONF_AC_LIMIT]),
        CONF_LEARNING: bool(user_input[CONF_LEARNING]),
        CONF_HALF_LIFE: int(user_input[CONF_HALF_LIFE]),
        CONF_BAND: bool(user_input[CONF_BAND]),
        CONF_SNOW: bool(user_input[CONF_SNOW]),
    }
    if api_key := str(user_input.get(CONF_API_KEY) or "").strip():
        options[CONF_API_KEY] = api_key
    return options


def _site_schema(name: str, latitude: float, longitude: float) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=name): TextSelector(),
            vol.Required(
                CONF_LOCATION, default={CONF_LATITUDE: latitude, CONF_LONGITUDE: longitude}
            ): LocationSelector(LocationSelectorConfig(radius=False)),
        }
    )


class HeliosOracleConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a site and its first plane."""

    VERSION = 1

    def __init__(self) -> None:
        self._site: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> HeliosOracleOptionsFlow:
        return HeliosOracleOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_PLANE: PlaneSubentryFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 1: site name and location."""
        if user_input is not None:
            location = user_input[CONF_LOCATION]
            self._site = {
                CONF_NAME: str(user_input[CONF_NAME]).strip() or "Helios Oracle",
                CONF_LATITUDE: float(location[CONF_LATITUDE]),
                CONF_LONGITUDE: float(location[CONF_LONGITUDE]),
            }
            await self.async_set_unique_id(f"{self._site[CONF_LATITUDE]:.4f}_{self._site[CONF_LONGITUDE]:.4f}")
            self._abort_if_unique_id_configured()
            return await self.async_step_plane()

        return self.async_show_form(
            step_id="user",
            data_schema=_site_schema("Helios Oracle", self.hass.config.latitude, self.hass.config.longitude),
        )

    async def async_step_plane(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 2: first PV plane (more can be added later)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _clean_plane(user_input)
            if not errors:
                return self.async_create_entry(
                    title=self._site[CONF_NAME],
                    data=self._site,
                    options=dict(DEFAULT_OPTIONS),
                    subentries=[
                        ConfigSubentryData(
                            subentry_type=SUBENTRY_PLANE,
                            title=data[CONF_NAME],
                            data=data,
                            unique_id=None,
                        )
                    ],
                )
        return self.async_show_form(
            step_id="plane",
            data_schema=self.add_suggested_values_to_schema(PLANE_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change site name or location."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            location = user_input[CONF_LOCATION]
            return self.async_update_reload_and_abort(
                entry,
                title=str(user_input[CONF_NAME]).strip() or entry.title,
                data_updates={
                    CONF_NAME: str(user_input[CONF_NAME]).strip() or entry.title,
                    CONF_LATITUDE: float(location[CONF_LATITUDE]),
                    CONF_LONGITUDE: float(location[CONF_LONGITUDE]),
                },
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_site_schema(entry.title, entry.data[CONF_LATITUDE], entry.data[CONF_LONGITUDE]),
        )


class HeliosOracleOptionsFlow(OptionsFlow):
    """Step 1: forecast + learning. Step 2: battery and household load."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._options = _clean_options(user_input)
            return await self.async_step_energy()
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, {**DEFAULT_OPTIONS, **self.config_entry.options}
            ),
        )

    async def async_step_energy(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={**self._options, **_clean_energy(user_input)})
        return self.async_show_form(
            step_id="energy",
            data_schema=self.add_suggested_values_to_schema(
                ENERGY_SCHEMA, {**DEFAULT_OPTIONS, **self.config_entry.options}
            ),
        )


class PlaneSubentryFlow(ConfigSubentryFlow):
    """Add or edit one PV plane."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _clean_plane(user_input)
            if not errors:
                return self.async_create_entry(title=data[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(PLANE_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _clean_plane(user_input)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=data[CONF_NAME], data=data
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                PLANE_SCHEMA, user_input or {CONF_NAME: subentry.title, **subentry.data}
            ),
            errors=errors,
        )
