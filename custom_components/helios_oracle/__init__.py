"""Helios Oracle – PV forecast for Home Assistant, powered by Open-Meteo."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import STORAGE_VERSION, TICK_INTERVAL
from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator, storage_key
from .entity import site_device_info

PLATFORMS: list[Platform] = [Platform.BUTTON, Platform.IMAGE, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> bool:
    """Set up Helios Oracle from a config entry."""
    coordinator = HeliosOracleCoordinator(hass, entry)
    await coordinator.async_setup_learning()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Site device first, plane devices refer to it via via_device.
    dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **site_device_info(coordinator))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Options changed or a plane was added / edited / removed → reload.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    entry.async_on_unload(async_track_time_interval(hass, coordinator.async_tick, TICK_INTERVAL))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> bool:
    """Unload a config entry."""
    await entry.runtime_data.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> None:
    """Delete learned data when the integration is removed."""
    await Store(hass, STORAGE_VERSION, storage_key(entry.entry_id)).async_remove()


async def _async_update_listener(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
