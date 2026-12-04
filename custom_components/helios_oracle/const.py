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
API_VARIABLES: Final = ("global_tilted_irradiance", "temperature_2m", "wind_speed_10m")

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
}

# Keep serving the last good forecast this long if Open-Meteo is unreachable.
STALE_AFTER: Final = timedelta(hours=6)
# Re-evaluate time-dependent sensor values (power now, remaining today, ...).
TICK_INTERVAL: Final = timedelta(minutes=1)

ATTR_FORECAST: Final = "forecast"
