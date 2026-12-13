"""Every error or warning is logged (HA log, Nudge log) and, when it matters, told to the phone."""

from __future__ import annotations

import logging
from datetime import timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.setup import async_setup_component

from custom_components.nudge import places
from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}
COSTCO = places.Found("Costco", "Costco, 1 Main", 41.95, -87.71, 3400.0)


async def setup(hass, world, items):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


def warnings(caplog, text):
    return [r for r in caplog.records if r.levelno == logging.WARNING and text in r.getMessage()]


async def test_zone_failure_logged_once_and_told_once(hass, world, fake_openstreetmap, caplog):
    fake_openstreetmap.found = COSTCO
    hass.data.pop("zone", None)  # as on HA 2026.12 before the fix: no zone list where Nudge looked
    eng = await setup(hass, world, [{"uid": "c", "summary": "Buy batteries when I get to Costco"}])
    for _ in range(16):  # one tap, delivered many times
        hass.bus.async_fire("mobile_app_notification_action", {"action": "NUDGE_ZONE_USE::c"})
    await hass.async_block_till_done()
    assert len(warnings(caplog, "Couldn't create the “Costco” zone")) == 1  # not 16
    told = [n for n in world.shown if n["title"] == "⚠️ Nudge"]
    assert len(told) == 1 and "Costco" in told[0]["message"]
    problems = hass.states.get("sensor.nudge_reminders").attributes["problems"]
    assert problems[-1]["kind"] == "zone_create"


async def test_tasks_unreadable_tells_phone_after_10_minutes_then_resolves(hass, world, freezer, caplog):
    eng = await setup(hass, world, [])

    async def broken(call: ServiceCall):
        raise RuntimeError("Google is down")

    hass.services.async_register("todo", "get_items", broken, supports_response=SupportsResponse.ONLY)
    await eng.async_sync()
    assert len(warnings(caplog, "Can't read the task list todo.my_tasks: Google is down")) == 1
    assert not [n for n in world.shown if n["title"] == "⚠️ Nudge"]  # a blip: no phone yet
    freezer.tick(timedelta(minutes=11))
    await eng.async_sync()
    await hass.async_block_till_done()
    told = [n for n in world.shown if n["title"] == "⚠️ Nudge"]
    assert len(told) == 1 and "Google is down" in told[0]["message"]
    # Back: logged as resolved and the phone warning is cleared.
    async def ok(call: ServiceCall):
        return {"todo.my_tasks": {"items": []}}

    hass.services.async_register("todo", "get_items", ok, supports_response=SupportsResponse.ONLY)
    await eng.async_sync()
    await hass.async_block_till_done()
    assert "nudge-problem-tasks_unreadable" in world.cleared
    assert eng.claude.log[-1]["event"] == "problem_resolved"


async def test_repeats_counted_in_next_hourly_warning(hass, world, freezer, caplog):
    eng = await setup(hass, world, [])
    for _ in range(5):
        eng.problems.report("x", "Something broke")
    assert len(warnings(caplog, "Something broke")) == 1
    freezer.tick(timedelta(minutes=61))
    eng.problems.report("x", "Something broke")
    assert "happened 4 more times in the last hour" in warnings(caplog, "Something broke")[-1].getMessage()
