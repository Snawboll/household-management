"""Integration tests against a real (test) Home Assistant."""

from __future__ import annotations

import copy
from datetime import timedelta
import json
from pathlib import Path

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)
import voluptuous as vol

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
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam", "user_id": hass_admin_user.id})
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex", "user_id": "alex-user"})
    return hass_admin_user


async def test_job_is_a_device_in_its_room(hass, entry, rooms, people):  # BR-JOB-01..04
    r = await call(hass, "add_job", response=True, name="Wipe out the fridge", every_days=7,
                   room="Kitchen", owner="person.alex", note="Bin the old jars too")
    await hass.async_block_till_done()
    assert r["status"] == "due" and r["room"] == "Kitchen"
    state = hass.states.get("sensor.wipe_out_the_fridge")
    assert state.state == "due" and state.attributes["owner"] == "person.alex" and state.attributes["note"] == "Bin the old jars too"
    assert state.attributes["room"] == "Kitchen"
    ent = er.async_get(hass).async_get("sensor.wipe_out_the_fridge")
    device = dr.async_get(hass).async_get(ent.device_id)
    assert device.area_id == rooms["Kitchen"] and device.name == "Wipe out the fridge"

    # The Done button records who pressed it, and the job's clock restarts.
    done = async_capture_events(hass, f"{DOMAIN}_job_done")
    await hass.services.async_call("button", "press", {"entity_id": "button.wipe_out_the_fridge_done"},
                                   blocking=True, context=Context(user_id=people.id))
    state = hass.states.get("sensor.wipe_out_the_fridge")
    assert state.state == "done" and state.attributes["last_done_by"] == "person.sam"
    assert state.attributes["days_until_due"] == 7 and done[-1].data["by"] == "person.sam"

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


async def test_websocket_snapshot(hass, entry, rooms, people, hass_ws_client):
    await call(hass, "add_job", name="Gutters", every_days=90, room=rooms["Lounge"])
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    assert event["jobs"][0]["name"] == "Gutters" and event["jobs"][0]["room"] == "Lounge"
    assert [a["name"] for a in event["areas"]] == ["Kitchen", "Lounge", "Study"]
    assert "project" not in event and "rooms" not in event
    assert {p["entity_id"] for p in event["people"]} == {"person.sam", "person.alex"}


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
    assert sheets["every_days"] == 7 and sheets["owner"] == "person.alex"
    assert hass.states.get("sensor.household_session_bathroom").attributes["sticky"] is True

    # Saved as minor version 3 with nothing lost: every old field is still there, unchanged.
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    saved = hass_storage[stored["key"]]
    assert (saved["version"], saved["minor_version"]) == (1, 4)
    new = saved["data"]
    for before, after in zip(old["jobs"], new["jobs"][:len(old["jobs"])], strict=True):
        assert {k: after[k] for k in before} == before
        assert (after["kind"], after["estimate_minutes"], after["durations"], after["timer"], after["raised"]) == (
            "recurring", None, [], None, None)
    # Room projects (NFR-04): the old data is kept as it was, and each room task is now a job.
    for key in ("project", "room_tasks", "room_history"):
        assert new["legacy_rooms"][key] == old[key], key
    assert new["room_log"] == old["room_log"]
    assert {j["name"] for j in new["jobs"][len(old["jobs"]):]} == {t["name"] for t in old["room_tasks"]}
    # The planning project became a sticky session for its room (BR-SES-14).
    (session,) = new["sessions"].values()
    assert session["sticky"] and session["area_id"] == old["project"]["area_id"] and session["name"] == "Bathroom"
    assert new["session_log"] == []

    # Round trip: loading what 0.9.0 saved gives the same data back.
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
    assert done[-1].data["kind"] == "adhoc" and done[-1].data["minutes"] == 50 and done[-1].data["by"] == "person.sam"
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


async def test_deleting_an_area_moves_its_jobs_to_no_room(hass, entry, rooms):  # BR-JOB-04
    await call(hass, "add_job", name="Wipe the benches", every_days=1, room="Kitchen")
    await hass.async_block_till_done()
    ar.async_get(hass).async_delete(rooms["Kitchen"])
    await hass.async_block_till_done()
    job = entry.runtime_data.model.find_job("Wipe the benches")
    assert job["area_id"] is None and hass.states.get("sensor.wipe_the_benches").attributes["room"] is None


# ================================================================ 0.6.0: sessions and once-off jobs


async def test_session_entities_actions_and_end(hass, sydney, entry, rooms, people):  # BR-SES-01..08, BR-SES-10/11
    await call(hass, "add_job", name="Vacuum", every_days=7, room="Lounge", estimate_minutes=30)
    await call(hass, "add_job", name="Dust", every_days=30, room="Lounge")
    r = await call(hass, "start_session", response=True, jobs=["Vacuum", "Dust"], available_minutes=60,
                   context=Context(user_id=people.id))
    await hass.async_block_till_done()
    assert r["name"] == "Session Thu 3 Dec" and r["started_by"] == "person.sam" and r["total"] == 2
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
    assert hass.states.get("sensor.vacuum").attributes["last_done_by"] == "person.sam"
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


# ===================================================================== 0.9.0

FIXTURE_060 = Path(__file__).parent / "fixtures" / "storage_0_6_0.json"


async def test_0_6_0_room_projects_become_jobs_and_a_sticky_session(hass, hass_storage, freezer):  # NFR-04
    """Storage written by 0.6.0: room tasks become ad hoc jobs, the project a sticky session,
    the old room entities go with a repair issue, and the rest is untouched."""
    from homeassistant.helpers import issue_registry as ir

    await hass.config.async_set_time_zone("Australia/Sydney")
    freezer.move_to("2026-12-13 09:00:00+11:00")
    stored = json.loads(FIXTURE_060.read_text())
    entry_id = stored["key"].split(".", 1)[1]
    old = copy.deepcopy(stored["data"])
    hass_storage[stored["key"]] = stored
    reg = ar.async_get(hass)
    for name in ("Kitchen", "Lounge", "Main bedroom"):
        reg.async_create(name)
    ent_reg = er.async_get(hass)
    for platform, key in (("sensor", "room_project"), ("select", "room"), ("todo", "room_project_list")):
        ent_reg.async_get_or_create(platform, DOMAIN, f"{entry_id}_{key}")
    entry = MockConfigEntry(domain=DOMAIN, title="Household", data={"name": "Household"}, unique_id="household",
                            entry_id=entry_id)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for platform, key in (("sensor", "room_project"), ("select", "room"), ("todo", "room_project_list")):
        assert ent_reg.async_get_entity_id(platform, DOMAIN, f"{entry_id}_{key}") is None
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "room_projects_removed")
    assert issue is not None and issue.translation_placeholders["used_by"] == "none found"

    # Old jobs and the old session are as they were.
    for job in old["jobs"]:
        assert hass.states.get(f"sensor.{job['name'].lower().replace(' ', '_')}") is not None
    assert hass.states.get("sensor.household_session_saturday").state == "active"
    # Room tasks are now idle ad hoc jobs in their rooms, keeping their notes.
    oven = hass.states.get("sensor.clean_the_oven")
    assert oven.state == "idle" and oven.attributes["kind"] == "adhoc" and oven.attributes["room"] == "Kitchen"
    assert oven.attributes["note"] == next(t["note"] for t in old["room_tasks"] if t["name"] == "Clean the oven")
    # The planning project is now the room's sticky session, holding its picked task.
    sticky = hass.states.get("sensor.household_session_main_bedroom")
    assert sticky.attributes["sticky"] is True and sticky.attributes["room"] == "Main bedroom"
    assert hass.states.get("todo.household_session_main_bedroom").state == "1"
    wardrobe = hass.states.get("sensor.sort_the_wardrobe")
    assert wardrobe.state == "needed" and wardrobe.attributes["session"] == "Main bedroom"

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    saved = hass_storage[stored["key"]]
    assert saved["minor_version"] == 4
    assert saved["data"]["legacy_rooms"]["room_tasks"] == old["room_tasks"]
    assert saved["data"]["legacy_rooms"]["project"] == old["project"]


async def test_labels_through_actions_and_on_events(hass, sydney, entry, rooms, people):  # BR-LABEL-01..03, BR-LABEL-05, BR-MAT-03
    r = await call(hass, "add_job", response=True, name="Water the plants", every_days=3, room="Lounge",
                   labels="Garden, Weekly", materials="Plant food, Watering can")
    await hass.async_block_till_done()
    assert set(r["labels"]) == {"garden", "weekly"} and r["materials"] == ["Plant food", "Watering can"]
    await call(hass, "add_job", name="Mow the lawn", every_days=14, labels="garden")
    await call(hass, "add_job", name="Dust", every_days=7)
    state = hass.states.get("sensor.water_the_plants").attributes
    assert set(state["labels"]) == {"garden", "weekly"} and state["materials"] == ["Plant food", "Watering can"]

    # A label added in HA's own UI to the job's entity counts too.
    ent_reg = er.async_get(hass)
    from homeassistant.helpers import label_registry as lr
    other = lr.async_get(hass).async_create("Outside")
    ent_reg.async_update_entity("sensor.dust", labels={other.label_id})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dust").attributes["labels"] == ["outside"]

    events = async_capture_events(hass, f"{DOMAIN}_job_done")
    r = await call(hass, "complete_job", response=True, label="Garden")
    await hass.async_block_till_done()
    assert {j["name"] for j in r["jobs"]} == {"Water the plants", "Mow the lawn"}
    assert len(events) == 2
    plants = next(e for e in events if e.data["name"] == "Water the plants")
    assert set(plants.data["labels"]) == {"garden", "weekly"} and plants.data["room"] == "Lounge"

    with pytest.raises(ServiceValidationError, match="no label called 'Nope'"):
        await call(hass, "complete_job", label="Nope")
    lr.async_get(hass).async_create("Spare")
    with pytest.raises(ServiceValidationError, match="No job has the label"):
        await call(hass, "complete_job", label="Spare")
    with pytest.raises(vol.Invalid):
        await call(hass, "complete_job", job="Dust", label="garden")
    with pytest.raises(vol.Invalid):
        await call(hass, "complete_job")

    await call(hass, "update_job", job="Water the plants", labels=[])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.water_the_plants").attributes["labels"] == []
    # The card's picker sends the whole set: one put on the sensor by hand comes off too (BR-LABEL-05).
    await call(hass, "update_job", job="Dust", labels=["outside", "Cleaner"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dust").attributes["labels"] == ["cleaner", "outside"]
    await call(hass, "update_job", job="Dust", labels=["cleaner"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.dust").attributes["labels"] == ["cleaner"]


async def test_coming_due_fires_once_with_labels(hass, sydney, entry, freezer):  # BR-DUE-02/04, BR-MAT-02
    events = async_capture_events(hass, f"{DOMAIN}_job_coming_due")
    await call(hass, "add_job", name="Pay the rates", every_days=90, lead_days=7, labels="bills",
               last_done="2026-09-10T09:00:00+10:00", materials=["Card"])
    await hass.async_block_till_done()
    assert len(events) == 1  # due 9 Dec: within 7 days
    data = events[0].data
    assert data["name"] == "Pay the rates" and data["days_until_due"] == 6 and data["labels"] == ["bills"]
    assert data["materials"] == ["Card"] and data["lead_days"] == 7
    freezer.move_to("2026-12-04 00:00:06+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(events) == 1  # once per due date
    await call(hass, "add_job", name="Later", every_days=90, lead_days=3, last_done="2026-11-30T09:00:00+11:00")
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_skip_and_snooze_through_actions(hass, sydney, entry):  # BR-SKIP-01..05
    await call(hass, "add_job", name="Clean the filter", every_days=30, last_done="2026-11-01T09:00:00+11:00")
    await hass.async_block_till_done()
    skipped = async_capture_events(hass, f"{DOMAIN}_job_skipped")
    snoozed = async_capture_events(hass, f"{DOMAIN}_job_snoozed")
    r = await call(hass, "snooze_job", response=True, job="Clean the filter")
    await hass.async_block_till_done()
    assert r["next_due"] == "2026-12-06" and snoozed[0].data["next_due"] == "2026-12-06"
    assert hass.states.get("sensor.clean_the_filter").attributes["due_override"] == "2026-12-06"
    r = await call(hass, "skip_job", response=True, job="Clean the filter")
    await hass.async_block_till_done()
    assert r["next_due"] == "2027-01-05" and skipped[0].data["next_due"] == "2027-01-05"
    assert hass.states.get("sensor.clean_the_filter").attributes["last_done"].startswith("2026-11-01")
    await call(hass, "add_job", name="Fix the tap", kind="once")
    with pytest.raises(ServiceValidationError, match="Only recurring"):
        await call(hass, "skip_job", job="Fix the tap")
    await call(hass, "complete_job", job="Clean the filter")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.clean_the_filter").attributes["due_override"] is None


async def test_stages_through_button_and_actions(hass, sydney, entry, people):  # BR-STAGE-01..05, BR-STAGE-07
    await call(hass, "add_job", name="Washing", every_days=3, stages=["Fill", "Put on", "Empty"])
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.washing").attributes
    assert (attrs["stage_name"], attrs["stage_number"], attrs["stage_count"]) == ("Fill", 1, 3)
    stage_events = async_capture_events(hass, f"{DOMAIN}_stage_done")
    done_events = async_capture_events(hass, f"{DOMAIN}_job_done")
    await hass.services.async_call("button", "press", {"entity_id": "button.washing_done"}, blocking=True,
                                   context=Context(user_id=people.id))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.washing").attributes["stage_name"] == "Put on"
    assert stage_events[0].data["stage"] == "Fill" and stage_events[0].data["by"] == "person.sam"
    assert hass.states.get("sensor.washing").state == "in_progress"  # BR-STAGE-09
    await call(hass, "complete_stage", job="Washing")
    await call(hass, "complete_stage", job="Washing")
    await hass.async_block_till_done()
    assert len(done_events) == 1 and hass.states.get("sensor.washing").state == "done"
    assert hass.states.get("sensor.washing").attributes["stage_name"] == "Fill"

    # Stages replaced by an action, e.g. from an automation; too few is refused.
    await call(hass, "set_stages", job="Washing", stages=["Sort", "Wash"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.washing").attributes["stages"] == ["Sort", "Wash"]
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_stages", job="Washing", stages=["Only one"])
    await call(hass, "set_stages", job="Washing", stages=[])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.washing").attributes["stages"] == []


async def test_sticky_session_through_actions_and_todo(hass, sydney, entry, rooms, people, freezer):  # BR-SES-12..17
    with pytest.raises(ServiceValidationError, match="needs a room"):
        await call(hass, "start_session", sticky=True)
    with pytest.raises(ServiceValidationError):
        await call(hass, "start_session", room="Study")
    r = await call(hass, "start_session", response=True, sticky=True, room="Study")
    await hass.async_block_till_done()
    assert r["name"] == "Study" and r["sticky"] is True
    with pytest.raises(ServiceValidationError, match="already has a sticky session"):
        await call(hass, "start_session", sticky=True, room="Study")

    # Typing a new name into its list makes a once-off job in the room.
    todo = "todo.household_session_study"
    await hass.services.async_call("todo", "add_item", {"entity_id": todo, "item": "Hang the shelf"}, blocking=True)
    await hass.async_block_till_done()
    shelf = hass.states.get("sensor.hang_the_shelf")
    assert shelf.attributes["kind"] == "once" and shelf.attributes["room"] == "Study"
    assert hass.states.get(todo).state == "1"

    # It is never ended for being old.
    freezer.move_to("2026-12-10 09:00:00+11:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.household_session_study") is not None

    ended = async_capture_events(hass, f"{DOMAIN}_session_ended")
    r = await call(hass, "end_session", response=True, session="Study")
    await hass.async_block_till_done()
    assert r["room"] == "Study" and ended[0].data["sticky"] is True and ended[0].data["room"] == "Study"


async def test_renaming_a_job_renames_its_device(hass, entry, rooms):  # BR-JOB-04
    """The device (and so the entities' friendly names) follow the job's name; the
    entity ids stay as they were."""
    await call(hass, "add_job", name="Tidy", kind="adhoc", room="Lounge")
    await hass.async_block_till_done()
    await call(hass, "update_job", job="Tidy", name="Tidy lounge")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.tidy").attributes["friendly_name"] == "Tidy lounge"
    assert hass.states.get("button.tidy_done").attributes["friendly_name"] == "Tidy lounge Done"
    # A name given to the device in HA itself still wins.
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(er.async_get(hass).async_get("sensor.tidy").device_id)
    dev_reg.async_update_device(device.id, name_by_user="Lounge tidy-up")
    await call(hass, "update_job", job="Tidy lounge", name="Tidy the lounge")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.tidy").attributes["friendly_name"] == "Lounge tidy-up"


async def test_renaming_an_entity_id_keeps_the_jobs_new_name(hass, entry, rooms):  # BR-JOB-04
    """Changing an entity ID makes HA add the entity again; its device must keep the
    job's current name, not the one the job had when the entity was first made."""
    await call(hass, "add_job", name="Clean shower and screen", every_days=14, room="Lounge")
    await hass.async_block_till_done()
    await call(hass, "update_job", job="Clean shower and screen", name="Clean the shower")
    await hass.async_block_till_done()
    ent_reg = er.async_get(hass)
    ent_reg.async_update_entity("sensor.clean_shower_and_screen", new_entity_id="sensor.clean_the_shower")
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get(ent_reg.async_get("sensor.clean_the_shower").device_id)
    assert device.name == "Clean the shower"
    assert hass.states.get("sensor.clean_the_shower").attributes["friendly_name"] == "Clean the shower"
    assert hass.states.get("button.clean_shower_and_screen_done").attributes["friendly_name"] == "Clean the shower Done"


async def test_stage_checklist_actions(hass, sydney, entry):  # BR-STAGE-08..11
    """Tick ahead to a stage, untick back, reopen a finished round; waits show on the sensor."""
    await call(hass, "add_job", name="Chopping board", every_days=90, stages=["Sand", "Oil +1d", "Buff +2h"])
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.chopping_board").attributes
    assert attrs["stages"] == ["Sand", "Oil", "Buff"] and attrs["stage_waits"] == [0, 24, 2]
    await call(hass, "complete_stage", job="Chopping board")
    await hass.async_block_till_done()
    state = hass.states.get("sensor.chopping_board")
    assert state.state == "in_progress" and state.attributes["stage_ready_at"] and state.attributes["round_started"]
    await call(hass, "complete_stage", job="Chopping board", stage="Buff")  # ticks Oil and Buff: done
    await hass.async_block_till_done()
    assert hass.states.get("sensor.chopping_board").state == "done"
    reply = await hass.services.async_call(DOMAIN, "untick_stage", {"job": "Chopping board", "stage": 2},
                                           blocking=True, return_response=True)
    assert reply["stage_name"] == "Oil" and reply["status"] == "in_progress"
    await hass.async_block_till_done()
    assert hass.states.get("sensor.chopping_board").state == "in_progress"
    with pytest.raises(ServiceValidationError, match="isn't ticked"):
        await call(hass, "untick_stage", job="Chopping board", stage="Buff")


async def test_hold_and_release_stage(hass, sydney, entry):  # BR-STAGE-12
    """An automation holds a stage while an appliance runs, then releases it."""
    await call(hass, "add_job", name="Dishes", every_days=1, stages=["Fill", "Put on", "Empty"])
    await call(hass, "complete_stage", job="Dishes", stage="Put on")
    await call(hass, "hold_stage", job="Dishes", reason="Dishwasher running", until="2026-12-14 21:30:00")
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.dishes").attributes
    assert attrs["stage_held"] and attrs["stage_hold_reason"] == "Dishwasher running"
    assert attrs["stage_hold_until"].startswith("2026-12-14T21:30:00+11:00")
    await call(hass, "release_stage", job="Dishes")
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.dishes").attributes
    assert not attrs["stage_held"] and attrs["stage_name"] == "Empty"
    await call(hass, "add_job", name="Bins", every_days=7)
    with pytest.raises(ServiceValidationError, match="no stages"):
        await call(hass, "hold_stage", job="Bins")


async def test_fresh_start_action(hass, sydney, entry):  # BR-JOB-02
    for i in range(3):
        await call(hass, "add_job", name=f"Job {i}", every_days=30)
    reply = await hass.services.async_call(DOMAIN, "fresh_start", {}, blocking=True, return_response=True)
    assert reply["moved"] == 3 and len({j["next_due"] for j in reply["jobs"]}) == 3
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.job_0").attributes
    assert attrs["overdue"] is False and attrs["routine"] is False


async def test_routine_is_a_label(hass, sydney, entry):  # BR-UI-15
    await call(hass, "add_job", name="Clean the oven", every_days=90)
    await call(hass, "add_job", name="Feed the cat", every_days=1)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.feed_the_cat").attributes["routine"] is False  # however often
    await call(hass, "update_job", job="Clean the oven", labels=["Routine"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.clean_the_oven").attributes["routine"] is True
    await call(hass, "update_job", job="Clean the oven", labels=[])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.clean_the_oven").attributes["routine"] is False


async def test_timer_actions(hass, sydney, entry, people):  # BR-TIME-02/03/04
    """Start, stop and cancel through actions; the timer is stored, so it survives a reload."""
    await call(hass, "add_job", name="Oven", every_days=90)
    await hass.services.async_call(DOMAIN, "start_timer", {"job": "Oven"}, blocking=True,
                                   context=Context(user_id=people.id))
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.oven").attributes
    assert attrs["timer_started"] and attrs["timer_by"] == "person.sam" and attrs["measured_minutes"] is None
    assert await hass.config_entries.async_reload(entry.entry_id)  # BR-TIME-02: survives a reload
    await hass.async_block_till_done()
    assert hass.states.get("sensor.oven").attributes["timer_started"] == attrs["timer_started"]
    reply = await hass.services.async_call(DOMAIN, "stop_timer", {"job": "Oven", "complete": True},
                                           blocking=True, return_response=True)
    assert reply["last_done"] and reply["timer"] is None and reply["durations"][-1]["timed"]
    await call(hass, "start_timer", job="Oven")
    await call(hass, "cancel_timer", job="Oven")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.oven").attributes["timer_started"] is None
    with pytest.raises(ServiceValidationError, match="no timer running"):
        await call(hass, "stop_timer", job="Oven")


async def test_set_due_date_and_assign_through_actions(hass, sydney, entry, people):  # BR-SKIP-06, BR-JOB-11
    await call(hass, "add_job", name="Fix the tap", kind="once", owner="person.alex")
    await hass.async_block_till_done()
    r = await call(hass, "set_due_date", response=True, job="Fix the tap", date="2026-12-24")
    await hass.async_block_till_done()
    assert r["next_due"] == "2026-12-24"
    attrs = hass.states.get("sensor.fix_the_tap").attributes
    assert attrs["next_due"] == "2026-12-24" and attrs["due_override"] == "2026-12-24"
    with pytest.raises(ServiceValidationError, match="today or a later date"):
        await call(hass, "set_due_date", job="Fix the tap", date="2020-01-01")
    await call(hass, "set_due_date", job="Fix the tap")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fix_the_tap").attributes["next_due"] is None

    await call(hass, "assign_job", job="Fix the tap", person="person.sam")
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.fix_the_tap").attributes
    assert attrs["assignee"] == "person.sam" and attrs["owner"] == "person.alex"
    with pytest.raises(ServiceValidationError, match="isn't a person"):
        await call(hass, "assign_job", job="Fix the tap", person="person.nobody")
    await call(hass, "complete_job", job="Fix the tap")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fix_the_tap").attributes["assignee"] is None
