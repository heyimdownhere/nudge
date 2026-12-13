"""Nudge: location reminders that nag until done."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .engine import NudgeEngine


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine = NudgeEngine(hass, entry)
    await engine.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = engine
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine: NudgeEngine = hass.data[DOMAIN].pop(entry.entry_id)
    await engine.async_stop()
    return True
