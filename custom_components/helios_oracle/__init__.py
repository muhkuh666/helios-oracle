"""Helios Oracle – PV forecast for Home Assistant, powered by Open-Meteo."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .const import TICK_INTERVAL
from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> bool:
    """Set up Helios Oracle from a config entry."""
    coordinator = HeliosOracleCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Options changed or a plane was added / edited / removed → reload.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    entry.async_on_unload(async_track_time_interval(hass, coordinator.async_tick, TICK_INTERVAL))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
