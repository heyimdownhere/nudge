"""Nudge: location reminders that nag until done."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.loader import async_get_integration

from . import assist, panel
from .const import DOMAIN
from .engine import NudgeEngine
from .labels import CATEGORY, PROJECT
from .place_options import MAX_DELAY, MAX_TIMES

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SERVICE_SCHEMA = vol.Schema({vol.Required("uid"): cv.string})
PLACE_SCHEMA = SERVICE_SCHEMA.extend({vol.Required("latitude"): cv.latitude, vol.Required("longitude"): cv.longitude})
# zone = the zone's name ("Costco", "home"); empty = no place (a plain task again)
MOVE_SCHEMA = SERVICE_SCHEMA.extend({vol.Optional("zone"): vol.Any(None, cv.string)})
# category / project = a name ("Errands"; a new one is added to the choices); empty = none
CATEGORY_SCHEMA = SERVICE_SCHEMA.extend({vol.Optional(CATEGORY): vol.Any(None, cv.string)})
PROJECT_SCHEMA = SERVICE_SCHEMA.extend({vol.Optional(PROJECT): vol.Any(None, cv.string)})
LABEL_SCHEMA = vol.Schema({vol.Required("kind"): vol.In([PROJECT, CATEGORY]), vol.Required("name"): cv.string})
# aliases = what else it's called when spoken; left out: unchanged, []: nothing else
SAVE_LABEL_SCHEMA = LABEL_SCHEMA.extend({vol.Optional("aliases"): vol.All(cv.ensure_list, [cv.string])})
PLACE_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required("zone"): cv.string,
        vol.Optional("delay_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_DELAY)),
        vol.Optional("once_a_day"): cv.boolean,
        # set times of day ("10:00") when the list shows again while there; [] clears them
        vol.Optional("times"): vol.All(cv.ensure_list, [cv.time], vol.Length(max=MAX_TIMES)),
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Services used by the Nudge screen (and by anyone's own automations)."""

    def engine_with(uid: str) -> NudgeEngine:
        for key, engine in hass.data.get(DOMAIN, {}).items():
            if not key.startswith("_") and uid in engine.reminders:
                return engine
        raise ServiceValidationError(f"No open Nudge reminder with id {uid} (already done?)")

    async def done(call: ServiceCall) -> None:
        uid = call.data["uid"]
        await engine_with(uid).async_done(uid)
        _LOGGER.info("Reminder %s marked done from Home Assistant", uid)

    async def snooze(call: ServiceCall) -> None:
        uid = call.data["uid"]
        await engine_with(uid).async_snooze(uid)
        _LOGGER.info("Reminder %s snoozed from Home Assistant", uid)

    async def set_place(call: ServiceCall) -> None:
        uid = call.data["uid"]
        await engine_with(uid).async_set_place(uid, call.data["latitude"], call.data["longitude"])
        _LOGGER.info("Place for reminder %s picked on the map", uid)

    def engines() -> list[NudgeEngine]:
        found = [e for k, e in hass.data.get(DOMAIN, {}).items() if not k.startswith("_")]
        if not found:
            raise ServiceValidationError("Nudge isn't set up")
        return found

    async def move_to_place(call: ServiceCall) -> None:
        uid, zone = call.data["uid"], call.data.get("zone") or None
        for engine in engines():
            if uid in engine.reminders or await engine.async_find_task(uid) is not None:
                try:
                    await engine.async_move_to_place(uid, zone)
                except ValueError as err:
                    raise ServiceValidationError(str(err)) from err
                return
        raise ServiceValidationError(f"No open task with id {uid} (already done?)")

    async def pick_label(kind: str, call: ServiceCall) -> None:
        uid = call.data["uid"]
        for engine in engines():
            if uid in engine.reminders or await engine.async_find_task(uid) is not None:
                await engine.async_pick_label(kind, uid, call.data.get(kind))
                return
        raise ServiceValidationError(f"No open task with id {uid} (already done?)")

    async def set_category(call: ServiceCall) -> None:
        await pick_label(CATEGORY, call)

    async def set_project(call: ServiceCall) -> None:
        await pick_label(PROJECT, call)

    async def save_label(call: ServiceCall) -> None:
        for engine in engines():
            try:
                await engine.async_save_label(call.data["kind"], call.data["name"], call.data.get("aliases"))
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err

    async def delete_label(call: ServiceCall) -> None:
        for engine in engines():
            try:
                await engine.async_delete_label(call.data["kind"], call.data["name"])
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err

    async def set_place_options(call: ServiceCall) -> None:
        for engine in engines():
            times = call.data.get("times")
            await engine.async_set_place_options(
                call.data["zone"],
                call.data.get("delay_minutes"),
                call.data.get("once_a_day"),
                None if times is None else [t.strftime("%H:%M") for t in times],
            )

    hass.services.async_register(DOMAIN, "done", done, SERVICE_SCHEMA)
    hass.services.async_register(DOMAIN, "snooze", snooze, SERVICE_SCHEMA)
    hass.services.async_register(DOMAIN, "set_place", set_place, PLACE_SCHEMA)
    hass.services.async_register(DOMAIN, "move_to_place", move_to_place, MOVE_SCHEMA)
    hass.services.async_register(DOMAIN, "set_place_options", set_place_options, PLACE_OPTIONS_SCHEMA)
    hass.services.async_register(DOMAIN, "set_category", set_category, CATEGORY_SCHEMA)
    hass.services.async_register(DOMAIN, "set_project", set_project, PROJECT_SCHEMA)
    hass.services.async_register(DOMAIN, "save_label", save_label, SAVE_LABEL_SCHEMA)
    hass.services.async_register(DOMAIN, "delete_label", delete_label, LABEL_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine = NudgeEngine(hass, entry)
    await engine.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    try:  # the screen is a nice-to-have: reminders must work even if it can't load
        await panel.async_register(hass, (await async_get_integration(hass, DOMAIN)).version or "0")
    except Exception as err:
        _LOGGER.warning("Couldn't add the Nudge screen to the sidebar: %s", err, exc_info=True)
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
    if not any(not key.startswith("_") for key in hass.data[DOMAIN]):
        panel.async_unregister(hass)  # last setup gone: take the screen out of the sidebar
    return True
