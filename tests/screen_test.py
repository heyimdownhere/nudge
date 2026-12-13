"""The Nudge screen's services: done, snooze and set_place (pick on map), and what the sensor gives it."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component

from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


@pytest.fixture
async def zones(hass: HomeAssistant):
    hass.config.latitude, hass.config.longitude = 41.9, -87.7
    assert await async_setup_component(hass, "zone", {})
    await hass.async_block_till_done()


async def setup(hass, world, items):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def move(hass, state):
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, old.attributes)
    await hass.async_block_till_done()


async def call(hass, service, **data):
    await hass.services.async_call(DOMAIN, service, data, blocking=True)
    await hass.async_block_till_done()


def sensor(hass):
    return next(s for s in hass.states.async_all("sensor") if "reminders" in s.attributes)


async def test_done_from_screen(hass, world, zones):
    eng = await setup(hass, world, [{"uid": "m", "summary": "Buy milk when I get home"}])
    await move(hass, "not_home")
    await move(hass, "home")
    rems = sensor(hass).attributes["reminders"]
    assert rems[0]["uid"] == "m" and rems[0]["status"] == "reminding"
    assert sensor(hass).attributes["todo_entity"] == "todo.my_tasks"
    await call(hass, "done", uid="m")
    assert "m" not in eng.reminders
    assert {"item": "m", "status": "completed"}.items() <= world.updated[-1].items()
    assert "nudge-m" in world.cleared  # gone from the phone too
    assert sensor(hass).attributes["reminders"] == []


async def test_snooze_from_screen(hass, world, zones):
    eng = await setup(hass, world, [{"uid": "m", "summary": "Buy milk when I get home"}])
    await move(hass, "not_home")
    await move(hass, "home")
    world.sent.clear()
    await call(hass, "snooze", uid="m")
    assert eng.reminders["m"]["state"] == "firing" and eng.reminders["m"]["next_at"]
    assert world.cleared == ["nudge-m"]


async def test_unknown_uid_is_a_clear_error(hass, world, zones):
    await setup(hass, world, [])
    with pytest.raises(ServiceValidationError, match="already done"):
        await call(hass, "done", uid="nope")


async def test_pick_on_map_makes_the_zone(hass, world, zones):
    eng = await setup(hass, world, [{"uid": "d", "summary": "Return the drill when I get to Menards"}])
    assert sensor(hass).attributes["reminders"][0]["status"] == "no zone"
    await call(hass, "set_place", uid="d", latitude=41.88, longitude=-87.63)
    zone = next(s for s in hass.states.async_all("zone") if s.name == "Menards")
    assert (zone.attributes["latitude"], zone.attributes["longitude"]) == (41.88, -87.63)
    assert eng.reminders["d"]["zones"] == [zone.entity_id]
    assert sensor(hass).attributes["reminders"][0]["status"] == "waiting"
    assert "map" in eng.claude.log[-1]["how"]
    await move(hass, "Menards")
    assert world.shown[-1]["message"] == "Return the drill"


async def test_set_place_rejects_bad_coordinates(hass, world, zones):
    await setup(hass, world, [{"uid": "d", "summary": "Return the drill when I get to Menards"}])
    with pytest.raises(Exception):
        await call(hass, "set_place", uid="d", latitude=123, longitude=0)


async def test_answered_question_cleared_again_on_next_sync(hass, world, zones):
    """The phone missed the clear once (2026-12-12): the sync after the zone is made sends it
    again (and a restart would too, for a question still marked as asked), then never again."""
    eng = await setup(hass, world, [{"uid": "j", "summary": "Tell Jean sinks when I get to Jean's house"}])
    assert "suggestion" in eng.reminders["j"]  # asked "Where is Jean's House?"
    await call(hass, "set_place", uid="j", latitude=42.5, longitude=-88.0)
    assert world.cleared.count("nudge-zone-j") == 2 and "suggestion" not in eng.reminders["j"]
    world.sent.clear()
    await eng.async_sync()
    assert world.cleared == []  # only once
