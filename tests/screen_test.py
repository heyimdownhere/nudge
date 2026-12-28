"""The Nudge screen's services: done, snooze and set_place (pick on map), and what the sensor gives it."""

from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component

from nudge_common import call, move, sensor, start


@pytest.fixture
async def zones(hass: HomeAssistant):
    hass.config.latitude, hass.config.longitude = 41.9, -87.7
    assert await async_setup_component(hass, "zone", {})
    await hass.async_block_till_done()


async def test_done_from_screen(hass, world, zones):
    eng = await start(hass, world, [{"uid": "m", "summary": "Buy milk when I get home"}])
    await move(hass, "not_home")
    await move(hass, "home")
    rems = sensor(hass)["reminders"]
    assert rems[0]["uid"] == "m" and rems[0]["status"] == "reminding"
    assert sensor(hass)["todo_entity"] == "todo.my_tasks"
    await call(hass, "done", uid="m")
    assert "m" not in eng.reminders
    assert {"item": "m", "status": "completed"}.items() <= world.updated[-1].items()
    assert "nudge-m" in world.cleared  # gone from the phone too
    assert sensor(hass)["reminders"] == []


async def test_snooze_from_screen(hass, world, zones):
    eng = await start(hass, world, [{"uid": "m", "summary": "Buy milk when I get home"}])
    await move(hass, "not_home")
    await move(hass, "home")
    world.sent.clear()
    await call(hass, "snooze", uid="m")
    assert eng.reminders["m"]["state"] == "firing" and eng.reminders["m"]["next_at"]
    assert world.cleared == ["nudge-m"]


async def test_unknown_uid_is_a_clear_error(hass, world, zones):
    await start(hass, world, [])
    with pytest.raises(ServiceValidationError, match="already done"):
        await call(hass, "done", uid="nope")


async def test_pick_on_map_makes_the_zone(hass, world, zones):
    eng = await start(hass, world, [{"uid": "d", "summary": "Return the drill when I get to Menards"}])
    assert sensor(hass)["reminders"][0]["status"] == "no zone"
    await call(hass, "set_place", uid="d", latitude=41.88, longitude=-87.63)
    zone = next(s for s in hass.states.async_all("zone") if s.name == "Menards")
    assert (zone.attributes["latitude"], zone.attributes["longitude"]) == (41.88, -87.63)
    assert eng.reminders["d"]["zones"] == [zone.entity_id]
    assert sensor(hass)["reminders"][0]["status"] == "waiting"
    assert "map" in eng.claude.log[-1]["how"]
    await move(hass, "Menards")
    assert world.shown[-1]["message"] == "Return the drill"


async def test_set_place_rejects_bad_coordinates(hass, world, zones):
    await start(hass, world, [{"uid": "d", "summary": "Return the drill when I get to Menards"}])
    with pytest.raises(Exception):
        await call(hass, "set_place", uid="d", latitude=123, longitude=0)


async def test_answered_question_cleared_again_on_next_sync(hass, world, zones):
    """The phone missed the clear once (2026-12-12): the sync after the zone is made sends it
    again (and a restart would too, for a question still marked as asked), then never again."""
    eng = await start(hass, world, [{"uid": "j", "summary": "Tell Jean sinks when I get to Jean's house"}])
    assert "suggestion" in eng.reminders["j"]  # asked "Where is Jean's House?"
    await call(hass, "set_place", uid="j", latitude=42.5, longitude=-88.0)
    assert world.cleared.count("nudge-zone-j") == 2 and "suggestion" not in eng.reminders["j"]
    world.sent.clear()
    await eng.async_sync()
    assert world.cleared == []  # only once
