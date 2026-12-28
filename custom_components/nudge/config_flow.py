"""Setup in the UI: the task list and the person, then their phone. And the options."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    ALREADY_THERE_NEXT,
    ALREADY_THERE_NOW,
    CONF_ALREADY_THERE,
    CONF_AUTO_ZONES,
    CONF_CLAUDE_CAP,
    CONF_CLAUDE_KEY,
    CONF_EXTRA_LISTS,
    CONF_NOTIFY,
    CONF_PERSON,
    CONF_QUIET_END,
    CONF_QUIET_START,
    CONF_QUIET_URGENT,
    CONF_REFRESH_SECONDS,
    CONF_SNOOZE,
    CONF_TODO,
    CONF_ZONE_RADIUS,
    CONF_ZONE_SEARCH_KM,
    DOMAIN,
    MIN_REFRESH_SECONDS,
    OPTION_DEFAULTS,
    REPEATING,
    conf_repeat,
)


def _phones(hass: HomeAssistant) -> list[str]:
    return sorted(s for s in hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))


def guess_phone(hass: HomeAssistant, person: str, phones: list[str]) -> str:
    """The person's phone: the notify service named after one of their trackers.

    device_tracker.s25ultra -> mobile_app_s25ultra. Watches and tablets are only
    picked if nothing else matches, since the phone mirrors to the watch anyway.
    """
    state = hass.states.get(person)
    trackers = (state.attributes.get("device_trackers") or []) if state else []
    matches = [m for t in trackers if (m := f"mobile_app_{t.split('.', 1)[1]}") in phones]
    handhelds = [m for m in matches if not any(w in m for w in ("watch", "tablet", "tab_", "ipad"))]
    return (handhelds or matches or phones)[0]


class NudgeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NudgeOptionsFlow()

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        if not _phones(self.hass):
            return self.async_abort(reason="no_phone")
        if user_input is not None:
            await self.async_set_unique_id(f"{user_input[CONF_TODO]}|{user_input[CONF_PERSON]}")
            self._abort_if_unique_id_configured()
            self._data = dict(user_input)
            return await self.async_step_phone()

        schema = vol.Schema(
            {
                vol.Required(CONF_TODO): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
                vol.Required(CONF_PERSON): selector.EntitySelector(selector.EntitySelectorConfig(domain="person")),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_phone(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            person = self.hass.states.get(self._data[CONF_PERSON])
            title = f"Nudge ({person.name})" if person else "Nudge"
            return self.async_create_entry(title=title, data=self._data)

        phones = _phones(self.hass)
        default = guess_phone(self.hass, self._data[CONF_PERSON], phones)
        phone = selector.SelectSelector(
            selector.SelectSelectorConfig(options=phones, mode=selector.SelectSelectorMode.DROPDOWN)
        )
        return self.async_show_form(
            step_id="phone", data_schema=vol.Schema({vol.Required(CONF_NOTIFY, default=default): phone})
        )


def _number(minimum: int, maximum: int, unit: str, step: int = 1) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX, unit_of_measurement=unit
        )
    )


class NudgeOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            data = {k: (int(v) if isinstance(v, float) else v) for k, v in user_input.items()}
            return self.async_create_entry(data=data)

        main = self.config_entry.data[CONF_TODO]
        current = {**OPTION_DEFAULTS, **self.config_entry.options}
        if current[CONF_EXTRA_LISTS] is None:  # not chosen yet: the lists named after a zone, as Nudge reads them now
            engine = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
            current[CONF_EXTRA_LISTS] = [e for e in engine.lists if e != main] if engine else []
        already_there = selector.SelectSelectorConfig(
            options=[ALREADY_THERE_NEXT, ALREADY_THERE_NOW],
            translation_key=CONF_ALREADY_THERE,
            mode=selector.SelectSelectorMode.LIST,
        )
        other_lists = selector.EntitySelectorConfig(domain="todo", multiple=True, exclude_entities=[main])
        fields = {
            **{conf_repeat(p): _number(0, 1440, "min") for p in REPEATING},
            CONF_SNOOZE: _number(0, 240, "min"),
            CONF_QUIET_START: selector.TimeSelector(),
            CONF_QUIET_END: selector.TimeSelector(),
            CONF_QUIET_URGENT: selector.BooleanSelector(),
            CONF_ALREADY_THERE: selector.SelectSelector(already_there),
            CONF_REFRESH_SECONDS: _number(MIN_REFRESH_SECONDS, 1800, "s", step=30),
            CONF_EXTRA_LISTS: selector.EntitySelector(other_lists),
            CONF_AUTO_ZONES: selector.BooleanSelector(),
            CONF_ZONE_SEARCH_KM: _number(1, 200, "km"),
            CONF_ZONE_RADIUS: _number(30, 2000, "m", step=10),
            CONF_CLAUDE_KEY: selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            CONF_CLAUDE_CAP: _number(0, 1000, "calls"),
        }

        def marker(key: str) -> vol.Marker:
            if key == CONF_CLAUDE_KEY:  # suggested, not a default: it can be cleared
                return vol.Optional(key, description={"suggested_value": current[key]})
            return (vol.Optional if key == CONF_EXTRA_LISTS else vol.Required)(key, default=current[key])

        return self.async_show_form(
            step_id="init", data_schema=vol.Schema({marker(key): field for key, field in fields.items()})
        )
