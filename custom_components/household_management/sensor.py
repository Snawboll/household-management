"""Sensors: each job's status (due / soon / done, or needed / idle for ad hoc jobs,
needed / done for once-off ones), the room project, and the sessions open."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HouseholdConfigEntry
from .entity import (
    JobEntity,
    ProjectEntity,
    SessionEntity,
    async_setup_job_platform,
    async_setup_session_platform,
)
from .model import ACTIVE, PLANNING, STATUSES


async def async_setup_entry(
    hass: HomeAssistant, entry: HouseholdConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    async_add_entities([RoomProjectSensor(manager, entry), SessionsSensor(manager, entry)])
    async_setup_job_platform(hass, entry, manager, async_add_entities, lambda m, j: [JobSensor(m, j)])
    async_setup_session_platform(hass, entry, manager, async_add_entities, SessionSensor)


class JobSensor(JobEntity, SensorEntity):
    """BR-JOB-03: due / soon / done for a recurring job, needed / idle for
    an ad hoc one, with when it's next due (recurring only) and who did it last."""

    _attr_name = None  # the device's name: the job
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES
    _attr_translation_key = "job"

    def __init__(self, manager, job_id: str) -> None:
        super().__init__(manager, job_id, "status")

    @property
    def native_value(self) -> str | None:
        job = self.job
        return self.model.status(job) if job else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        job = self.job
        if job is None:
            return {}
        d = self.model.describe_job(job)
        return {
            "kind": job["kind"],
            "next_due": d["next_due"],
            "days_until_due": d["days_until_due"],
            "every_days": job["every_days"],
            "estimate_minutes": job.get("estimate_minutes"),
            "raised": job.get("raised"),
            "session": d["session"],
            "last_done": job.get("last_done"),
            "last_done_by": job.get("last_done_by"),
            "owner": job.get("owner"),
            "note": job.get("note") or None,
            "room": self.manager.area_name(job.get("area_id")),
            "job_id": job["id"],
        }


class RoomProjectSensor(ProjectEntity, SensorEntity):
    """BR-ROOM: none / planning / active, with the room, deadline and progress."""

    _attr_translation_key = "room_project"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["none", PLANNING, ACTIVE]

    def __init__(self, manager, entry) -> None:
        super().__init__(manager, entry, "room_project")

    @property
    def native_value(self) -> str:
        project = self.model.project
        return project["state"] if project else "none"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        p = self.model.describe_project()
        if p is None:
            return {"room": None}
        return {
            "room": self.manager.area_name(p["area_id"]),
            "area_id": p["area_id"],
            "started": p["started"],
            "days_since_start": p["days_since_start"],
            "done": p["done_count"],
            "total": p["total"],
        }


class SessionsSensor(ProjectEntity, SensorEntity):
    """BR-SES-01: how many sessions are open, and which."""

    _attr_translation_key = "sessions"

    def __init__(self, manager, entry) -> None:
        super().__init__(manager, entry, "sessions")

    @property
    def native_value(self) -> int:
        return len(self.model.sessions)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "sessions": [
                {"id": s["id"], "name": s["name"], "started": s["started"]} for s in self.model.open_sessions()
            ]
        }


class SessionSensor(SessionEntity, SensorEntity):
    """BR-SES-01: one open session (state: active) with its totals."""

    _attr_translation_key = "session"
    _attr_icon = "mdi:clipboard-list-outline"

    def __init__(self, manager, session_id: str) -> None:
        super().__init__(manager, session_id, "sensor", f"{manager.entry_id}_session_{session_id}")

    @property
    def native_value(self) -> str | None:
        return "active" if self.session else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        session = self.session
        if session is None:
            return {}
        d = self.model.describe_session(session)
        return {
            "session_id": d["id"],
            "started": d["started"],
            "started_by": d["started_by"],
            "available_minutes": d["available_minutes"],
            "planned_minutes": d["planned_minutes"],
            "unknown_count": d["unknown_count"],
            "done_minutes": d["done_minutes"],
            "remaining_minutes": d["remaining_minutes"],
            "done": d["done"],
            "total": d["total"],
        }
