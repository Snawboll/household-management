"""Which room the room project is in (BR-ROOM-02): one of Home Assistant's areas."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import ProjectEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RoomSelect(entry.runtime_data, entry)])


class RoomSelect(ProjectEntity, SelectEntity):
    _attr_translation_key = "room"

    def __init__(self, manager, entry) -> None:
        super().__init__(manager, entry, "room")

    @property
    def options(self) -> list[str]:
        return [a["name"] for a in self.manager.areas()]

    @property
    def current_option(self) -> str | None:
        project = self.model.project
        return self.manager.area_name(project["area_id"]) if project else None

    async def async_select_option(self, option: str) -> None:
        area_id = self.manager.area_id(option)
        self.manager.run(lambda m: m.set_room(area_id))
