"""Actions (services) for jobs and the room project (§5)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .manager import HouseholdManager
from .people import check_person, person_for_user

EVERY = vol.All(vol.Coerce(int), vol.Range(min=1, max=3650))
MINUTES = vol.All(vol.Coerce(int), vol.Range(min=1, max=1440))
KIND = vol.All(cv.string, vol.Lower, vol.In(["recurring", "adhoc", "ad hoc", "ad_hoc", "ad-hoc"]))
JOB = {vol.Required("job"): cv.string}
OWNER = vol.Any(None, "", cv.entity_id)


def manager_for(hass: HomeAssistant) -> HouseholdManager:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Household Management isn't set up")
    return entries[0].runtime_data


def _owner(m: HouseholdManager, d: dict[str, Any]) -> str | None:
    owner = d.get("owner") or None
    try:
        check_person(m.hass, owner)
    except Exception as err:  # HouseholdError
        raise ServiceValidationError(str(err)) from err
    return owner


def _add_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    area = m.area_id(d.get("room"))
    owner = _owner(m, d)
    last = d.get("last_done")
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=dt_util.get_default_time_zone())
    job = m.run(lambda model: model.add_job(
        d["name"], d.get("every_days"), area, owner, last, d.get("note"),
        kind=d.get("kind") or "recurring", estimate_minutes=d.get("estimate_minutes"), raised=d.get("raised", True),
    ))
    return {"job_id": job["id"], **_describe(m, job)}


def _update_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    if "name" in d:
        changes["name"] = d["name"]
    if "every_days" in d:
        changes["every_days"] = d["every_days"]
    if "kind" in d:
        changes["kind"] = d["kind"]
    if "estimate_minutes" in d:
        changes["estimate_minutes"] = d["estimate_minutes"]  # empty clears it
    if "room" in d:
        changes["area_id"] = m.area_id(d["room"])
    if "owner" in d:
        changes["owner"] = _owner(m, d)
    if "note" in d:
        changes["note"] = d["note"] or ""
    job = m.run(lambda model: model.update_job(d["job"], **changes))
    return _describe(m, job)


def _remove_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    job = m.run(lambda model: model.remove_job(d["job"]))
    return {"removed": job["name"]}


def _complete_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    job = m.run(lambda model: model.complete_job(d["job"], by, d.get("minutes")))
    return _describe(m, job)


def _raise_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    job = m.run(lambda model: model.raise_job(d["job"]))
    return _describe(m, job)


def _set_room(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    if d.get("room"):
        area = m.area_id(d["room"])
    else:
        area = m.model.next_room([a["area_id"] for a in m.areas()])
        if area is None:
            raise ServiceValidationError("There are no rooms (areas) in Home Assistant yet")
    m.run(lambda model: model.set_room(area))
    return _project(m)


def _room(m: HouseholdManager, d: dict[str, Any]) -> str | None:
    return m.area_id(d["room"]) if d.get("room") else None


def _task(m: HouseholdManager, task: dict[str, Any]) -> dict[str, Any]:
    return {**m.model.describe_room_task(task), "room": m.area_name(task["area_id"])}


def _add_room_task(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    task = m.run(lambda model: model.add_room_task(_room(m, d), d["name"], d.get("note")))
    project = m.model.project
    return {**_task(m, task), "in_project": bool(project and task["id"] in project["task_ids"])}


def _remove_room_task(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    task = m.run(lambda model: model.remove_room_task(d["task"], _room(m, d)))
    return {"removed": task["name"]}


def _rename_room_task(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    if "name" not in d and "note" not in d:
        raise ServiceValidationError("Give a new name or a note")
    note = (d["note"] or "") if "note" in d else None
    return _task(m, m.run(lambda model: model.rename_room_task(d["task"], d.get("name"), _room(m, d), note)))


def _select_room_task(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    m.run(lambda model: model.select_task(d["task"], d.get("selected", True)))
    return _project(m)


def _set_room_task(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    m.run(lambda model: model.set_task_done(d["task"], d.get("done", True), by))
    return _project(m)


def _start(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    m.run(lambda model: model.start_project())
    return _project(m)


def _finish(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    """BR-ROOM-04/06: close this room (or skip it) and move on to the next."""
    record = m.run(lambda model: model.finish_project(by))
    if d.get("next", True):
        m.move_to_next_room()
    return {"finished": _record(m, record), "project": _project(m)}


def _describe(m: HouseholdManager, job: dict[str, Any]) -> dict[str, Any]:
    d = m.model.describe_job(job)
    return {**d, "room": m.area_name(job.get("area_id"))}


def _project(m: HouseholdManager) -> dict[str, Any] | None:
    p = m.model.describe_project()
    return {**p, "room": m.area_name(p["area_id"])} if p else None


def _record(m: HouseholdManager, record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "room": m.area_name(record["area_id"])}


Handler = Callable[[HouseholdManager, dict[str, Any], str | None], dict[str, Any]]

SERVICES: dict[str, tuple[dict, Handler]] = {
    "add_job": (
        {
            vol.Required("name"): cv.string,
            vol.Optional("kind"): KIND,
            vol.Optional("every_days"): EVERY,  # required for recurring jobs: checked by the model
            vol.Optional("estimate_minutes"): vol.Any(None, MINUTES),
            vol.Optional("raised"): cv.boolean,
            vol.Optional("room"): cv.string,
            vol.Optional("owner"): OWNER,
            vol.Optional("last_done"): cv.datetime,
            vol.Optional("note"): vol.Any(None, cv.string),
        },
        _add_job,
    ),
    "update_job": (
        {
            **JOB,
            vol.Optional("name"): cv.string,
            vol.Optional("kind"): KIND,
            vol.Optional("every_days"): EVERY,
            vol.Optional("estimate_minutes"): vol.Any(None, "", MINUTES),
            vol.Optional("room"): vol.Any(None, cv.string),
            vol.Optional("owner"): OWNER,
            vol.Optional("note"): vol.Any(None, cv.string),
        },
        _update_job,
    ),
    "remove_job": (JOB, _remove_job),
    "complete_job": ({**JOB, vol.Optional("minutes"): MINUTES}, _complete_job),
    "raise_job": (JOB, _raise_job),
    "set_room": ({vol.Optional("room"): cv.string}, _set_room),
    "add_room_task": (
        {vol.Required("name"): cv.string, vol.Optional("room"): cv.string, vol.Optional("note"): vol.Any(None, cv.string)},
        _add_room_task,
    ),
    "remove_room_task": ({vol.Required("task"): cv.string, vol.Optional("room"): cv.string}, _remove_room_task),
    "rename_room_task": (
        {
            vol.Required("task"): cv.string,
            vol.Optional("name"): cv.string,
            vol.Optional("note"): vol.Any(None, cv.string),
            vol.Optional("room"): cv.string,
        },
        _rename_room_task,
    ),
    "select_room_task": ({vol.Required("task"): cv.string, vol.Optional("selected", default=True): cv.boolean}, _select_room_task),
    "set_room_task": ({vol.Required("task"): cv.string, vol.Optional("done", default=True): cv.boolean}, _set_room_task),
    "start_room_project": ({}, _start),
    "finish_room_project": ({vol.Optional("next", default=True): cv.boolean}, _finish),
}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    for name, (schema, handler) in SERVICES.items():

        def make(handler: Handler) -> Callable[[ServiceCall], ServiceResponse]:
            @callback
            def call(service: ServiceCall) -> ServiceResponse:
                m = manager_for(hass)
                by = person_for_user(hass, service.context.user_id)
                result = handler(m, dict(service.data), by)
                return result if service.return_response else None

            return call

        hass.services.async_register(
            DOMAIN, name, make(handler), schema=vol.Schema(schema), supports_response=SupportsResponse.OPTIONAL
        )
