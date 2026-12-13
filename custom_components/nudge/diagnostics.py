"""Settings → Devices & services → Nudge → ⋮ → Download diagnostics: setup, options and reminder state."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_CLAUDE_KEY, DOMAIN


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    engine = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    person = hass.states.get(entry.data.get("person", ""))
    return {
        "data": dict(entry.data),
        "options": async_redact_data(dict(entry.options), {CONF_CLAUDE_KEY}),
        "person_state": person.state if person else None,
        "zones": {s.entity_id: s.name for s in hass.states.async_all("zone")},
        "reminders": engine.reminders if engine else None,
        "claude": {"today": engine.claude.today, "log": engine.claude.log} if engine else None,
    }
