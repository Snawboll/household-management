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

import pytest

from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util

from custom_components.household_management.const import DOMAIN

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
    hass.states.async_set("person.kelsie", "home", {"friendly_name": "Kelsie"})
    hass.states.async_set("person.elijah", "home", {"friendly_name": "Elijah"})
    now = dt_util.now()
    for name, every, room, owner, ago in (
        ("Change the sheets", 7, "Main bedroom", "person.kelsie", 8),
        ("Wipe out the fridge", 7, "Kitchen", None, 5),
        ("Clean the shower screen", 14, "Bathroom", "person.elijah", 13),
        ("Clear the gutters", 90, None, None, 10),
        ("<b>Hack</b>", 30, None, None, 1),
    ):
        await hass.services.async_call(DOMAIN, "add_job", {
            "name": name, "every_days": every, **({"room": room} if room else {}),
            **({"owner": owner} if owner else {}), "last_done": (now - timedelta(days=ago)).isoformat(),
        }, blocking=True)
    await hass.async_block_till_done()

    client = await aiohttp_client(hass.http.app)
    base = str(client.make_url("")).rstrip("/")
    out = Path(os.environ.get("HM_SCREENSHOTS", tmp_path))
    out.mkdir(parents=True, exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        "node", str(ROOT / "tests" / "e2e" / "drive.js"), base, hass_access_token, str(out), str(CARD),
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
    vac = hass.states.get("sensor.vacuum_the_couch")
    assert vac is not None and vac.attributes["room"] == "Lounge" and vac.attributes["every_days"] == 14
    assert vac.attributes["kind"] == "recurring" and vac.attributes["estimate_minutes"] == 15
    windows = hass.states.get("sensor.clean_the_windows")
    assert windows.state == "needed" and windows.attributes["kind"] == "adhoc" and windows.attributes["every_days"] is None
    assert windows.attributes["estimate_minutes"] == 45 and windows.attributes["last_done"] and windows.attributes["room"] == "Lounge"
    finished = hass.states.get("sensor.household_room_project")
    assert finished.state == "planning" and finished.attributes["room"] != "Lounge"  # moved on
    model = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.model
    assert model.data["room_log"][-1]["not_done"] == ["Wash the couch cushion covers"]
    lounge = {t["name"]: t for t in model.room_tasks if model.find_room_task(t["id"])}
    assert lounge["Wipe the skirting boards"]["last_done"] and lounge["Wash the couch cushion covers"]["last_done"] is None
    assert {"Dust the shelves", "Clean the windows", "Clean the oven"} <= set(lounge)
    # Sessions and once-off jobs, from the card.
    log = model.data["session_log"][-1]
    assert log["name"] == "Saturday morning" and [d["name"] for d in log["done"]] == ["Vacuum the couch"]
    assert log["not_done"] == ["Clean the windows"] and log["available_minutes"] == 60
    assert len(model.sessions) == 1 and next(iter(model.sessions.values()))["available_minutes"] is None
    gate = hass.states.get("sensor.fix_the_gate")
    assert gate.state == "done" and gate.attributes["kind"] == "once" and gate.attributes["owner"] == "person.kelsie"
