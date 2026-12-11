"""Glue between the pure model and Home Assistant: storage, events, devices, areas."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_JOB_ADDED, SIGNAL_SESSION_ADDED, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .model import HouseholdError, HouseholdModel, default_data, normalise

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

T = TypeVar("T")


class HouseholdStore(Store[dict[str, Any]]):
    """Storage that brings older data up to date when it's loaded (NFR-03).

    Minor version 1 (0.1.0 to 0.4.0) becomes 2 (0.5.0) by filling the new fields:
    every existing job is recurring, with no estimate, durations, timer or raised.
    """

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        if old_major_version > STORAGE_VERSION:
            raise NotImplementedError
        data = default_data()
        data.update(old_data or {})
        return normalise(data)


class HouseholdManager:
    """Owns the household's model, saves every change and keeps devices in step."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry_id = entry.entry_id
        self.name = entry.title
        self._store: Store[dict[str, Any]] = HouseholdStore(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}", minor_version=STORAGE_MINOR_VERSION
        )
        self.model = HouseholdModel(
            now=dt_util.now, today=lambda: dt_util.now().date(), fire=self._fire
        )
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self.device_id: str | None = None  # the household's own device, set up in __init__

    @staticmethod
    async def async_remove_store(hass: HomeAssistant, entry_id: str) -> None:
        await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}").async_remove()

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        data = default_data()
        if stored:
            data.update(stored)
        self.model.data = normalise(data)

    @callback
    def async_start(self) -> None:
        """Refresh due states just after midnight, and follow area changes made in HA."""
        self._unsubs.append(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=5)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._device_updated)
        )

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    async def async_save(self) -> None:
        await self._store.async_save(self.model.data)

    # ----------------------------------------------------------- events

    @callback
    def fire(self, event: str, payload: dict[str, Any]) -> None:
        self._fire(event, payload)

    @callback
    def _fire(self, event: str, payload: dict[str, Any]) -> None:
        self.hass.bus.async_fire(f"{DOMAIN}_{event}", {"entry_id": self.entry_id, **payload})

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(update)

        @callback
        def remove() -> None:
            if update in self._listeners:
                self._listeners.remove(update)

        return remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _midnight(self, _now: Any) -> None:
        """Due / soon / done depend on the date. Sessions open over a day end (BR-SES-09),
        and once-off jobs done a week ago go (BR-ONCE-03)."""
        self.run(lambda m: (m.end_stale_sessions(), m.tidy_once_jobs()))

    # ----------------------------------------------------------- changes

    @callback
    def run(self, func: Callable[[HouseholdModel], T]) -> T:
        """Apply one change atomically (no awaits), then save, sync devices and notify."""
        before = {j["id"] for j in self.model.jobs}
        sessions_before = set(self.model.sessions)
        try:
            result = func(self.model)
        except HouseholdError as err:
            raise ServiceValidationError(str(err)) from err
        self._store.async_delay_save(lambda: self.model.data, 1)
        self._sync_devices(before)
        self._sync_sessions(sessions_before)
        self._notify()
        return result

    # ----------------------------------------------------------- sessions

    def session_unique_ids(self, session_id: str) -> list[tuple[str, str]]:
        """(platform, unique id) of each entity a session has."""
        base = f"{self.entry_id}_session_{session_id}"
        return [("sensor", base), ("todo", f"{base}_list")]

    @callback
    def _sync_sessions(self, before: set[str]) -> None:
        """BR-SES-01: a new session gets its sensor and to-do list; an ended one loses
        them, registry entries included, so its name can be used again."""
        now = set(self.model.sessions)
        for session_id in now - before:
            async_dispatcher_send(self.hass, SIGNAL_SESSION_ADDED.format(self.entry_id), session_id)
        for session_id in before - now:
            self.remove_session_entities(session_id)

    @callback
    def remove_session_entities(self, session_id: str) -> None:
        ent_reg = er.async_get(self.hass)
        for platform, unique_id in self.session_unique_ids(session_id):
            if entity_id := ent_reg.async_get_entity_id(platform, DOMAIN, unique_id):
                ent_reg.async_remove(entity_id)

    @callback
    def remove_orphan_session_entities(self) -> None:
        """Entities left from sessions that are no longer open (ended while unloaded)."""
        ent_reg = er.async_get(self.hass)
        prefix = f"{self.entry_id}_session_"
        for entry in er.async_entries_for_config_entry(ent_reg, self.entry_id):
            if entry.unique_id.startswith(prefix):
                session_id = entry.unique_id[len(prefix):].removesuffix("_list")
                if session_id not in self.model.sessions:
                    ent_reg.async_remove(entry.entity_id)

    # ----------------------------------------------------------- devices & areas

    def job_device_identifier(self, job_id: str) -> tuple[str, str]:
        return (DOMAIN, f"{self.entry_id}_job_{job_id}")

    @callback
    def _sync_devices(self, before: set[str]) -> None:
        """New jobs get entities (and so a device); removed jobs lose their device;
        a job's room is its device's area (BR-JOB-04)."""
        dev_reg = dr.async_get(self.hass)
        now = {j["id"] for j in self.model.jobs}
        for job_id in before - now:
            device = dev_reg.async_get_device_by_identifier(self.job_device_identifier(job_id), self.entry_id)
            if device:
                dev_reg.async_remove_device(device.id)
        for job_id in now - before:
            async_dispatcher_send(self.hass, SIGNAL_JOB_ADDED.format(self.entry_id), job_id)
        self.apply_areas()

    @callback
    def apply_areas(self) -> None:
        dev_reg = dr.async_get(self.hass)
        for job in self.model.jobs:
            device = dev_reg.async_get_device_by_identifier(self.job_device_identifier(job["id"]), self.entry_id)
            if device and device.area_id != job.get("area_id"):
                dev_reg.async_update_device(device.id, area_id=job.get("area_id"))

    @callback
    def _device_updated(self, event: Event) -> None:
        """A job's device moved to another area in HA: that's its new room."""
        if event.data.get("action") != "update" or "area_id" not in event.data.get("changes", {}):
            return
        device = dr.async_get(self.hass).async_get(event.data["device_id"])
        if device is None:
            return
        prefix = f"{self.entry_id}_job_"
        for domain, ident in device.identifiers:
            if domain == DOMAIN and ident.startswith(prefix):
                job = self.model.find_job(ident[len(prefix):])
                if job and job.get("area_id") != device.area_id:
                    self.run(lambda m: m.update_job(job["id"], area_id=device.area_id))
                return

    @callback
    def move_to_next_room(self) -> None:
        """BR-ROOM-06: after a room is finished, plan the one done longest ago."""
        nxt = self.model.next_room([a["area_id"] for a in self.areas()])
        if nxt and self.model.project is None:
            self.run(lambda model: model.set_room(nxt))

    @callback
    def areas(self) -> list[dict[str, Any]]:
        """Home Assistant's areas, in name order: the rooms."""
        return [
            {"area_id": a.id, "name": a.name, "icon": a.icon}
            for a in sorted(ar.async_get(self.hass).async_list_areas(), key=lambda a: a.name.casefold())
        ]

    @callback
    def area_id(self, value: str | None) -> str | None:
        """An area by id or name; error if there's no such room."""
        if not value:
            return None
        reg = ar.async_get(self.hass)
        area = reg.async_get_area(value) or reg.async_get_area_by_name(value)
        if area is None:
            raise ServiceValidationError(f"There's no room (area) called '{value}'")
        return area.id

    @callback
    def area_name(self, area_id: str | None) -> str | None:
        area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
        return area.name if area else None
