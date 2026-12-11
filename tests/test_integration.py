"""Integration tests against a real (test) Home Assistant."""

from __future__ import annotations

import copy
from datetime import timedelta
import json
from pathlib import Path

import pytest
import voluptuous as vol

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.household_management.const import DOMAIN


async def call(hass, service, response=False, context=None, **data):
    return await hass.services.async_call(
        DOMAIN, service, data, blocking=True, return_response=response, context=context
    )


@pytest.fixture
async def rooms(hass):
    reg = ar.async_get(hass)
    return {name: reg.async_create(name).id for name in ("Kitchen", "Lounge", "Study")}


@pytest.fixture
async def people(hass, hass_admin_user):
    hass.states.async_set("person.elijah", "home", {"friendly_name": "Elijah", "user_id": hass_admin_user.id})
    hass.states.async_set("person.kelsie", "home", {"friendly_name": "Kelsie", "user_id": "kelsie-user"})
    return hass_admin_user


async def test_job_is_a_device_in_its_room(hass, entry, rooms, people):  # BR-JOB-01..04
    r = await call(hass, "add_job", response=True, name="Wipe out the fridge", every_days=7,
                   room="Kitchen", owner="person.kelsie", note="Bin the old jars too")
    await hass.async_block_till_done()
    assert r["status"] == "due" and r["room"] == "Kitchen"
    state = hass.states.get("sensor.wipe_out_the_fridge")
    assert state.state == "due" and state.attributes["owner"] == "person.kelsie" and state.attributes["note"] == "Bin the old jars too"
    assert state.attributes["room"] == "Kitchen"
    ent = er.async_get(hass).async_get("sensor.wipe_out_the_fridge")
    device = dr.async_get(hass).async_get(ent.device_id)
    assert device.area_id == rooms["Kitchen"] and device.name == "Wipe out the fridge"

    # The Done button records who pressed it, and the job's clock restarts.
    done = async_capture_events(hass, f"{DOMAIN}_job_done")
    await hass.services.async_call("button", "press", {"entity_id": "button.wipe_out_the_fridge_done"},
                                   blocking=True, context=Context(user_id=people.id))
    state = hass.states.get("sensor.wipe_out_the_fridge")
    assert state.state == "done" and state.attributes["last_done_by"] == "person.elijah"
    assert state.attributes["days_until_due"] == 7 and done[-1].data["by"] == "person.elijah"

    # Moving the device to another area in HA moves the job.
    dr.async_get(hass).async_update_device(device.id, area_id=rooms["Lounge"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wipe_out_the_fridge").attributes["room"] == "Lounge"
    # ...and the other way.
    await call(hass, "update_job", job="Wipe out the fridge", room="Study")
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(ent.device_id).area_id == rooms["Study"]

    # Removing the job removes its device and entities.
    await call(hass, "remove_job", job="Wipe out the fridge")
    await hass.async_block_till_done()
    assert dr.async_get(hass).async_get(ent.device_id) is None
    assert hass.states.get("sensor.wipe_out_the_fridge") is None


@pytest.fixture
async def sydney(hass, freezer):
    """Local time, set before the integration starts (its midnight timer is local)."""
    await hass.config.async_set_time_zone("Australia/Sydney")
    freezer.move_to("2026-12-03 09:00:00+11:00")


async def test_due_status_changes_at_midnight(hass, sydney, entry, freezer):
    await call(hass, "add_job", name="Change the sheets", every_days=7,
               last_done=(dt_util.now() - timedelta(days=5)).isoformat())
    await hass.async_block_till_done()
    assert hass.states.get("sensor.change_the_sheets").state == "done"
    freezer.move_to("2026-12-04 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.change_the_sheets").state == "soon"
    freezer.move_to("2026-12-05 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.change_the_sheets").state == "due"


async def test_room_project_through_todo_and_select(hass, entry, rooms, people):  # BR-ROOM-*
    assert hass.states.get("sensor.household_room_project").state == "none"
    # Any room's list can be added to at any time.
    await call(hass, "add_room_task", name="Clean the oven", room="Kitchen")
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": "select.household_room_project_room", "option": "Lounge"}, blocking=True)
    # Adding through the to-do list while planning adds to the Lounge's list and picks it.
    for item in ("Wipe the skirting boards", "Sort the cupboard"):
        await hass.services.async_call("todo", "add_item", {"entity_id": "todo.household_room_project", "item": item}, blocking=True)
    await call(hass, "add_room_task", name="Wash the cushion covers")  # the project's room by default
    await call(hass, "select_room_task", task="Wash the cushion covers", selected=False)
    await call(hass, "start_room_project")
    await hass.async_block_till_done()
    state = hass.states.get("sensor.household_room_project")
    assert state.state == "active" and state.attributes["room"] == "Lounge" and state.attributes["total"] == 2
    assert state.attributes["days_since_start"] == 0 and "deadline" not in state.attributes
    assert hass.states.get("todo.household_room_project").state == "2"
    # Under way: what's in it can't change; new tasks wait for next time.
    r = await call(hass, "add_room_task", response=True, name="Clean the windows")
    assert r["in_project"] is False and r["room"] == "Lounge"
    with pytest.raises(ServiceValidationError, match="under way"):
        await call(hass, "select_room_task", task="Wash the cushion covers")
    with pytest.raises(ServiceValidationError, match="Finish it"):
        await call(hass, "set_room", room="Kitchen")

    finished = async_capture_events(hass, f"{DOMAIN}_room_finished")
    await hass.services.async_call("todo", "update_item", {"entity_id": "todo.household_room_project",
                                   "item": "Wipe the skirting boards", "status": "completed"},
                                   blocking=True, context=Context(user_id=people.id))
    await hass.async_block_till_done()
    assert not finished  # ticking doesn't move on by itself
    await call(hass, "rename_room_task", task="Sort the cupboard", name="Sort the TV cupboard")
    await call(hass, "rename_room_task", task="Sort the TV cupboard", note="Cables go in the blue box")
    items = await hass.services.async_call("todo", "get_items", {"entity_id": "todo.household_room_project"},
                                           blocking=True, return_response=True)
    tv = next(i for i in items["todo.household_room_project"]["items"] if i["summary"] == "Sort the TV cupboard")
    assert tv["description"] == "Cables go in the blue box"
    r = await call(hass, "finish_room_project", response=True)
    assert finished[-1].data["done"] == ["Wipe the skirting boards"]
    assert r["finished"]["not_done"] == ["Sort the TV cupboard"] and r["finished"]["room"] == "Lounge"
    # It moves on to the room done longest ago (never done first, in name order).
    state = hass.states.get("sensor.household_room_project")
    assert state.state == "planning" and state.attributes["room"] == "Kitchen"
    assert r["project"]["tasks"] == []  # nothing picked yet; the Kitchen's list is there to pick from


async def test_websocket_snapshot(hass, entry, rooms, people, hass_ws_client):
    await call(hass, "add_job", name="Gutters", every_days=90, room=rooms["Lounge"])
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    assert event["jobs"][0]["name"] == "Gutters" and event["jobs"][0]["room"] == "Lounge"
    assert [a["name"] for a in event["areas"]] == ["Kitchen", "Lounge", "Study"]
    assert event["next_room"]["room"] == "Kitchen"
    assert event["room_log"] == []
    await call(hass, "add_room_task", name="Sort the linen", room="Study")
    event = (await ws.receive_json())["event"]
    study = next(r for r in event["rooms"] if r["name"] == "Study")
    assert [t["name"] for t in study["tasks"]] == ["Sort the linen"] and study["last_project"] is None
    assert {p["entity_id"] for p in event["people"]} == {"person.elijah", "person.kelsie"}


async def test_jobs_survive_a_reload(hass, entry, rooms):
    await call(hass, "add_job", name="Clean the car", every_days=30, room="Study")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.clean_the_car")
    assert state.state == "due" and state.attributes["room"] == "Study"
    with pytest.raises(ServiceValidationError, match="no room"):
        await call(hass, "add_job", name="Attic", every_days=30, room="Attic")
    with pytest.raises(ServiceValidationError, match="isn't a person"):
        await call(hass, "add_job", name="Bins", every_days=7, owner="light.kitchen")


# ===================================================================== 0.5.0

FIXTURE = Path(__file__).parent / "fixtures" / "storage_0_4_0.json"


async def test_0_4_0_storage_migrates_with_no_loss(hass, hass_storage, freezer):  # NFR-03
    """Storage written by 0.4.0 itself (tests/fixtures) loads, gains the new fields, and round-trips."""
    await hass.config.async_set_time_zone("Australia/Sydney")
    freezer.move_to("2026-12-03 09:00:00+11:00")
    stored = json.loads(FIXTURE.read_text())
    entry_id = stored["key"].split(".", 1)[1]
    old = copy.deepcopy(stored["data"])
    hass_storage[stored["key"]] = stored
    reg = ar.async_get(hass)
    for name in ("Bathroom", "Kitchen", "Lounge", "Main bedroom"):
        reg.async_create(name)
    entry = MockConfigEntry(domain=DOMAIN, title="Household", data={"name": "Household"}, unique_id="household",
                            entry_id=entry_id)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Same entities, same ids, same states as 0.4.0 would show.
    ent_reg = er.async_get(hass)
    expected = {"change_the_sheets": "due", "wipe_out_the_fridge": "done", "clean_the_shower_screen": "done",
                "clear_the_gutters": "due"}
    for slug, status in expected.items():
        state = hass.states.get(f"sensor.{slug}")
        assert state.state == status, slug
        assert state.attributes["kind"] == "recurring" and state.attributes["raised"] is None
        assert state.attributes["estimate_minutes"] is None
        job = next(j for j in old["jobs"] if j["name"] == state.attributes.get("friendly_name"))
        assert ent_reg.async_get(f"sensor.{slug}").unique_id == f"{entry_id}_job_{job['id']}_status"
        assert ent_reg.async_get(f"button.{slug}_done").unique_id == f"{entry_id}_job_{job['id']}_done"
    sheets = hass.states.get("sensor.change_the_sheets").attributes
    assert sheets["note"] == "Spare set in the linen cupboard" and sheets["room"] == "Main bedroom"
    assert sheets["every_days"] == 7 and sheets["owner"] == "person.kelsie"

    # Saved as minor version 2 with nothing lost: every old field is still there, unchanged.
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    saved = hass_storage[stored["key"]]
    assert (saved["version"], saved["minor_version"]) == (1, 2)
    new = saved["data"]
    for before, after in zip(old["jobs"], new["jobs"], strict=True):
        assert {k: after[k] for k in before} == before
        assert (after["kind"], after["estimate_minutes"], after["durations"], after["timer"], after["raised"]) == (
            "recurring", None, [], None, None)
    for key in ("project", "room_tasks", "room_history", "room_log"):
        assert new[key] == old[key], key
    assert new["sessions"] == {} and new["session_log"] == []

    # Round trip: loading what 0.5.0 saved gives the same data back.
    snapshot = copy.deepcopy(new)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.model.data == snapshot
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[stored["key"]]["data"] == snapshot


async def test_adhoc_jobs_through_actions(hass, entry, rooms, people):  # BR-ADHOC, BR-TIME
    r = await call(hass, "add_job", response=True, name="Clean the windows", kind="adhoc", room="Lounge",
                   estimate_minutes=45)
    await hass.async_block_till_done()
    assert r["status"] == "needed" and r["next_due"] is None and r["raised_days"] == 0
    state = hass.states.get("sensor.clean_the_windows")
    assert state.state == "needed" and state.attributes["kind"] == "adhoc" and state.attributes["estimate_minutes"] == 45
    assert state.attributes["every_days"] is None and state.attributes["next_due"] is None
    assert state.attributes["days_until_due"] is None and state.attributes["raised"]
    assert hass.states.get("button.clean_the_windows_done") is not None

    done = async_capture_events(hass, f"{DOMAIN}_job_done")
    r = await call(hass, "complete_job", response=True, job="Clean the windows", minutes=50,
                   context=Context(user_id=people.id))
    assert r["status"] == "idle" and r["durations"][-1]["minutes"] == 50
    assert done[-1].data["kind"] == "adhoc" and done[-1].data["minutes"] == 50 and done[-1].data["by"] == "person.elijah"
    assert hass.states.get("sensor.clean_the_windows").state == "idle"
    await call(hass, "raise_job", job="Clean the windows")
    assert hass.states.get("sensor.clean_the_windows").state == "needed"

    # Recurring jobs: every_days is required, and the done event says so.
    with pytest.raises(ServiceValidationError, match="needs how often"):
        await call(hass, "add_job", name="Mop the floors")
    with pytest.raises(vol.Invalid):
        await call(hass, "add_job", name="Mop the floors", every_days=7, estimate_minutes=1441)
    await call(hass, "add_job", name="Mop the floors", every_days=7, kind="recurring")
    await call(hass, "complete_job", job="Mop the floors")
    assert done[-1].data["kind"] == "recurring" and done[-1].data["minutes"] is None
    with pytest.raises(ServiceValidationError, match="Only ad hoc"):
        await call(hass, "raise_job", job="Mop the floors")

    # Kind changes through update_job; the entities stay the same.
    await call(hass, "update_job", job="Mop the floors", kind="adhoc", estimate_minutes=20)
    state = hass.states.get("sensor.mop_the_floors")
    assert state.state == "idle" and state.attributes["every_days"] is None and state.attributes["estimate_minutes"] == 20
    await call(hass, "update_job", job="Mop the floors", kind="recurring", every_days=7, estimate_minutes=None)
    state = hass.states.get("sensor.mop_the_floors")
    assert state.state == "done" and state.attributes["days_until_due"] == 7 and state.attributes["estimate_minutes"] is None


async def test_websocket_groups_jobs_by_room(hass, entry, rooms, hass_ws_client):  # BR-JOB-05
    await call(hass, "add_job", name="Gutters", every_days=90)
    await call(hass, "add_job", name="Clean the windows", kind="adhoc", room="Lounge")
    await call(hass, "add_job", name="Wipe the benches", every_days=1, room="Kitchen")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    names = {j["id"]: j["name"] for j in event["jobs"]}
    assert [(g["room"], [names[i] for i in g["job_ids"]]) for g in event["job_groups"]] == [
        ("Kitchen", ["Wipe the benches"]), ("Lounge", ["Clean the windows"]), (None, ["Gutters"])]


async def test_deleting_an_area_moves_its_jobs_to_no_room(hass, entry, rooms):  # spec 5.7
    await call(hass, "add_job", name="Wipe the benches", every_days=1, room="Kitchen")
    await hass.async_block_till_done()
    ar.async_get(hass).async_delete(rooms["Kitchen"])
    await hass.async_block_till_done()
    job = entry.runtime_data.model.find_job("Wipe the benches")
    assert job["area_id"] is None and hass.states.get("sensor.wipe_the_benches").attributes["room"] is None


# ================================================================ 0.6.0: sessions and once-off jobs


async def test_session_entities_actions_and_end(hass, sydney, entry, rooms, people):  # BR-SES-01..08
    await call(hass, "add_job", name="Vacuum", every_days=7, room="Lounge", estimate_minutes=30)
    await call(hass, "add_job", name="Dust", every_days=14, room="Lounge")
    r = await call(hass, "start_session", response=True, jobs=["Vacuum", "Dust"], available_minutes=60,
                   context=Context(user_id=people.id))
    await hass.async_block_till_done()
    assert r["name"] == "Session Thu 3 Dec" and r["started_by"] == "person.elijah" and r["total"] == 2
    state = hass.states.get("sensor.household_session_thu_3_dec")
    assert state.state == "active" and state.attributes["planned_minutes"] == 30
    assert state.attributes["unknown_count"] == 1 and state.attributes["remaining_minutes"] == 30
    assert hass.states.get("sensor.household_sessions").state == "1"
    assert hass.states.get("sensor.vacuum").attributes["session"] == "Session Thu 3 Dec"

    # The session's to-do list: ticking marks the job done.
    todo = "todo.household_session_thu_3_dec"
    assert hass.states.get(todo).state == "2"
    await hass.services.async_call("todo", "update_item", {"entity_id": todo, "item": "Vacuum", "status": "completed"},
                                   blocking=True, context=Context(user_id=people.id))
    assert hass.states.get("sensor.vacuum").state == "done"
    assert hass.states.get("sensor.vacuum").attributes["last_done_by"] == "person.elijah"
    await hass.services.async_call("todo", "update_item", {"entity_id": todo, "item": "Vacuum", "status": "needs_action"},
                                   blocking=True)
    assert hass.states.get("sensor.vacuum").state == "due"  # unticked: back as it was
    with pytest.raises(ServiceValidationError, match="no job called 'Nope'"):
        await hass.services.async_call("todo", "add_item", {"entity_id": todo, "item": "Nope"}, blocking=True)
    await hass.services.async_call("todo", "remove_item", {"entity_id": todo, "item": "Dust"}, blocking=True)
    assert hass.states.get(todo).state == "1"
    await hass.services.async_call("todo", "add_item", {"entity_id": todo, "item": "dust"}, blocking=True)
    assert hass.states.get(todo).state == "2"

    # A second session: now actions must say which.
    await call(hass, "start_session", name="Before guests")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_sessions").state == "2"
    with pytest.raises(ServiceValidationError, match="say which session"):
        await call(hass, "end_session")
    with pytest.raises(ServiceValidationError, match="already in session"):
        await call(hass, "add_to_session", job="Vacuum", session="Before guests")
    await call(hass, "rename_session", session="before guests", name="Guests", available_minutes=45)
    await hass.async_block_till_done()
    guests = hass.states.get("sensor.household_session_before_guests")  # the entity id stays
    assert guests.attributes["available_minutes"] == 45 and guests.name == "Household Guests"

    await call(hass, "set_session_job", job="Vacuum", minutes=25)
    ended = async_capture_events(hass, f"{DOMAIN}_session_ended")
    r = await call(hass, "end_session", response=True, session="Session Thu 3 Dec")
    await hass.async_block_till_done()
    assert r["done"] == [{"name": "Vacuum", "minutes": 25, "by": None}] and r["not_done"] == ["Dust"]
    assert ended[-1].data["not_done"] == ["Dust"] and ended[-1].data["entry_id"] == entry.entry_id
    # Its entities are gone, registry and all, so the name can be used again.
    assert hass.states.get("sensor.household_session_thu_3_dec") is None
    assert er.async_get(hass).async_get("todo.household_session_thu_3_dec") is None
    assert hass.states.get("sensor.dust").state == "due"
    await call(hass, "start_session", name="Session Thu 3 Dec")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_session_thu_3_dec").state == "active"


async def test_sessions_survive_a_restart_and_end_after_a_day(hass, sydney, entry, freezer):  # BR-SES-09
    await call(hass, "start_session", name="Weekend")
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_session_weekend").state == "active"
    freezer.move_to("2026-12-04 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_session_weekend").state == "active"  # not a day yet
    freezer.move_to("2026-12-05 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_session_weekend") is None
    assert hass.states.get("sensor.household_sessions").state == "0"


async def test_once_off_job_goes_a_week_after_done(hass, sydney, entry, freezer):  # BR-ONCE-01..03
    r = await call(hass, "add_job", response=True, name="Fix the gate", kind="once off")
    await hass.async_block_till_done()
    assert r["kind"] == "once" and hass.states.get("sensor.fix_the_gate").state == "needed"
    await call(hass, "complete_job", job="Fix the gate")
    assert hass.states.get("sensor.fix_the_gate").state == "done"
    freezer.move_to("2026-12-09 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fix_the_gate").state == "done"
    freezer.move_to("2026-12-10 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fix_the_gate") is None


async def test_snapshot_has_sessions_and_pick_groups(hass, entry, rooms, people, hass_ws_client):  # BR-SES-02
    await call(hass, "add_job", name="Vacuum", every_days=7, room="Lounge")
    await call(hass, "start_session", name="Sat", jobs=["Vacuum"])
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    snap = (await ws.receive_json())["event"]
    assert snap["sessions"][0]["name"] == "Sat" and snap["sessions"][0]["jobs"][0]["room"] == "Lounge"
    assert snap["pick_groups"][0]["room"] == "Lounge" and snap["jobs"][0]["session"] == "Sat"
