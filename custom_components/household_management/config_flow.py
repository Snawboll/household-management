"""Config flow for Household Management: one per household, and its feature switches."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import CONF_NAME, DOMAIN
from .features import CONF_FEATURES, CONF_FEEDBACK_LIST, DEFAULT_FEEDBACK_LIST, FEATURES, features_on


class HouseholdManagementConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up household jobs and sessions."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            name = user_input[CONF_NAME].strip() or "Household"
            return self.async_create_entry(title=name, data={CONF_NAME: name})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_NAME, default="Household"): str}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FeaturesFlow()


class FeaturesFlow(OptionsFlow):
    """BR-FEAT-01: Configure is one page of feature switches and the feedback list."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={
                CONF_FEATURES: sorted(f for f in FEATURES if user_input.get(f)),
                CONF_FEEDBACK_LIST: user_input.get(CONF_FEEDBACK_LIST) or DEFAULT_FEEDBACK_LIST,
            })
        on = features_on(self.config_entry.options)
        schema: dict[Any, Any] = {
            vol.Optional(fid, default=fid in on): selector.BooleanSelector() for fid in FEATURES
        }
        schema[vol.Optional(
            CONF_FEEDBACK_LIST,
            default=self.config_entry.options.get(CONF_FEEDBACK_LIST, DEFAULT_FEEDBACK_LIST),
        )] = selector.EntitySelector(selector.EntitySelectorConfig(domain="todo"))
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema))
