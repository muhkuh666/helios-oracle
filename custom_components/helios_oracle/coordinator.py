"""Data update coordinator for Helios Oracle."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_URL,
    API_VARIABLES,
    CONF_AC_LIMIT,
    CONF_API_KEY,
    CONF_FORECAST_DAYS,
    CONF_MODEL,
    CONF_UPDATE_INTERVAL,
    CUSTOMER_API_URL,
    DEFAULT_OPTIONS,
    DOMAIN,
    LOGGER,
    STALE_AFTER,
    SUBENTRY_PLANE,
)
from .forecast import ForecastResult, PlaneConfig, build_series, combine

type HeliosOracleConfigEntry = ConfigEntry[HeliosOracleCoordinator]


class OpenMeteoError(Exception):
    """Open-Meteo returned an error."""


@dataclass(slots=True)
class HeliosOracleData:
    """Forecast for the whole site and every plane."""

    total: ForecastResult
    planes: dict[str, ForecastResult]  # key = subentry_id
    fetched_at: datetime
    model: str


class HeliosOracleCoordinator(DataUpdateCoordinator[HeliosOracleData]):
    """Fetches Open-Meteo irradiance for every plane and runs the PV model."""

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

    @property
    def planes(self) -> dict[str, PlaneConfig]:
        """Configured planes keyed by subentry id."""
        return {
            subentry_id: PlaneConfig.from_mapping(subentry.title, subentry.data)
            for subentry_id, subentry in self.config_entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_PLANE
        }

    async def _async_update_data(self) -> HeliosOracleData:
        planes = self.planes
        try:
            payloads = await asyncio.gather(*(self._fetch(plane) for plane in planes.values()))
            results = {
                subentry_id: build_series(plane, payload)
                for (subentry_id, plane), payload in zip(planes.items(), payloads, strict=True)
            }
        except (aiohttp.ClientError, TimeoutError, OpenMeteoError, ValueError) as err:
            if self.data is not None and dt_util.utcnow() - self.data.fetched_at < STALE_AFTER:
                LOGGER.warning("Open-Meteo update failed, keeping previous forecast: %s", err)
                return self.data
            raise UpdateFailed(f"Error fetching Open-Meteo data: {err}") from err

        return HeliosOracleData(
            total=combine(results.values(), float(self.options[CONF_AC_LIMIT])),
            planes=results,
            fetched_at=dt_util.utcnow(),
            model=self.options[CONF_MODEL],
        )

    async def _fetch(self, plane: PlaneConfig) -> dict[str, Any]:
        variables = ",".join(API_VARIABLES)
        params: dict[str, str] = {
            "latitude": f"{self.config_entry.data[CONF_LATITUDE]:.4f}",
            "longitude": f"{self.config_entry.data[CONF_LONGITUDE]:.4f}",
            "tilt": f"{plane.tilt:g}",
            "azimuth": f"{plane.open_meteo_azimuth:g}",
            "minutely_15": variables,
            "hourly": variables,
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

    @callback
    def async_tick(self, _now: datetime) -> None:
        """Push fresh time-dependent values to entities between API polls."""
        if self.data is not None:
            self.async_update_listeners()
