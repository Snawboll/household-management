"""Drive the real card in Chromium against a live (test) Home Assistant.

Skipped unless Node and Playwright are available. Screenshots go to
$HM_SCREENSHOTS (default: a temp dir).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess

from homeassistant.helpers import area_registry as ar, label_registry as lr
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.household_management.const import DOMAIN
from custom_components.household_management.features import FEATURES, Feature

ROOT = Path(__file__).parents[1]
CARD = ROOT / "custom_components" / DOMAIN / "www" / "household-management-card.js"


def _playwright_available() -> bool:
    if not shutil.which("node"):
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode == 0


pytestmark = [
    pytest.mark.skipif(not _playwright_available(), reason="needs node + playwright"),
    pytest.mark.enable_socket,
]


async def test_card_end_to_end(socket_enabled, hass, entry, aiohttp_client, hass_access_token, tmp_path):
    reg = ar.async_get(hass)
    for room in ("Kitchen", "Lounge", "Main bedroom", "Bathroom"):
        reg.async_create(room)
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    now = dt_util.now()
    for name, every, room, owner, ago in (
        ("Change the sheets", 8, "Main bedroom", "person.alex", 11),
        ("Wipe out the fridge", 30, "Kitchen", None, 28),
        ("Feed the cat", 1, None, None, 2),
        ("Clean the shower screen", 14, "Bathroom", "person.sam", 13),
        ("Clear the gutters", 90, None, None, 10),
        ("<b>Hack</b>", 30, None, None, 1),
    ):
        await hass.services.async_call(DOMAIN, "add_job", {
            "name": name, "every_days": every, **({"room": room} if room else {}),
            **({"owner": owner} if owner else {}), "last_done": (now - timedelta(days=ago)).isoformat(),
            **({"labels": ["Weekly"], "materials": ["Spray", "Cloth"],
                "note": "Top shelf first.\nThrow out anything past its date."} if name == "Wipe out the fridge" else {}),
            **({"action": "Clean", "object": "gutters"} if name == "Clear the gutters" else {}),
            # BR-UI-15: a routine is a job with the Routine label.
            **({"labels": ["Routine"]} if name in ("Change the sheets", "Feed the cat", "Clean the shower screen") else {}),
        }, blocking=True)
    await hass.async_block_till_done()
    labels = lr.async_get(hass)
    labels.async_update(labels.async_get_label_by_name("Weekly").label_id, color="#7e57c2", icon="mdi:calendar-week")

    client = await aiohttp_client(hass.http.app)
    base = str(client.make_url("")).rstrip("/")
    out = Path(os.environ.get("HM_SCREENSHOTS", tmp_path))
    out.mkdir(parents=True, exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        "node", str(ROOT / "tests" / "e2e" / "drive.js"), base, hass_access_token, str(out), str(CARD),
        hass.config.time_zone,  # the browser keeps HA's day, as at home
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    lines = [ln for ln in stdout.decode().splitlines() if ln.startswith("{")]
    assert lines, stderr.decode()[-2000:]
    result = json.loads(lines[-1])
    assert result["ok"], result.get("error")
    assert result["errors"] == [], result["errors"]

    # What the card did, checked in HA.
    assert hass.states.get("sensor.change_the_sheets").state == "done"
    assert sorted(hass.states.get("sensor.change_the_sheets").attributes["labels"]) == ["cleaner", "routine", "weekly"]  # BR-LABEL-05
    assert hass.states.get("sensor.wipe_out_the_fridge").attributes["labels"] == []
    vac = hass.states.get("sensor.vacuum_the_couch")
    assert vac is not None and vac.attributes["room"] == "Lounge" and vac.attributes["every_days"] == 14
    assert vac.attributes["kind"] == "recurring" and vac.attributes["estimate_minutes"] == 15
    windows = hass.states.get("sensor.clean_the_windows")
    assert windows.state == "needed" and windows.attributes["kind"] == "adhoc" and windows.attributes["every_days"] is None
    assert windows.attributes["estimate_minutes"] == 45 and windows.attributes["last_done"] and windows.attributes["room"] == "Lounge"
    # Stages, materials, lead time, skip and snooze, from the card.
    washing = hass.states.get("sensor.do_the_washing").attributes
    assert washing["stages"] == ["Fill", "Put on", "Empty"] and washing["stage_name"] == "Empty"
    assert washing["stage_waits"] == [0, 0, 8] and hass.states.get("sensor.do_the_washing").state == "in_progress"
    assert washing["materials"] == ["Detergent", "Pegs"]
    gutters = hass.states.get("sensor.clear_the_gutters").attributes
    # Snoozed, then a date set by hand, then back to its schedule (BR-SKIP-06); next time set and cleared (BR-JOB-11).
    assert gutters["lead_days"] == 7 and gutters["due_override"] is None and gutters["assignee"] is None
    assert hass.states.get("sensor.clean_the_windows").attributes["next_due"] is None
    assert hass.states.get("sensor.wipe_out_the_fridge").attributes["due_override"]
    assert hass.states.get("sensor.clean_the_windows") is not None  # one tap on Delete only asks
    model = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.model
    # Sessions and once-off jobs, from the card.
    log = next(x for x in model.data["session_log"] if x["name"] == "Saturday morning")
    assert model.data["session_log"][-1]["name"] == "Quick tidy"  # the suggest check's session
    assert log["name"] == "Saturday morning" and [d["name"] for d in log["done"]] == ["Vacuum the couch"]
    assert log["not_done"] == ["Clean the windows"] and log["available_minutes"] == 60
    plain, room = sorted(model.sessions.values(), key=lambda x: x["sticky"])
    assert plain["available_minutes"] is None and room["sticky"] and room["name"] == "Lounge"
    mirror = hass.states.get("sensor.hang_the_mirror")
    assert mirror.state == "done" and mirror.attributes["kind"] == "once" and mirror.attributes["room"] == "Lounge"
    gate = hass.states.get("sensor.fix_the_gate")
    assert gate.state == "done" and gate.attributes["kind"] == "once" and gate.attributes["owner"] == "person.alex"


async def _drive(script, hass, aiohttp_client, hass_access_token, tmp_path):
    client = await aiohttp_client(hass.http.app)
    base = str(client.make_url("")).rstrip("/")
    out = Path(os.environ.get("HM_SCREENSHOTS", tmp_path))
    out.mkdir(parents=True, exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        "node", str(ROOT / "tests" / "e2e" / script), base, hass_access_token, str(out), str(CARD),
        hass.config.time_zone, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    lines = [ln for ln in stdout.decode().splitlines() if ln.startswith("{")]
    assert lines, stderr.decode()[-2000:]
    result = json.loads(lines[-1])
    assert result["ok"], result.get("error")
    assert result["errors"] == [], result["errors"]


async def test_card_with_features_on(socket_enabled, hass, entry, aiohttp_client, hass_access_token, tmp_path,
                                     monkeypatch):  # BR-FEAT-04, BR-UNDO-04, BR-SCHED-02, BR-SEASON-03
    monkeypatch.setitem(FEATURES, "demo", Feature("Demo", "A made-up feature for the tests."))
    hass.config.config_dir = str(tmp_path)  # Local To-do keeps its list in .storage
    (tmp_path / ".storage").mkdir()
    todo = MockConfigEntry(domain="local_todo", data={"todo_list_name": "Jobs feedback", "storage_key": "jobs_feedback"})
    todo.add_to_hass(hass)
    assert await hass.config_entries.async_setup(todo.entry_id)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {f: True for f in FEATURES})
    await hass.async_block_till_done()
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    await hass.services.async_call(DOMAIN, "add_job", {"name": "Mop", "every_days": 7}, blocking=True)

    await _drive("features.js", hass, aiohttp_client, hass_access_token, tmp_path)

    got = await hass.services.async_call("todo", "get_items", {}, target={"entity_id": "todo.jobs_feedback"},
                                         blocking=True, return_response=True)
    items = {i["summary"]: i.get("description") for i in got["todo.jobs_feedback"]["items"]}
    assert items["Demo"].endswith(": Handy so far") and items["Feature switches"].endswith(": Easy to find")
    mop = hass.states.get("sensor.mop").attributes
    assert mop["schedule_rule"] == "FREQ=WEEKLY;BYDAY=TU" and len(mop["active_months"]) == 1


async def test_card_api(socket_enabled, hass, entry, aiohttp_client, hass_access_token, tmp_path):
    # BR-API-01..05: <household-job-tile> and openJob, as another card uses them.
    for data in ({"name": "Mop", "every_days": 7}, {"name": "Water plants", "every_days": 3},
                 {"name": "Fix tap", "kind": "adhoc", "raised": False}):
        await hass.services.async_call(DOMAIN, "add_job", data, blocking=True)
    model = entry.runtime_data.model
    out = Path(os.environ.get("HM_SCREENSHOTS", tmp_path))
    out.mkdir(parents=True, exist_ok=True)
    (out / "api-jobs.json").write_text(json.dumps({j["name"]: j["id"] for j in model.jobs}))
    before = model.next_due(model.find_job("Mop"))

    await _drive("api.js", hass, aiohttp_client, hass_access_token, tmp_path)

    assert model.next_due(model.find_job("Mop")) > before  # snoozed by a day
    assert model.find_job("Water plants")["last_done"] and model.find_job("Fix tap")["raised"]
