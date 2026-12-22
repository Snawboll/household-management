"""Household Management: household jobs, sessions to do them in, and hooks for automations."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .frontend import async_remove_card_resource, async_setup_frontend
from .manager import HouseholdManager
from .services import async_setup_services
from .websocket import async_setup_websocket

PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HouseholdConfigEntry = ConfigEntry[HouseholdManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    async_setup_websocket(hass)
    await async_setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HouseholdConfigEntry) -> bool:
    manager = HouseholdManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    manager.remove_orphan_session_entities()
    manager.remove_room_project_entities()
    # The household's own device first: each job's device hangs off it.
    manager.device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        entry_type=dr.DeviceEntryType.SERVICE,
    ).id
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    manager.apply_areas()  # put each job device in its room
    manager.async_start()
    # BR-FEAT-01: switching a feature on or off in Configure reloads the integration.
    entry.async_on_unload(entry.add_update_listener(_options_changed))
    return True


async def _options_changed(hass: HomeAssistant, entry: HouseholdConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: HouseholdConfigEntry) -> bool:
    entry.runtime_data.async_stop()
    await entry.runtime_data.async_save()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await HouseholdManager.async_remove_store(hass, entry.entry_id)
    await async_remove_card_resource(hass)
