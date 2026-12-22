"""Feature switches and feedback (BR-FEAT), with a made-up feature to switch."""

from __future__ import annotations

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.household_management.const import DOMAIN
from custom_components.household_management.features import FEATURES, Feature
from custom_components.household_management.websocket import snapshot


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setitem(FEATURES, "demo", Feature("Demo", "A made-up feature for the tests."))


@pytest.fixture
async def feedback_list(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)  # Local To-do keeps its list in .storage
    (tmp_path / ".storage").mkdir()
    todo = MockConfigEntry(domain="local_todo", data={"todo_list_name": "Jobs feedback", "storage_key": "jobs_feedback"})
    todo.add_to_hass(hass)
    assert await hass.config_entries.async_setup(todo.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("todo.jobs_feedback")
    return "todo.jobs_feedback"


async def _switch(hass, entry, **values):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(flow["flow_id"], values)
    await hass.async_block_till_done()
    return result


async def _items(hass, entity="todo.jobs_feedback"):
    r = await hass.services.async_call("todo", "get_items", {}, target={"entity_id": entity},
                                       blocking=True, return_response=True)
    return {i["summary"]: i.get("description") for i in r[entity]["items"]}


async def test_configure_switches_features(hass, demo, entry):  # BR-FEAT-01/02
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["type"] == "form" and flow["step_id"] == "init"
    fields = {str(k): k for k in flow["data_schema"].schema}
    assert fields["demo"].default() is False  # everything starts off
    assert fields["feedback_list"].default() == "todo.jobs_feedback"
    assert entry.runtime_data.features == frozenset()
    assert snapshot(entry.runtime_data)["features"] == []

    await _switch(hass, entry, demo=True, feedback_list="todo.other")
    assert entry.options == {"features": ["demo"], "feedback_list": "todo.other"}
    manager = entry.runtime_data  # reloaded with the switch on
    assert manager.features == frozenset({"demo"}) and manager.model.features == frozenset({"demo"})
    assert manager.feedback_list == "todo.other"
    assert snapshot(manager)["features"] == [{"id": "demo", "name": "Demo"}]

    # Off again: nothing is deleted, the feature just isn't on.
    await call(hass, "add_job", name="Mop", every_days=7)
    await _switch(hass, entry, demo=False)
    assert entry.runtime_data.features == frozenset() and entry.runtime_data.model.find_job("Mop")


async def test_feature_actions_refuse_while_off(hass, demo, entry):  # BR-FEAT-03
    with pytest.raises(ServiceValidationError, match="Demo is switched off"):
        entry.runtime_data.require("demo")
    await _switch(hass, entry, demo=True)
    entry.runtime_data.require("demo")  # no error


async def test_feedback_goes_to_the_list(hass, demo, entry, feedback_list, hass_admin_user):  # BR-FEAT-04
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam", "user_id": hass_admin_user.id})
    sam = Context(user_id=hass_admin_user.id)
    day = dt_util.now()
    today = f"{day.day} {day:%b}"
    await hass.services.async_call("todo", "add_item", {"item": "Demo", "description": "1 Jan, Alex: first look"},
                                   target={"entity_id": feedback_list}, blocking=True)

    r = await hass.services.async_call(DOMAIN, "add_feedback", {"feature": "demo", "note": "Works  well\nmostly"},
                                       blocking=True, return_response=True, context=sam)
    assert r == {"item": "Demo", "line": f"{today}, Sam: Works well mostly"}
    await hass.services.async_call(DOMAIN, "add_feedback", {"feature": "Feature switches", "note": "Easy to find"},
                                   blocking=True, context=sam)
    items = await _items(hass)
    # Newest first, one line each; a missing item is added.
    assert items["Demo"] == f"{today}, Sam: Works well mostly\n1 Jan, Alex: first look"
    assert items["Feature switches"] == f"{today}, Sam: Easy to find"
    # No person for the login: the user's name, else "Someone".
    await hass.services.async_call(DOMAIN, "add_feedback", {"feature": "Demo", "note": "From the automation"}, blocking=True)
    assert (await _items(hass))["Demo"].startswith(f"{today}, Someone: From the automation\n")

    with pytest.raises(ServiceValidationError, match="isn't a feature"):
        await hass.services.async_call(DOMAIN, "add_feedback", {"feature": "Teleport", "note": "x"}, blocking=True)
    await _switch(hass, entry, feedback_list="todo.missing")
    with pytest.raises(ServiceValidationError, match="todo.missing isn't there"):
        await hass.services.async_call(DOMAIN, "add_feedback", {"feature": "Demo", "note": "x"}, blocking=True)


async def call(hass, service, **data):
    return await hass.services.async_call(DOMAIN, service, data, blocking=True)


async def test_undo_done_through_actions(hass, entry, hass_admin_user):  # BR-UNDO-01/03, BR-FEAT-03, feature off: undo
    from homeassistant.helpers import label_registry as lr
    from pytest_homeassistant_custom_component.common import async_capture_events

    await call(hass, "add_job", name="Mop", every_days=7)
    await call(hass, "add_job", name="Dust", every_days=7, labels=["Weekly"])
    await call(hass, "add_job", name="Vacuum", every_days=7, labels=["Weekly"])
    await hass.async_block_till_done()
    await hass.services.async_call("button", "press", {"entity_id": "button.mop_done"}, blocking=True)
    # Off: refused, and nothing changes.
    with pytest.raises(ServiceValidationError, match="Undo a Done is switched off"):
        await call(hass, "undo_done", job="Mop")
    assert hass.states.get("sensor.mop").state == "done"

    await _switch(hass, entry, undo=True)
    undone = async_capture_events(hass, f"{DOMAIN}_job_undone")
    # The Done button's press is undone (it was pressed before the switch: the record is kept).
    await call(hass, "undo_done", job="Mop")
    assert hass.states.get("sensor.mop").state == "due"
    assert undone[-1].data["name"] == "Mop" and "labels" in undone[-1].data
    # A timer stopped with complete.
    await call(hass, "start_timer", job="Mop")
    await call(hass, "stop_timer", job="Mop", complete=True)
    assert hass.states.get("sensor.mop").state == "done"
    await call(hass, "undo_done", job="Mop")
    assert hass.states.get("sensor.mop").state == "due" and entry.runtime_data.model.find_job("Mop")["durations"] == []
    # A label: every job with it that can be undone.
    label = lr.async_get(hass).async_get_label_by_name("Weekly").label_id
    await call(hass, "complete_job", label=label)
    r = await hass.services.async_call(DOMAIN, "undo_done", {"label": label}, blocking=True, return_response=True)
    assert sorted(j["name"] for j in r["jobs"]) == ["Dust", "Vacuum"]
    with pytest.raises(ServiceValidationError, match="No job labelled"):
        await call(hass, "undo_done", label=label)


async def test_schedule_and_season_through_actions(hass, entry):  # BR-SCHED-01/05, BR-SEASON-01/03, BR-FEAT-03
    # Off: refused, and the sensor has none of their attributes.
    with pytest.raises(ServiceValidationError, match="Fixed schedules is switched off"):
        await call(hass, "add_job", name="Bins", schedule_rule="FREQ=WEEKLY;BYDAY=TU")
    with pytest.raises(ServiceValidationError, match="Seasons is switched off"):
        await call(hass, "add_job", name="Bins", every_days=7, active_months=[10])
    assert entry.runtime_data.model.find_job("Bins") is None
    await call(hass, "add_job", name="Mop", every_days=7)
    await hass.async_block_till_done()
    assert "schedule_text" not in hass.states.get("sensor.mop").attributes
    assert "in_season" not in hass.states.get("sensor.mop").attributes

    await _switch(hass, entry, fixed_schedule=True, seasons=True)
    # A schedule sets how often; a bad one adds nothing.
    with pytest.raises(ServiceValidationError, match="isn't a schedule"):
        await call(hass, "add_job", name="Bins", schedule_rule="FREQ=DAILY")
    assert entry.runtime_data.model.find_job("Bins") is None
    await call(hass, "add_job", name="Bins", schedule_rule="freq=weekly;byday=tu", active_months=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.bins").attributes
    assert attrs["schedule_rule"] == "FREQ=WEEKLY;BYDAY=TU" and attrs["schedule_text"] == "Every Tue"
    assert attrs["every_days"] == 7 and attrs["active_months"] == [] and attrs["in_season"] is None
    await call(hass, "update_job", job="Mop", active_months=[(dt_util.now().month % 12) + 1])
    await hass.async_block_till_done()
    attrs = hass.states.get("sensor.mop").attributes
    assert attrs["in_season"] is False and attrs["season_starts"].endswith("-01")
    # Back to every so many days.
    await call(hass, "update_job", job="Bins", schedule_rule=None, every_days=10)
    assert entry.runtime_data.model.find_job("Bins")["schedule_rule"] is None
