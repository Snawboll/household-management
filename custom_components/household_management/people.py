"""People (HA `person` entities): owners of jobs and who did them."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback

from .model import HouseholdError


@callback
def people(hass: HomeAssistant) -> list[dict[str, Any]]:
    return [
        {"entity_id": s.entity_id, "name": s.name}
        for s in sorted(hass.states.async_all("person"), key=lambda s: s.name.casefold())
    ]


@callback
def check_person(hass: HomeAssistant, person_id: str | None) -> None:
    if person_id and (not person_id.startswith("person.") or hass.states.get(person_id) is None):
        raise HouseholdError(f"'{person_id}' isn't a person in Home Assistant")


@callback
def person_for_user(hass: HomeAssistant, user_id: str | None) -> str | None:
    if not user_id:
        return None
    for state in hass.states.async_all("person"):
        if state.attributes.get("user_id") == user_id:
            return state.entity_id
    return None
