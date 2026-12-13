"""Setup in the UI: pick the task list, the person and the phone.

Everything else (repeat times, snooze, "already there") has a sensible default
and can be changed later under Configure.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_ALREADY_THERE,
    CONF_NOTIFY,
    CONF_PERSON,
    CONF_REPEAT,
    CONF_SNOOZE,
    CONF_TODO,
    DEFAULT_SNOOZE,
    DOMAIN,
    PRIORITY,
)
from .logic import ALREADY_THERE_CHOICES, ALREADY_THERE_NOW


def _phones(hass: HomeAssistant) -> list[str]:
    return sorted(s for s in hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))


def _phone_selector(phones: list[str]) -> selector.SelectSelector:
    return selector.SelectSelector(selector.SelectSelectorConfig(options=phones, mode=selector.SelectSelectorMode.DROPDOWN))


def _minutes(lowest: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=lowest, max=24 * 60, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="min"
        )
    )


class NudgeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NudgeOptionsFlow:
        return NudgeOptionsFlow()

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(f"{user_input[CONF_TODO]}|{user_input[CONF_PERSON]}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title="Nudge", data=user_input)

        phones = _phones(self.hass)
        if not phones:
            return self.async_abort(reason="no_phone")

        schema = vol.Schema(
            {
                vol.Required(CONF_TODO): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
                vol.Required(CONF_PERSON): selector.EntitySelector(selector.EntitySelectorConfig(domain="person")),
                vol.Required(CONF_NOTIFY, default=phones[0]): _phone_selector(phones),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)


class NudgeOptionsFlow(OptionsFlow):
    """Configure: phone, repeat times, snooze and "already there".

    The task list and person stay fixed: they identify this Nudge. Add Nudge
    again for another list or person.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data={k: _clean(v) for k, v in user_input.items()})

        entry = self.config_entry
        opts = entry.options
        phone = opts.get(CONF_NOTIFY, entry.data[CONF_NOTIFY])
        phones = _phones(self.hass)
        if phone not in phones:  # keep the current one even if it's offline
            phones = sorted({*phones, phone})

        fields: dict[Any, Any] = {
            vol.Required(CONF_NOTIFY, default=phone): _phone_selector(phones),
            vol.Required(CONF_ALREADY_THERE, default=opts.get(CONF_ALREADY_THERE, ALREADY_THERE_NOW)): (
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(ALREADY_THERE_CHOICES),
                        mode=selector.SelectSelectorMode.LIST,
                        translation_key=CONF_ALREADY_THERE,
                    )
                )
            ),
        }
        for priority, cfg in PRIORITY.items():
            key = CONF_REPEAT.format(priority)
            fields[vol.Required(key, default=opts.get(key, cfg["repeat"] or 0))] = _minutes(0)
        fields[vol.Required(CONF_SNOOZE, default=opts.get(CONF_SNOOZE, DEFAULT_SNOOZE))] = _minutes(1)

        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))


def _clean(value: Any) -> Any:
    """NumberSelector returns floats; store whole minutes."""
    return int(value) if isinstance(value, float) else value
