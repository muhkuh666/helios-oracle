"""Buttons for Helios Oracle."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeliosOracleConfigEntry, HeliosOracleCoordinator
from .entity import plane_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HeliosOracleConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One reset button per plane that learns."""
    coordinator = entry.runtime_data
    for subentry_id in coordinator.learners:
        async_add_entities(
            [ResetLearningButton(coordinator, subentry_id)],
            config_subentry_id=subentry_id,
        )


class ResetLearningButton(ButtonEntity):
    """Forget the learned correction of a plane (e.g. after cleaning or cutting a tree)."""

    _attr_has_entity_name = True
    _attr_translation_key = "reset_learning"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HeliosOracleCoordinator, subentry_id: str) -> None:
        self._coordinator = coordinator
        self._subentry_id = subentry_id
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{subentry_id}_reset_learning"
        self._attr_device_info = plane_device_info(coordinator, subentry_id)

    async def async_press(self) -> None:
        self._coordinator.async_reset_learning(self._subentry_id)
