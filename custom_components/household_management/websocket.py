"""Websocket API for the card: a live snapshot of jobs and sessions."""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
import voluptuous as vol

from .const import DOMAIN
from .features import FEATURES
from .people import people


def snapshot(manager) -> dict[str, Any]:
    snap = manager.model.snapshot()
    areas = manager.areas()
    names = {a["area_id"]: a["name"] for a in areas}
    label_info = manager.label_info()
    used: set[str] = set()

    def place(job: dict[str, Any]) -> None:
        job["room"] = names.get(job.get("area_id"))
        job["labels"] = manager.job_labels(job["id"])
        used.update(job["labels"])

    for job in snap["jobs"]:
        place(job)
    for session in snap["sessions"]:
        session["room"] = names.get(session.get("area_id"))
        for job in session["jobs"]:
            place(job)
    for record in snap["session_log"]:
        record["room"] = names.get(record.get("area_id"))
    ids = [a["area_id"] for a in areas]
    # BR-JOB-05: jobs by room, in area name order, "No room" last.
    snap["job_groups"] = [{**g, "room": names.get(g["area_id"])} for g in manager.model.job_groups(ids)]
    # BR-SES-02: the session picker's order.
    snap["pick_groups"] = [
        {**g, "room": names.get(g["area_id"])} for g in manager.model.job_groups(ids, picking=True)
    ]
    return {
        "name": manager.name,
        **snap,
        "areas": areas,
        # Labels on any job, for the card's filter (BR-UI-05) and its label chips (BR-UI-07).
        "labels": sorted(
            ({"label_id": i, "name": i, "color": None, "icon": None, **label_info.get(i, {})} for i in used),
            key=lambda x: x["name"].casefold(),
        ),
        # Every label in HA, for the editor's label picker (BR-LABEL-05).
        "all_labels": sorted(
            ({"label_id": i, **info} for i, info in label_info.items()), key=lambda x: x["name"].casefold()
        ),
        "people": people(manager.hass),
        # BR-FEAT-02: switched-on features, for the card to draw their parts.
        "features": [{"id": f, "name": FEATURES[f].name} for f in sorted(manager.features)],
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "Household Management isn't set up")
        return
    manager = entries[0].runtime_data

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], snapshot(manager)))

    connection.subscriptions[msg["id"]] = manager.async_add_listener(send)
    connection.send_result(msg["id"])
    send()


@callback
def async_setup_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_subscribe)
