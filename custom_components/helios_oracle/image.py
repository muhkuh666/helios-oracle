"""Sky map image per plane for Helios Oracle."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator
from .entity import plane_device_info
from .skymap import render_sky_map

REDRAW_EVERY = timedelta(minutes=15)  # moves the "sun now" marker


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeliosOracleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One sky map per plane that learns."""
    coordinator = entry.runtime_data
    for subentry_id in coordinator.learners:
        async_add_entities([HeliosOracleSkyMap(hass, coordinator, subentry_id)], config_subentry_id=subentry_id)


class HeliosOracleSkyMap(CoordinatorEntity[HeliosOracleCoordinator], ImageEntity):
    """Learned correction per sun position, drawn as a sky map (SVG)."""

    _attr_has_entity_name = True
    _attr_translation_key = "sky_map"
    _attr_content_type = "image/svg+xml"

    def __init__(self, hass: HomeAssistant, coordinator: HeliosOracleCoordinator, subentry_id: str) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        ImageEntity.__init__(self, hass)
        self._subentry_id = subentry_id
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{subentry_id}_sky_map"
        self._attr_device_info = plane_device_info(coordinator, subentry_id)
        self._attr_image_last_updated = dt_util.utcnow()
        self._announced_samples = -1

    @property
    def available(self) -> bool:
        return self._subentry_id in self.coordinator.learners

    @callback
    def _handle_coordinator_update(self) -> None:
        """Called every minute: only announce a new picture when it would look different."""
        learner = self.coordinator.learners.get(self._subentry_id)
        now = dt_util.utcnow()
        last = self._attr_image_last_updated or now
        if learner is not None and (learner.samples != self._announced_samples or now - last >= REDRAW_EVERY):
            self._announced_samples = learner.samples
            self._attr_image_last_updated = now
            super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        learner = self.coordinator.learners.get(self._subentry_id)
        plane = self.coordinator.planes.get(self._subentry_id)
        if learner is None or plane is None:
            return None
        now: datetime = dt_util.utcnow()
        svg = render_sky_map(
            name=plane.name,
            cells=learner.cells(now),
            samples=learner.samples,
            plane_azimuth=plane.azimuth,
            plane_tilt=plane.tilt,
            sun=self.coordinator.sun,
            now=now,
            tz=dt_util.get_default_time_zone(),
            lang=self.hass.config.language or "en",
            diffuse_factor=learner.diffuse_factor(now),
        )
        return svg.encode("utf-8")
