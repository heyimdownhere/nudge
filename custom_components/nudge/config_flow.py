"""Setup in the UI: pick the task list and the person, then their phone. Options: repeat times."""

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
    CONF_REFRESH_SECONDS,
    CONF_QUIET_END,
    CONF_QUIET_URGENT,
    CONF_QUIET_START,
    CONF_SNOOZE,
    CONF_ZONE_RADIUS,
    CONF_ZONE_SEARCH_KM,
    CONF_TODO,
    DEFAULT_CLAUDE_CAP,
    DEFAULT_QUIET_END,
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_QUIET_START,
    DEFAULT_SNOOZE,
    DEFAULT_ZONE_RADIUS,
    DEFAULT_ZONE_SEARCH_KM,
    DOMAIN,
    MIN_REFRESH_SECONDS,
    PRIORITY,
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
    matches = [f"mobile_app_{t.split('.', 1)[1]}" for t in trackers]
    matches = [m for m in matches if m in phones]
    if not matches:
        return phones[0]
    for m in matches:
        if not any(w in m for w in ("watch", "tablet", "tab_", "ipad")):
            return m
    return matches[0]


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
        schema = vol.Schema(
            {
                vol.Required(CONF_NOTIFY, default=default): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=phones, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
            }
        )
        return self.async_show_form(step_id="phone", data_schema=schema)


def _minutes(maximum: int) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=maximum, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="min"
        )
    )


class NudgeOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            data = {k: (int(v) if isinstance(v, float) else v) for k, v in user_input.items()}
            return self.async_create_entry(data=data)

        opts = self.config_entry.options
        fields: dict[Any, Any] = {}
        for prio in ("normal", "high", "urgent"):
            key = conf_repeat(prio)
            fields[vol.Required(key, default=opts.get(key, PRIORITY[prio]["repeat"]))] = _minutes(1440)
        fields[vol.Required(CONF_SNOOZE, default=opts.get(CONF_SNOOZE, DEFAULT_SNOOZE))] = _minutes(240)
        fields[vol.Required(CONF_QUIET_START, default=opts.get(CONF_QUIET_START, DEFAULT_QUIET_START))] = (
            selector.TimeSelector()
        )
        fields[vol.Required(CONF_QUIET_END, default=opts.get(CONF_QUIET_END, DEFAULT_QUIET_END))] = selector.TimeSelector()
        fields[vol.Required(CONF_QUIET_URGENT, default=opts.get(CONF_QUIET_URGENT, False))] = selector.BooleanSelector()
        fields[vol.Required(CONF_ALREADY_THERE, default=opts.get(CONF_ALREADY_THERE, ALREADY_THERE_NEXT))] = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[ALREADY_THERE_NEXT, ALREADY_THERE_NOW],
                    translation_key=CONF_ALREADY_THERE,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        )
        fields[vol.Required(CONF_REFRESH_SECONDS, default=opts.get(CONF_REFRESH_SECONDS, DEFAULT_REFRESH_SECONDS))] = (
            selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_REFRESH_SECONDS, max=1800, step=30, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="s"
                )
            )
        )
        main = self.config_entry.data[CONF_TODO]
        extra = opts.get(CONF_EXTRA_LISTS)
        if extra is None:  # not chosen yet: the lists named after a zone, as Nudge reads them now
            engine = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
            extra = [e for e in engine.lists if e != main] if engine else []
        fields[vol.Optional(CONF_EXTRA_LISTS, default=extra)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="todo", multiple=True, exclude_entities=[main])
        )
        fields[vol.Required(CONF_AUTO_ZONES, default=opts.get(CONF_AUTO_ZONES, True))] = selector.BooleanSelector()
        fields[vol.Required(CONF_ZONE_SEARCH_KM, default=opts.get(CONF_ZONE_SEARCH_KM, DEFAULT_ZONE_SEARCH_KM))] = (
            selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=200, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="km")
            )
        )
        fields[vol.Required(CONF_ZONE_RADIUS, default=opts.get(CONF_ZONE_RADIUS, DEFAULT_ZONE_RADIUS))] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=30, max=2000, step=10, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="m")
        )
        fields[vol.Optional(CONF_CLAUDE_KEY, description={"suggested_value": opts.get(CONF_CLAUDE_KEY, "")})] = (
            selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        )
        fields[vol.Required(CONF_CLAUDE_CAP, default=opts.get(CONF_CLAUDE_CAP, DEFAULT_CLAUDE_CAP))] = selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=1000, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="calls")
        )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
