"""Setup in the UI: pick the task list, the person and the phone."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import selector

from .const import CONF_NOTIFY, CONF_PERSON, CONF_TODO, DOMAIN


class NudgeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(f"{user_input[CONF_TODO]}|{user_input[CONF_PERSON]}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title="Nudge", data=user_input)

        phones = sorted(s for s in self.hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))
        if not phones:
            return self.async_abort(reason="no_phone")

        schema = vol.Schema(
            {
                vol.Required(CONF_TODO): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
                vol.Required(CONF_PERSON): selector.EntitySelector(selector.EntitySelectorConfig(domain="person")),
                vol.Required(CONF_NOTIFY, default=phones[0]): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=phones, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)
