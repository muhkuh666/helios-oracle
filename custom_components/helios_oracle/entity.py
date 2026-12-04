"""Shared device info for Helios Oracle entities."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN
from .coordinator import HeliosOracleCoordinator


def site_device_info(coordinator: HeliosOracleCoordinator) -> DeviceInfo:
    entry = coordinator.config_entry
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Helios Oracle",
        model=f"Open-Meteo · {coordinator.options['model']}",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://open-meteo.com",
    )


def plane_device_info(coordinator: HeliosOracleCoordinator, subentry_id: str) -> DeviceInfo:
    entry = coordinator.config_entry
    plane = coordinator.planes[subentry_id]
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{subentry_id}")},
        name=entry.subentries[subentry_id].title,
        manufacturer="Helios Oracle",
        model=f"{plane.tilt:g}° · {plane.azimuth:g}° · {plane.kwp:g} kWp",
        entry_type=DeviceEntryType.SERVICE,
        via_device=(DOMAIN, entry.entry_id),
    )
