"""Actions (services) for jobs and sessions (spec section 7).

Actions an automation uses on a job take `label` in place of `job`, and act on every
job with that label (BR-LABEL-03), so an automation never has to name a job.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import DOMAIN
from .features import FEATURES, SWITCHES_ITEM, feedback_item, feedback_line
from .manager import HouseholdManager
from .model import HouseholdError, HouseholdModel, rule_gap
from .people import check_person, person_for_user

EVERY = vol.All(vol.Coerce(int), vol.Range(min=1, max=3650))
MINUTES = vol.All(vol.Coerce(int), vol.Range(min=1, max=1440))
LEAD = vol.Any(None, "", vol.All(vol.Coerce(int), vol.Range(min=0, max=60)))
SNOOZE = vol.All(vol.Coerce(int), vol.Range(min=1, max=30))
KIND = vol.All(cv.string, vol.Lower, vol.In([
    "recurring", "adhoc", "ad hoc", "ad_hoc", "ad-hoc",
    "once", "once off", "once-off", "once_off", "oneoff", "one-off", "one off",
]))
AVAILABLE = vol.Any(None, "", vol.All(vol.Coerce(int), vol.Range(min=15, max=720)))
# materials, stages, labels: a list, or one string split on new lines or commas
ITEMS = vol.Any(None, [cv.string], cv.string)
SESSION = {vol.Optional("session"): vol.Any(None, cv.string)}  # the only open one if not given
JOB = {vol.Required("job"): cv.string}
# BR-LABEL-03: `job` or `label`, not both.
TARGET = {vol.Exclusive("job", "target"): cv.string, vol.Exclusive("label", "target"): cv.string}
OWNER = vol.Any(None, "", cv.entity_id)


def _targeted(schema: dict) -> vol.Schema:
    return vol.All(vol.Schema({**TARGET, **schema}), cv.has_at_least_one_key("job", "label"))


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


def _describe(m: HouseholdManager, job: dict[str, Any]) -> dict[str, Any]:
    d = m.model.describe_job(job)
    return {**d, "room": m.area_name(job.get("area_id")), "labels": m.job_labels(job["id"])}


def _on_targets(
    m: HouseholdManager, d: dict[str, Any], apply: Callable[[HouseholdModel, str], dict[str, Any]]
) -> dict[str, Any]:
    """Run apply on the job named, or on every job with the label (one change)."""
    if d.get("label"):
        ids = m.jobs_with_label(d["label"])
        jobs = m.run(lambda model: [apply(model, job_id) for job_id in ids])
        return {"jobs": [_describe(m, j) for j in jobs]}
    return _describe(m, m.run(lambda model: apply(model, d["job"])))


# ------------------------------------------------------------------ jobs

def _add_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    area = m.area_id(d.get("room"))
    owner = _owner(m, d)
    extra = _schedule_changes(m, d)
    if extra.get("schedule_rule") and d.get("every_days") is None:
        d["every_days"] = _gap(extra["schedule_rule"])  # how often comes from the schedule
    last = d.get("last_done")
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=dt_util.get_default_time_zone())

    def add(model: HouseholdModel) -> dict[str, Any]:
        job = model.add_job(
            d["name"], d.get("every_days"), area, owner, last, d.get("note"),
            kind=d.get("kind") or "recurring", estimate_minutes=d.get("estimate_minutes"), raised=d.get("raised", True),
            lead_days=d.get("lead_days"), materials=d.get("materials"), stages=d.get("stages"),
            action=d.get("action"), object=d.get("object"),
        )
        if extra:
            try:
                model.update_job(job["id"], **extra)
            except HouseholdError:
                model.jobs.remove(job)  # nothing is added if its schedule is refused
                raise
        return job

    job = m.run(add, then=lambda job: m.set_job_labels(job["id"], d["labels"]) if d.get("labels") else None)
    return {"job_id": job["id"], **_describe(m, job)}


def _schedule_changes(m: HouseholdManager, d: dict[str, Any]) -> dict[str, Any]:
    """BR-SCHED-01, BR-SEASON-01: a schedule or months, each only while its switch is on."""
    changes: dict[str, Any] = {}
    if "schedule_rule" in d:
        m.require("fixed_schedule")
        changes["schedule_rule"] = d["schedule_rule"] or None
    if "active_months" in d:
        m.require("seasons")
        changes["active_months"] = d["active_months"] or []
    return changes


def _gap(rule: str) -> int:
    try:
        return rule_gap(rule)
    except HouseholdError as err:
        raise ServiceValidationError(str(err)) from err


def _update_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for key in ("name", "every_days", "kind", "estimate_minutes", "lead_days", "materials", "stages",
                "action", "object"):
        if key in d:
            changes[key] = d[key]  # an empty estimate, lead time or list clears it
    changes.update(_schedule_changes(m, d))
    if "room" in d:
        changes["area_id"] = m.area_id(d["room"])
    if "owner" in d:
        changes["owner"] = _owner(m, d)
    if "note" in d:
        changes["note"] = d["note"] or ""
    job = m.run(lambda model: model.update_job(d["job"], **changes),
                then=lambda job: m.set_job_labels(job["id"], d["labels"] or []) if "labels" in d else None)
    return _describe(m, job)


def _remove_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    job = m.run(lambda model: model.remove_job(d["job"]))
    return {"removed": job["name"]}


def _complete_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    # BR-STAGE-05: the whole job, whatever stage it's on.
    return _on_targets(m, d, lambda model, ref: model.complete_job(ref, by, d.get("minutes")))


def _complete_stage(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _on_targets(m, d, lambda model, ref: model.complete_stage(ref, by, d.get("stage")))


def _untick_stage(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _describe(m, m.run(lambda model: model.untick_stage(d["job"], d.get("stage"))))


def _set_stages(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _on_targets(m, d, lambda model, ref: model.set_stages(ref, d.get("stages") or []))


def _start_timer(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _describe(m, m.run(lambda model: model.start_timer(d["job"], by)))


def _stop_timer(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _describe(m, m.run(lambda model: model.stop_timer(d["job"], d["complete"], d.get("minutes"), by)))


def _cancel_timer(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _describe(m, m.run(lambda model: model.cancel_timer(d["job"])))


def _hold_stage(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    until = d.get("until")
    if until is not None:
        until = dt_util.as_local(until if until.tzinfo else until.replace(tzinfo=dt_util.get_default_time_zone()))
    return _describe(m, m.run(lambda model: model.hold_stage(d["job"], d.get("reason"), until)))


def _release_stage(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _describe(m, m.run(lambda model: model.release_stage(d["job"])))


def _raise_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _on_targets(m, d, lambda model, ref: model.raise_job(ref))


def _fresh_start(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    # BR-JOB-02: never-done jobs spread across their first interval from today.
    moved = m.run(lambda model: [(j["name"], j["due_override"]) for j in model.fresh_start()])
    return {"moved": len(moved), "jobs": [{"name": n, "next_due": d} for n, d in moved]}


def _undo_done(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    # BR-UNDO-03: with a label, every job with it whose Done can still be undone.
    m.require("undo")
    if d.get("label"):
        ids = [i for i in m.jobs_with_label(d["label"]) if m.model.can_undo(m.model.require_job(i))]
        if not ids:
            raise ServiceValidationError(f"No job labelled '{d['label']}' has a Done to undo")
        jobs = m.run(lambda model: [model.undo_done(i, by) for i in ids])
        return {"jobs": [_describe(m, j) for j in jobs]}
    return _describe(m, m.run(lambda model: model.undo_done(d["job"], by)))


def _skip_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _on_targets(m, d, lambda model, ref: model.skip_job(ref))


def _snooze_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _on_targets(m, d, lambda model, ref: model.snooze_job(ref, d.get("days")))


def _set_due_date(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    # BR-SKIP-06: due on this date until it's next done; no date goes back to the schedule.
    return _on_targets(m, d, lambda model, ref: model.set_due_date(ref, d.get("date")))


def _assign_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    # BR-JOB-11: who's doing it next time; no person clears it.
    person = d.get("person") or None
    try:
        check_person(m.hass, person)
    except Exception as err:  # HouseholdError
        raise ServiceValidationError(str(err)) from err
    return _on_targets(m, d, lambda model, ref: model.assign_job(ref, person))


# ------------------------------------------------------------------ sessions

def _session(m: HouseholdManager, session: dict[str, Any] | None) -> dict[str, Any] | None:
    if session is None:
        return None
    d = m.model.describe_session(session)
    d["room"] = m.area_name(d["area_id"])
    for job in d["jobs"]:
        job["room"] = m.area_name(job.get("area_id"))
    return d


def _start_session(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    sticky = d.get("sticky", False)
    area = m.area_id(d.get("room")) if d.get("room") else None
    if d.get("room") and not sticky:
        raise ServiceValidationError("Only a sticky session has a room. Turn on sticky, or leave the room out")
    session = m.run(lambda model: model.start_session(
        d.get("name"), d.get("available_minutes"), d.get("jobs"), by,
        sticky=sticky, area_id=area, room_name=m.area_name(area),
    ))
    return _session(m, session)


def _rename_session(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    if "name" not in d and "available_minutes" not in d:
        raise ServiceValidationError("Give a new name or the time available")
    changes = {"available_minutes": d["available_minutes"]} if "available_minutes" in d else {}
    return _session(m, m.run(lambda model: model.update_session(d.get("session"), d.get("name"), **changes)))


def _add_to_session(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _session(m, m.run(lambda model: model.add_to_session(d["job"], d.get("session"))))


def _remove_from_session(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _session(m, m.run(lambda model: model.remove_from_session(d["job"])))


def _set_session_job(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    return _session(m, m.run(lambda model: model.set_session_job(d["job"], d.get("done", True), d.get("minutes"), by)))


def _end_session(m: HouseholdManager, d: dict[str, Any], by: str | None) -> dict[str, Any]:
    record = m.run(lambda model: model.end_session(d.get("session"), by))
    return {**record, "room": m.area_name(record.get("area_id"))}


Handler = Callable[[HouseholdManager, dict[str, Any], str | None], dict[str, Any]]

JOB_FIELDS = {
    vol.Optional("kind"): KIND,
    vol.Optional("estimate_minutes"): vol.Any(None, "", MINUTES),
    vol.Optional("lead_days"): LEAD,
    vol.Optional("materials"): ITEMS,
    vol.Optional("stages"): ITEMS,
    vol.Optional("labels"): ITEMS,
    vol.Optional("owner"): OWNER,
    vol.Optional("note"): vol.Any(None, cv.string),
    vol.Optional("action"): vol.Any(None, cv.string),
    vol.Optional("object"): vol.Any(None, cv.string),
    vol.Optional("schedule_rule"): vol.Any(None, cv.string),  # BR-SCHED, switch Fixed schedules
    vol.Optional("active_months"): vol.Any(None, "", [vol.All(vol.Coerce(int), vol.Range(min=1, max=12))]),  # BR-SEASON
}

SERVICES: dict[str, tuple[dict | vol.Schema, Handler]] = {
    "add_job": (
        {
            vol.Required("name"): cv.string,
            vol.Optional("every_days"): EVERY,  # required for recurring jobs: checked by the model
            vol.Optional("raised"): cv.boolean,
            vol.Optional("room"): cv.string,
            vol.Optional("last_done"): cv.datetime,
            **JOB_FIELDS,
        },
        _add_job,
    ),
    "update_job": (
        {
            **JOB,
            vol.Optional("name"): cv.string,
            vol.Optional("every_days"): EVERY,
            vol.Optional("room"): vol.Any(None, cv.string),
            **JOB_FIELDS,
        },
        _update_job,
    ),
    "remove_job": (JOB, _remove_job),
    "complete_job": (_targeted({vol.Optional("minutes"): MINUTES}), _complete_job),
    "complete_stage": (_targeted({vol.Optional("stage"): vol.Any(cv.positive_int, cv.string)}), _complete_stage),
    "untick_stage": ({**JOB, vol.Optional("stage"): vol.Any(cv.positive_int, cv.string)}, _untick_stage),
    "hold_stage": ({**JOB, vol.Optional("reason"): vol.Any(None, cv.string),
                    vol.Optional("until"): vol.Any(None, cv.datetime)}, _hold_stage),
    "release_stage": (JOB, _release_stage),
    "set_stages": (_targeted({vol.Optional("stages"): ITEMS}), _set_stages),
    "raise_job": (_targeted({}), _raise_job),
    "start_timer": (JOB, _start_timer),
    "stop_timer": ({**JOB, vol.Optional("complete", default=False): cv.boolean, vol.Optional("minutes"): MINUTES}, _stop_timer),
    "cancel_timer": (JOB, _cancel_timer),
    "fresh_start": ({}, _fresh_start),
    "undo_done": (_targeted({}), _undo_done),
    "skip_job": (_targeted({}), _skip_job),
    "snooze_job": (_targeted({vol.Optional("days"): SNOOZE}), _snooze_job),
    "set_due_date": (_targeted({vol.Optional("date"): vol.Any(None, "", cv.date)}), _set_due_date),
    "assign_job": (_targeted({vol.Optional("person"): OWNER}), _assign_job),
    "start_session": (
        {
            vol.Optional("name"): vol.Any(None, cv.string),
            vol.Optional("available_minutes"): AVAILABLE,
            vol.Optional("jobs"): vol.All(cv.ensure_list, [cv.string]),
            vol.Optional("sticky", default=False): cv.boolean,
            vol.Optional("room"): vol.Any(None, cv.string),
        },
        _start_session,
    ),
    "rename_session": (
        {**SESSION, vol.Optional("name"): cv.string, vol.Optional("available_minutes"): AVAILABLE},
        _rename_session,
    ),
    "add_to_session": ({vol.Required("job"): vol.All(cv.ensure_list, [cv.string]), **SESSION}, _add_to_session),
    "remove_from_session": (JOB, _remove_from_session),
    "set_session_job": (
        {**JOB, vol.Optional("done", default=True): cv.boolean, vol.Optional("minutes"): MINUTES},
        _set_session_job,
    ),
    "end_session": (SESSION, _end_session),
}


async def _add_feedback(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """BR-FEAT-04: a dated note on a feature's item in the feedback list, newest first."""
    m = manager_for(hass)
    try:
        item = feedback_item(call.data["feature"])
    except ValueError as err:
        names = ", ".join([SWITCHES_ITEM, *(f.name for f in FEATURES.values())])
        raise ServiceValidationError(f"'{call.data['feature']}' isn't a feature: pick one of {names}") from err
    entity = m.feedback_list
    if hass.states.get(entity) is None:
        raise ServiceValidationError(f"The feedback list {entity} isn't there: pick one under the integration's Configure")
    person = person_for_user(hass, call.context.user_id)
    who = hass.states.get(person).name if person and hass.states.get(person) else None
    if who is None and call.context.user_id and (user := await hass.auth.async_get_user(call.context.user_id)):
        who = user.name
    day = dt_util.now()
    day_text = f"{day.day} {day:%b}"
    got = await hass.services.async_call(
        "todo", "get_items", {}, target={"entity_id": entity}, blocking=True, return_response=True
    )
    items = (got or {}).get(entity, {}).get("items", [])
    found = next((i for i in items if i["summary"].casefold() == item.casefold()), None)
    text = feedback_line(day_text, who or "Someone", call.data["note"], found.get("description") if found else None)
    if found:
        await hass.services.async_call(
            "todo", "update_item", {"item": found["uid"], "description": text}, target={"entity_id": entity}, blocking=True
        )
    else:
        await hass.services.async_call(
            "todo", "add_item", {"item": item, "description": text}, target={"entity_id": entity}, blocking=True
        )
    return {"item": item, "line": text.split("\n", 1)[0]} if call.return_response else None


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def add_feedback(call: ServiceCall) -> ServiceResponse:
        return await _add_feedback(hass, call)

    hass.services.async_register(
        DOMAIN, "add_feedback", add_feedback,
        schema=vol.Schema({vol.Required("feature"): cv.string, vol.Required("note"): vol.All(cv.string, vol.Length(min=1, max=500))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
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
            DOMAIN, name, make(handler),
            schema=schema if isinstance(schema, vol.Schema) or not isinstance(schema, dict) else vol.Schema(schema),
            supports_response=SupportsResponse.OPTIONAL,
        )
