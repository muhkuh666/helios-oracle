"""Energy dashboard solar forecast platform for Helios Oracle."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant


async def async_get_solar_forecast(hass: HomeAssistant, config_entry_id: str) -> dict[str, Any] | None:
    """Return hourly Wh forecast for the energy dashboard."""
    entry = hass.config_entries.async_get_entry(config_entry_id)
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        return None
    data = entry.runtime_data.data
    if data is None:
        return None
    return {"wh_hours": {hour.isoformat(): round(wh, 1) for hour, wh in data.total.hourly_wh().items()}}
