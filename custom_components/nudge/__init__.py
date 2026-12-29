"""Nudge: location reminders that nag until done."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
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
VOICE = f"{DOMAIN}_voice"  # hass.data key: (entry id, undo) of the setup that answers Assist

UID = {vol.Required("uid"): cv.string}
NAME_OR_NONE = vol.Any(None, cv.string)
LABEL = {vol.Required("kind"): vol.In([PROJECT, CATEGORY]), vol.Required("name"): cv.string}


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Services used by the Nudge screen (and by anyone's own automations)."""

    def engines() -> list[NudgeEngine]:
        if not (found := list(hass.data.get(DOMAIN, {}).values())):
            raise ServiceValidationError("Nudge isn't set up")
        return found

    def engine_with(uid: str) -> NudgeEngine:
        """The setup with this open reminder."""
        for engine in hass.data.get(DOMAIN, {}).values():
            if uid in engine.reminders:
                return engine
        raise ServiceValidationError(f"No open Nudge reminder with id {uid} (already done?)")

    async def engine_with_task(uid: str) -> NudgeEngine:
        """The setup with this open task: a reminder or a plain to-do."""
        for engine in engines():
            if uid in engine.reminders or await engine.async_find_task(uid) is not None:
                return engine
        raise ServiceValidationError(f"No open task with id {uid} (already done?)")

    async def add(call: ServiceCall) -> ServiceResponse:
        """A task typed the way you'd say it. Answers how it was read."""
        found = engines()
        if (lst := call.data.get("list")) and not (found := [e for e in found if e.todo == lst]):
            raise ServiceValidationError(f"{lst} isn't the main task list of a Nudge setup")
        return await assist.NudgeAssist(found[0]).async_add_typed(call.data["text"], call.context)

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

    async def move_to_place(call: ServiceCall) -> None:
        uid = call.data["uid"]
        engine = await engine_with_task(uid)
        try:
            await engine.async_move_to_place(uid, call.data.get("zone"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err

    async def set_category(call: ServiceCall) -> None:
        uid = call.data["uid"]
        (await engine_with_task(uid)).pick_label(CATEGORY, uid, call.data.get(CATEGORY))

    async def set_project(call: ServiceCall) -> None:
        uid = call.data["uid"]
        (await engine_with_task(uid)).pick_label(PROJECT, uid, call.data.get(PROJECT))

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
        times = call.data.get("times")
        for engine in engines():
            engine.set_place_options(
                call.data["zone"],
                call.data.get("delay_minutes"),
                call.data.get("once_a_day"),
                None if times is None else [t.strftime("%H:%M") for t in times],
            )

    services = {
        "done": (done, UID),
        "snooze": (snooze, UID),
        "set_place": (set_place, {**UID, vol.Required("latitude"): cv.latitude, vol.Required("longitude"): cv.longitude}),
        # zone = the zone's name ("Costco", "home"); empty = no place (a plain task again)
        "move_to_place": (move_to_place, {**UID, vol.Optional("zone"): NAME_OR_NONE}),
        "set_place_options": (
            set_place_options,
            {
                vol.Required("zone"): cv.string,
                vol.Optional("delay_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_DELAY)),
                vol.Optional("once_a_day"): cv.boolean,
                # set times of day ("10:00") when the list shows again while there; [] clears them
                vol.Optional("times"): vol.All(cv.ensure_list, [cv.time], vol.Length(max=MAX_TIMES)),
            },
        ),
        # a name ("Errands"; a new one is added to the choices); empty = none
        "set_category": (set_category, {**UID, vol.Optional(CATEGORY): NAME_OR_NONE}),
        "set_project": (set_project, {**UID, vol.Optional(PROJECT): NAME_OR_NONE}),
        # aliases = what else it's called when spoken; left out: unchanged, []: nothing else
        "save_label": (save_label, {**LABEL, vol.Optional("aliases"): vol.All(cv.ensure_list, [cv.string])}),
        "delete_label": (delete_label, LABEL),
    }
    # list = the main list of the setup it's for; left out: the first setup's
    add_fields = vol.Schema({vol.Required("text"): cv.string, vol.Optional("list"): cv.entity_id})
    hass.services.async_register(DOMAIN, "add", add, add_fields, supports_response=SupportsResponse.OPTIONAL)
    for name, (handler, fields) in services.items():
        hass.services.async_register(DOMAIN, name, handler, vol.Schema(fields))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    engine = NudgeEngine(hass, entry)
    await engine.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = engine
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    try:  # the screen is a nice-to-have: reminders must work even if it can't load
        await panel.async_register(hass, (await async_get_integration(hass, DOMAIN)).version or "0")
    except Exception as err:
        _LOGGER.warning("Couldn't add the Nudge screen or the quick-add card: %s", err, exc_info=True)
    _give_voice(hass)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _give_voice(hass: HomeAssistant) -> None:
    """Have the first loaded setup, and only that one, answer Nudge's Assist sentences.

    Two would both add "X to my Costco list". Called whenever a setup loads or unloads: another
    one takes over from the first, and gives the sentences back when it returns.
    """
    loaded = hass.data.get(DOMAIN, {})
    first = next((e.entry_id for e in hass.config_entries.async_entries(DOMAIN) if e.entry_id in loaded), None)
    owner, undo = hass.data.get(VOICE, (None, None))
    if owner == first:
        return
    if undo:
        undo()
    hass.data[VOICE] = (first, assist.async_register(hass, loaded[first]) if first else None)


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    engine: NudgeEngine | None = hass.data[DOMAIN].pop(entry.entry_id, None)
    if engine is not None:
        await engine.async_stop()
    _give_voice(hass)
    if not hass.data[DOMAIN]:
        panel.async_unregister(hass)  # last setup gone: take the screen out of the sidebar
    return True
