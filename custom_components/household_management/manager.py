"""Glue between the pure model and Home Assistant: storage, events, devices, areas."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_JOB_ADDED, SIGNAL_SESSION_ADDED, STORAGE_MINOR_VERSION, STORAGE_VERSION
from .features import CONF_FEEDBACK_LIST, DEFAULT_FEEDBACK_LIST, FEATURES, features_on
from .model import ROUTINE_LABEL, HouseholdError, HouseholdModel, default_data, normalise

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

T = TypeVar("T")


class HouseholdStore(Store[dict[str, Any]]):
    """Storage that brings older data up to date when it's loaded (NFR-03).

    Minor version 1 (0.1.0 to 0.4.0) becomes 2 (0.5.0) by filling the new fields:
    every existing job is recurring, with no estimate, durations, timer or raised.
    Minor version 3 (0.9.0) adds stages, materials, lead time and due override to
    every job, and turns room projects into jobs and a sticky session (NFR-04).
    """

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        if old_major_version > STORAGE_VERSION:
            raise NotImplementedError
        data = default_data()
        data.update(old_data or {})
        return normalise(data, _area_names(self.hass))


def _area_names(hass: HomeAssistant) -> dict[str, str]:
    return {a.id: a.name for a in ar.async_get(hass).async_list_areas()}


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
        self.model.routine_check = self._is_routine
        # BR-FEAT-01/02: the switched-on features, from Configure; a change reloads the entry.
        self.features = features_on(entry.options)
        self.model.features = self.features
        self.feedback_list: str = entry.options.get(CONF_FEEDBACK_LIST) or DEFAULT_FEEDBACK_LIST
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
        self.model.data = normalise(data, _area_names(self.hass))

    @callback
    def async_start(self) -> None:
        """Refresh due states just after midnight, and follow area changes made in HA."""
        self._unsubs.append(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=5)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._device_updated)
        )
        self._unsubs.append(
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._entity_updated)
        )
        # BR-DUE-04: a "coming due" missed while Home Assistant was down fires now.
        self.run(lambda m: m.check_coming_due())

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
        """Every job event carries the job's labels (BR-LABEL-02), and anything with a
        room carries its name too."""
        extra: dict[str, Any] = {}
        if "job_id" in payload:
            extra["labels"] = self.job_labels(payload["job_id"])
        if "area_id" in payload:
            extra["room"] = self.area_name(payload["area_id"])
        self.hass.bus.async_fire(f"{DOMAIN}_{event}", {"entry_id": self.entry_id, **payload, **extra})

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
        once-off jobs done a week ago go (BR-ONCE-03), and jobs come due (BR-DUE-04,
        checked by run)."""
        self.run(lambda m: (m.end_stale_sessions(), m.tidy_once_jobs()))

    @callback
    def require(self, feature: str) -> None:
        """BR-FEAT-03: a feature's actions refuse while its switch is off."""
        if feature not in self.features:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="feature_off",
                translation_placeholders={"feature": FEATURES[feature].name},
            )

    # ----------------------------------------------------------- changes

    @callback
    def run(self, func: Callable[[HouseholdModel], T], then: Callable[[T], None] | None = None) -> T:
        """Apply one change atomically (no awaits), then save, sync devices and notify.
        then runs on the result once devices exist (e.g. to set labels), before coming-due
        is checked, so the events carry them."""
        before = {j["id"] for j in self.model.jobs}
        sessions_before = set(self.model.sessions)
        try:
            result = func(self.model)
        except HouseholdError as err:
            raise ServiceValidationError(str(err)) from err
        self._sync_devices(before)
        if then is not None:
            then(result)
        self.model.check_coming_due()  # BR-DUE-04: whenever a job is saved
        self._store.async_delay_save(lambda: self.model.data, 1)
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
            # The device first, so its area and labels can be set straight away.
            self.ensure_job_device(job_id)
            async_dispatcher_send(self.hass, SIGNAL_JOB_ADDED.format(self.entry_id), job_id)
        self.apply_areas()

    @callback
    def apply_areas(self) -> None:
        """Each job's device follows the job: its area is the job's room, and its name
        the job's name (unless someone renamed the device in HA themselves)."""
        dev_reg = dr.async_get(self.hass)
        for job in self.model.jobs:
            device = dev_reg.async_get_device_by_identifier(self.job_device_identifier(job["id"]), self.entry_id)
            if device is None:
                continue
            changes: dict[str, Any] = {}
            if device.area_id != job.get("area_id"):
                changes["area_id"] = job.get("area_id")
            if device.name != job["name"]:
                changes["name"] = job["name"]
            if changes:
                dev_reg.async_update_device(device.id, **changes)

    @callback
    def ensure_job_device(self, job_id: str) -> dr.DeviceEntry | None:
        job = self.model.find_job(job_id)
        if job is None:
            return None
        return dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.entry_id,
            identifiers={self.job_device_identifier(job_id)},
            name=job["name"],
            model="Household job",
            entry_type=dr.DeviceEntryType.SERVICE,
            via_device_id=self.device_id,
        )

    # ----------------------------------------------------------- labels (BR-LABEL)

    @callback
    def job_labels(self, job_id: str) -> list[str]:
        """BR-LABEL-01: a job's labels are the HA labels on its device and its sensor."""
        labels: set[str] = set()
        device = dr.async_get(self.hass).async_get_device_by_identifier(
            self.job_device_identifier(job_id), self.entry_id
        )
        if device:
            labels |= device.labels
        ent_reg = er.async_get(self.hass)
        entity_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{self.entry_id}_job_{job_id}_status")
        if entity_id and (entry := ent_reg.async_get(entity_id)):
            labels |= entry.labels
        return sorted(labels)

    @callback
    def label_id(self, value: str, *, create: bool = False) -> str | None:
        """A label by id or name (case-insensitive); with create, a new one if none."""
        reg = lr.async_get(self.hass)
        label = reg.async_get_label(value) or reg.async_get_label_by_name(value)
        if label is None and create:
            label = reg.async_create(value.strip())
        return label.label_id if label else None

    @callback
    def _is_routine(self, job_id: str) -> bool:
        """BR-UI-15: a job is a routine when it has the Routine label."""
        label = self.label_id(ROUTINE_LABEL)
        return label is not None and label in self.job_labels(job_id)

    @callback
    def label_info(self) -> dict[str, dict[str, Any]]:
        """Each label's name, colour and icon as set in HA (the card's label chips)."""
        return {lab.label_id: {"name": lab.name, "color": lab.color, "icon": lab.icon}
                for lab in lr.async_get(self.hass).async_list_labels()}

    @callback
    def set_job_labels(self, job_id: str, labels: list[str] | str | None) -> None:
        """Set the labels on a job's device, making any that don't exist yet. A label
        not in the new set is taken off its sensor entity too."""
        try:
            names = HouseholdModel._items(labels, "labels")
        except HouseholdError as err:
            raise ServiceValidationError(str(err)) from err
        ids = {self.label_id(name, create=True) for name in names}
        device = self.ensure_job_device(job_id)
        if device is not None and device.labels != ids:
            dr.async_get(self.hass).async_update_device(device.id, labels=ids)
        # A label taken off goes from the job's sensor too, where it may have been put
        # by hand (BR-LABEL-01/05); labels are only added on the device.
        ent_reg = er.async_get(self.hass)
        if entity_id := ent_reg.async_get_entity_id("sensor", DOMAIN, f"{self.entry_id}_job_{job_id}_status"):
            entry = ent_reg.async_get(entity_id)
            if entry is not None and entry.labels - ids:
                ent_reg.async_update_entity(entity_id, labels=entry.labels & ids)

    @callback
    def jobs_with_label(self, value: str) -> list[str]:
        """BR-LABEL-03: the ids of every job with this label; refused if there are none."""
        label = self.label_id(value)
        if label is None:
            raise ServiceValidationError(f"There's no label called '{value}'")
        ids = [j["id"] for j in self.model.jobs if label in self.job_labels(j["id"])]
        if not ids:
            raise ServiceValidationError(f"No job has the label '{value}'")
        return ids

    @callback
    def _entity_updated(self, event: Event) -> None:
        """A label added to or taken off a job's sensor: show it."""
        if event.data.get("action") == "update" and "labels" in event.data.get("changes", {}):
            entry = er.async_get(self.hass).async_get(event.data["entity_id"])
            if entry and entry.config_entry_id == self.entry_id:
                self._notify()

    @callback
    def _device_updated(self, event: Event) -> None:
        """A job's device moved to another area in HA: that's its new room. Labels
        changed: show them."""
        changes = event.data.get("changes", {})
        if event.data.get("action") == "update" and "labels" in changes:
            device = dr.async_get(self.hass).async_get(event.data["device_id"])
            if device and device.config_entry_id == self.entry_id:
                self._notify()
        if event.data.get("action") != "update" or "area_id" not in changes:
            return
        device = dr.async_get(self.hass).async_get(event.data["device_id"])
        if device is None:
            return
        prefix = f"{self.entry_id}_job_"
        for domain, ident in device.identifiers:
            if domain == DOMAIN and ident.startswith(prefix):
                job = self.model.find_job(ident[len(prefix):])
                if job and job.get("area_id") != device.area_id:
                    self.run(lambda m, job_id=job["id"], area_id=device.area_id: m.update_job(job_id, area_id=area_id))
                return

    @callback
    def remove_room_project_entities(self) -> None:
        """0.9.0: room projects are gone (NFR-04). Their three entities go, and a repair
        issue says so, naming any automations or scripts that used them."""
        ent_reg = er.async_get(self.hass)
        gone = []
        for platform, key in (("sensor", "room_project"), ("select", "room"), ("todo", "room_project_list")):
            if entity_id := ent_reg.async_get_entity_id(platform, DOMAIN, f"{self.entry_id}_{key}"):
                gone.append(entity_id)
                ent_reg.async_remove(entity_id)
        if not gone:
            return
        users: set[str] = set()
        try:
            from homeassistant.components.automation import automations_with_entity
            from homeassistant.components.script import scripts_with_entity

            for entity_id in gone:
                users.update(automations_with_entity(self.hass, entity_id))
                users.update(scripts_with_entity(self.hass, entity_id))
        except (ImportError, KeyError):  # automation or script not loaded
            pass
        ir.async_create_issue(
            self.hass, DOMAIN, "room_projects_removed", is_fixable=False, is_persistent=True,
            severity=ir.IssueSeverity.WARNING, translation_key="room_projects_removed",
            translation_placeholders={
                "entities": ", ".join(gone),
                "used_by": ", ".join(sorted(users)) or "none found",
            },
        )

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
