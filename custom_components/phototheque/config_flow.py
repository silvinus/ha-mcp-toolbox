"""Setup of the Photothèque: nothing to type, one option."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback

from .const import CONF_EVERYONE, DOMAIN


class PhotothequeFlow(ConfigFlow, domain=DOMAIN):
    """Add the integration."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a confirmation only."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Photothèque", data={})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options."""
        return PhotothequeOptions()


class PhotothequeOptions(OptionsFlow):
    """Who can see the photos."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """One switch."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        value = self.config_entry.options.get(CONF_EVERYONE, False)
        return self.async_show_form(step_id="init", data_schema=vol.Schema({vol.Required(CONF_EVERYONE, default=value): bool}))
