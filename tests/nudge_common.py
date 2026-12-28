"""Shared by the *_test.py files: set Nudge up against the fake world (conftest.py) and move things."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.nudge.const import DOMAIN
from custom_components.nudge.engine import NudgeEngine

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def setup(hass: HomeAssistant, world, items=(), options=None, lists=None) -> MockConfigEntry:
    """lists: more to-do lists, entity id -> (name, items)."""
    world.items = [dict(i) for i in items]
    for entity_id, (name, its) in (lists or {}).items():
        hass.states.async_set(entity_id, str(len(its)), {"friendly_name": name})
        world.lists[entity_id] = [dict(i) for i in its]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def engine(hass: HomeAssistant, entry: MockConfigEntry) -> NudgeEngine:
    return hass.data[DOMAIN][entry.entry_id]


async def start(hass: HomeAssistant, world, items=(), **kwargs) -> NudgeEngine:
    return engine(hass, await setup(hass, world, items, **kwargs))


async def reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def resync(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await engine(hass, entry).async_sync()
    await hass.async_block_till_done()


async def move(hass: HomeAssistant, state: str, **attrs) -> None:
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, {**old.attributes, **attrs})
    await hass.async_block_till_done()


async def tap(hass: HomeAssistant, action: str) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()


async def call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(DOMAIN, service, data, blocking=True)
    await hass.async_block_till_done()


def sensor(hass: HomeAssistant) -> dict:
    return hass.states.get("sensor.nudge_reminders").attributes


def lists(world) -> list[dict]:
    """The place-list notifications shown so far."""
    return [n for n in world.shown if n["title"].startswith("📋")]


async def later(hass: HomeAssistant, freezer, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def at_local(freezer, hour: int, minute: int = 0) -> None:
    """Pin the clock to today at hour:minute in Home Assistant's time zone."""
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=hour, minute=minute, second=0, microsecond=0)))


def on_day(freezer, weekday: int, hour: int = 12) -> None:
    """Pin the clock to the next given weekday (0 = Monday) at hour, local."""
    freezer.tick(timedelta(days=(weekday - dt_util.now().weekday()) % 7))
    at_local(freezer, hour)
