"""Websocket API for the card: a live snapshot of jobs, sessions and the room project."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .people import people


def snapshot(manager) -> dict[str, Any]:
    snap = manager.model.snapshot()
    names = {a["area_id"]: a["name"] for a in manager.areas()}
    for job in snap["jobs"]:
        job["room"] = names.get(job.get("area_id"))
    if snap["project"]:
        snap["project"]["room"] = names.get(snap["project"]["area_id"])
    for record in snap["room_log"]:
        record["room"] = names.get(record["area_id"])
    history = snap["room_history"]
    snap["rooms"] = [
        {**a, "tasks": snap["room_lists"].get(a["area_id"], []), "last_project": history.get(a["area_id"])}
        for a in manager.areas()
    ]
    del snap["room_lists"]
    ids = [a["area_id"] for a in manager.areas()]
    # BR-JOB-05: jobs by room, in area name order, "No room" last.
    snap["job_groups"] = [{**g, "room": names.get(g["area_id"])} for g in manager.model.job_groups(ids)]
    # BR-SES-02: the session picker's order.
    snap["pick_groups"] = [
        {**g, "room": names.get(g["area_id"])} for g in manager.model.job_groups(ids, picking=True)
    ]
    for session in snap["sessions"]:
        for job in session["jobs"]:
            job["room"] = names.get(job.get("area_id"))
    nxt = manager.model.next_room(ids)
    return {
        "name": manager.name,
        **snap,
        "areas": manager.areas(),
        "next_room": {"area_id": nxt, "room": names.get(nxt)} if nxt else None,
        "people": people(manager.hass),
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
