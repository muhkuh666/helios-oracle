"""Diagnostics for Helios Oracle."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant

from .const import CONF_API_KEY
from .coordinator import HeliosOracleConfigEntry

TO_REDACT = {CONF_LATITUDE, CONF_LONGITUDE, CONF_API_KEY}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeliosOracleConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "planes": {sub.title: dict(sub.data) for sub in entry.subentries.values()},
        "last_update_success": coordinator.last_update_success,
        "learning": {
            entry.subentries[sid].title: {
                "samples": learner.samples,
                "bins": len(learner.bins),
                "factor_now": coordinator.factor_now(sid),
                "days": len(learner.daily),
            }
            for sid, learner in coordinator.learners.items()
            if sid in entry.subentries
        },
        "forecast": None
        if data is None
        else {
            "fetched_at": data.fetched_at.isoformat(),
            "model": data.model,
            "intervals": len(data.total.intervals),
            "horizon_end": data.total.last_end.isoformat() if data.total.last_end else None,
        },
    }
