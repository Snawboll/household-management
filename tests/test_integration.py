"""Integration tests against a real (test) Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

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
