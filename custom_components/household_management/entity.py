"""Entity bases: one device per job (in its room's area), and one for the room project."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_JOB_ADDED
from .manager import HouseholdManager


class HouseholdEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, manager: HouseholdManager) -> None:
        self.manager = manager

    @property
    def model(self):
        return self.manager.model

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.manager.async_add_listener(self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()


class JobEntity(HouseholdEntity):
    """Belongs to one job's device. The device's area is the job's room."""

    def __init__(self, manager: HouseholdManager, job_id: str, key: str) -> None:
        super().__init__(manager)
        self.job_id = job_id
        self._attr_unique_id = f"{manager.entry_id}_job_{job_id}_{key}"
        job = manager.model.find_job(job_id)
        self._attr_device_info = DeviceInfo(
            identifiers={manager.job_device_identifier(job_id)},
            name=job["name"] if job else "Job",
            model="Household job",
            entry_type=DeviceEntryType.SERVICE,
            via_device=(DOMAIN, manager.entry_id),
        )

    @property
    def job(self) -> dict[str, Any] | None:
        return self.model.find_job(self.job_id)

    @property
    def available(self) -> bool:
        return self.job is not None

    @callback
    def _changed(self) -> None:
        if self.job is not None and self.hass is not None:
            self.async_write_ha_state()


class ProjectEntity(HouseholdEntity):
    """Belongs to the household's own device (the room project lives here)."""

    def __init__(self, manager: HouseholdManager, entry: ConfigEntry, key: str) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=manager.name,
            entry_type=DeviceEntryType.SERVICE,
        )


@callback
def async_setup_job_platform(
    hass: HomeAssistant,
    entry: ConfigEntry,
    manager: HouseholdManager,
    add: Callable[[list[Entity]], None],
    make: Callable[[HouseholdManager, str], list[Entity]],
) -> None:
    """Add entities for every job now, and for each job added later."""
    add([e for job in manager.model.jobs for e in make(manager, job["id"])])

    @callback
    def added(job_id: str) -> None:
        add(make(manager, job_id))

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_JOB_ADDED.format(entry.entry_id), added))
