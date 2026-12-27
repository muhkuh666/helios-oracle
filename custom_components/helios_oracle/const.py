"""Constants for Helios Oracle."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "helios_oracle"
LOGGER = logging.getLogger(__package__)

ATTRIBUTION: Final = "Weather data by Open-Meteo.com (CC BY 4.0)"

API_URL: Final = "https://api.open-meteo.com/v1/forecast"
CUSTOMER_API_URL: Final = "https://customer-api.open-meteo.com/v1/forecast"
ENSEMBLE_URL: Final = "https://ensemble-api.open-meteo.com/v1/ensemble"
CUSTOMER_ENSEMBLE_URL: Final = "https://customer-ensemble-api.open-meteo.com/v1/ensemble"
# Tried in this order: the documented name first, then the older one.
ENSEMBLE_MODELS: Final = ("dwd_icon_seamless_eps", "icon_seamless")
ENSEMBLE_MAX_AGE: Final = timedelta(hours=2)
HOURLY_EXTRA: Final = ("snow_depth",)
SNOW_FACTOR: Final = 0.15  # output while snow covers the modules
API_VARIABLES: Final = ("global_tilted_irradiance", "direct_normal_irradiance", "temperature_2m", "wind_speed_10m")

SUBENTRY_PLANE: Final = "plane"

# Site (config entry data)
CONF_LOCATION: Final = "location"

# Plane (subentry data)
CONF_TILT: Final = "tilt"
CONF_AZIMUTH: Final = "azimuth"
CONF_KWP: Final = "kwp"
CONF_INVERTER_KW: Final = "inverter_kw"
CONF_LOSSES: Final = "losses"
CONF_TEMP_COEFF: Final = "temp_coeff"
CONF_CORRECTION: Final = "correction"
CONF_ACTUAL_SENSOR: Final = "actual_sensor"

PLANE_DEFAULTS: Final = {
    CONF_TILT: 30.0,
    CONF_AZIMUTH: 180.0,
    CONF_KWP: 5.0,
    CONF_INVERTER_KW: 0.0,
    CONF_LOSSES: 14.0,
    CONF_TEMP_COEFF: -0.35,
    CONF_CORRECTION: 100.0,
}

# Options (config entry options)
CONF_MODEL: Final = "model"
CONF_FORECAST_DAYS: Final = "forecast_days"
CONF_UPDATE_INTERVAL: Final = "update_interval"
CONF_AC_LIMIT: Final = "ac_limit_kw"
CONF_API_KEY: Final = "api_key"
CONF_LEARNING: Final = "learning"
CONF_HALF_LIFE: Final = "half_life_days"
CONF_BATTERY_SOC: Final = "battery_soc_sensor"
CONF_BATTERY_CAPACITY: Final = "battery_capacity_kwh"
CONF_BATTERY_POWER: Final = "battery_max_power_kw"
CONF_SOC_FULL: Final = "soc_full_percent"
CONF_SOC_MIN: Final = "soc_min_percent"
CONF_LOAD_SENSOR: Final = "load_sensor"
CONF_BASE_LOAD: Final = "base_load_w"
CONF_WINDOW_HOURS: Final = "window_hours"
CONF_BAND: Final = "forecast_band"
CONF_SNOW: Final = "snow_detection"

MODELS: Final = [
    "best_match",
    "icon_seamless",
    "icon_d2",
    "icon_eu",
    "ecmwf_ifs025",
    "gfs_seamless",
    "meteofrance_seamless",
    "knmi_seamless",
    "dmi_seamless",
    "metno_seamless",
    "ukmo_seamless",
]

DEFAULT_OPTIONS: Final = {
    CONF_MODEL: "icon_seamless",
    CONF_FORECAST_DAYS: 3,
    CONF_UPDATE_INTERVAL: 30,
    CONF_AC_LIMIT: 0.0,
    CONF_LEARNING: True,
    CONF_HALF_LIFE: 30,
    CONF_BATTERY_CAPACITY: 0.0,
    CONF_BATTERY_POWER: 0.0,
    CONF_SOC_FULL: 98,
    CONF_SOC_MIN: 10,
    CONF_BASE_LOAD: 300,
    CONF_WINDOW_HOURS: 2.0,
    CONF_BAND: True,
    CONF_SNOW: True,
}

STORAGE_VERSION: Final = 1
SAVE_DELAY: Final = 300  # seconds
# A 15-min slot is only learned from if the actual sensor reported for this share of it.
MIN_COVERAGE: Final = 0.8
# Ignore slots below this share of kWp (dawn/dusk noise) and near inverter clipping.
MIN_POWER_SHARE: Final = 0.02
CLIP_MARGIN: Final = 0.97

# Keep serving the last good forecast this long if Open-Meteo is unreachable.
STALE_AFTER: Final = timedelta(hours=6)
# Re-evaluate time-dependent sensor values (power now, remaining today, ...).
TICK_INTERVAL: Final = timedelta(minutes=1)

ATTR_FORECAST: Final = "forecast"
