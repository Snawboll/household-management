"""Entity bases: one device per job (in its room's area), the household's own device,
and one entity pair per open session."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import DOMAIN, SIGNAL_JOB_ADDED, SIGNAL_SESSION_ADDED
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

    @property
    def device_info(self) -> DeviceInfo:
        # Read when the entity is added (also again after an entity ID rename), so it
        # must carry the job's current name, not the one it had when the entity was made.
        job = self.job
        return DeviceInfo(
            identifiers={self.manager.job_device_identifier(self.job_id)},
            name=job["name"] if job else "Job",
            model="Household job",
            entry_type=DeviceEntryType.SERVICE,
            via_device_id=self.manager.device_id,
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


class HouseEntity(HouseholdEntity):
    """Belongs to the household's own device."""

    def __init__(self, manager: HouseholdManager, entry: ConfigEntry, key: str) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=manager.name,
            entry_type=DeviceEntryType.SERVICE,
        )


class SessionEntity(HouseholdEntity):
    """One open session's entity, on the household's device. It's named after the
    session, and goes (registry entry and all) when the session ends (BR-SES-01)."""

    def __init__(self, manager: HouseholdManager, session_id: str, platform: str, unique_id: str) -> None:
        super().__init__(manager)
        self.session_id = session_id
        self._attr_unique_id = unique_id
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, manager.entry_id)})
        session = self.session
        # sensor.household_session_<name>: "Session Sat 12 Dec" gives ..._session_sat_12_dec.
        name = (session or {}).get("name") or session_id
        slug = slugify(name.removeprefix("Session ").removeprefix("session ")) or session_id
        self.entity_id = f"{platform}.household_session_{slug}"

    @property
    def session(self) -> dict[str, Any] | None:
        return self.model.sessions.get(self.session_id)

    @property
    def name(self) -> str | None:
        session = self.session
        return session["name"] if session else None

    @property
    def available(self) -> bool:
        return self.session is not None

    @callback
    def _changed(self) -> None:
        if self.session is not None and self.hass is not None:
            self.async_write_ha_state()


@callback
def async_setup_session_platform(
    hass: HomeAssistant,
    entry: ConfigEntry,
    manager: HouseholdManager,
    add: Callable[[list[Entity]], None],
    make: Callable[[HouseholdManager, str], Entity],
) -> None:
    """Add an entity for every open session now, and for each session started later."""
    add([make(manager, session_id) for session_id in manager.model.sessions])

    @callback
    def added(session_id: str) -> None:
        add([make(manager, session_id)])

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_SESSION_ADDED.format(entry.entry_id), added)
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
