"""Nudge: location reminders that nag until done."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from . import assist
from .const import DOMAIN
from .engine import NudgeEngine

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine = NudgeEngine(hass, entry)
    await engine.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Voice sentences for Assist: registered by the first Nudge setup only, so two
    # setups don't both answer "add X to my Costco list".
    voice = hass.data[DOMAIN].setdefault("_voice_owner", entry.entry_id)
    if voice == entry.entry_id and (undo := assist.async_register(hass, engine)):
        entry.async_on_unload(undo)

        def release_voice() -> None:  # must return None: HA runs whatever is returned
            hass.data[DOMAIN].pop("_voice_owner", None)

        entry.async_on_unload(release_voice)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    engine: NudgeEngine | None = hass.data[DOMAIN].pop(entry.entry_id, None)
    if engine is not None:
        await engine.async_stop()
    return True
