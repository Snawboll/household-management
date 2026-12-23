"""The integration API (docs/INTEGRATION_API.md) still offers everything it lists (BR-API-06)."""

from __future__ import annotations

from pathlib import Path
import re

from homeassistant.helpers import entity_registry as er

from custom_components.household_management import model as m
from custom_components.household_management.const import DOMAIN

DOC = Path(__file__).parent.parent / "docs" / "INTEGRATION_API.md"


def _section(title: str) -> str:
    text = DOC.read_text()
    start = text.index(f"\n## {title}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end > 0 else None]


def _names(title: str, table: int = 0) -> list[str]:
    """The backticked names in the first column of a section's nth table."""
    tables = [b for b in _section(title).split("\n\n") if b.startswith("|")]
    rows = tables[table].splitlines()[2:]  # past the header and its rule
    return [n for row in rows for n in re.findall(r"`([a-z_]+)`", row.split("|")[1])]


def test_doc_is_version_1():
    assert DOC.read_text().startswith("# Household Management integration API, version 1\n")


async def test_job_sensor_offers_what_is_listed(hass, entry):  # BR-API-06
    await hass.services.async_call(DOMAIN, "add_job", {"name": "Mop", "every_days": 7}, blocking=True)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.mop")
    listed = _names("Job sensor")
    assert len(listed) > 20
    assert set(listed) <= set(state.attributes), set(listed) - set(state.attributes)
    assert set(m.STATUSES) == {"due", "soon", "done", "needed", "idle", "in_progress"}
    assert state.state in m.STATUSES
    # Feature attributes are absent while their switch is off.
    assert not set(_names("Job sensor", 1)) & set(state.attributes)

    # Unique ids as listed, found by platform.
    reg = er.async_get(hass)
    ours = {e.unique_id: e for e in reg.entities.values() if e.platform == DOMAIN}
    job_id = state.attributes["job_id"]
    assert ours[f"{entry.entry_id}_job_{job_id}_status"].domain == "sensor"
    assert ours[f"{entry.entry_id}_job_{job_id}_done"].domain == "button"
    assert ours[f"{entry.entry_id}_sessions"].domain == "sensor"


async def test_session_sensor_offers_what_is_listed(hass, entry):  # BR-API-06
    r = await hass.services.async_call(DOMAIN, "start_session", {"name": "Saturday"}, blocking=True, return_response=True)
    await hass.async_block_till_done()
    sid = r["session_id"] if "session_id" in r else r["id"]
    reg = er.async_get(hass)
    ours = {e.unique_id: e for e in reg.entities.values() if e.platform == DOMAIN}
    sensor = ours[f"{entry.entry_id}_session_{sid}"]
    assert ours[f"{entry.entry_id}_session_{sid}_list"].domain == "todo"
    attrs = hass.states.get(sensor.entity_id).attributes
    assert set(_names("Session sensors")) <= set(attrs), set(_names("Session sensors")) - set(attrs)


async def test_actions_and_events_are_there(hass, entry):  # BR-API-06
    actions = _names("Actions")
    assert actions and set(actions) <= set(hass.services.async_services()[DOMAIN])
    events = {v for k, v in vars(m).items() if k.startswith("EVENT_")}
    assert set(_names("Events")) <= events, set(_names("Events")) - events
