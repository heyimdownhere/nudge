"""Zone to-do lists: when they show (after N minutes there, once a day, Later), and
giving a task a zone from the Nudge screen."""

from __future__ import annotations

from datetime import timedelta

import pytest

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from nudge_common import call, engine, lists, move, reload, sensor, setup, start, tap


async def tick(hass, eng, minutes):
    eng._on_tick(dt_util.utcnow() + timedelta(minutes=minutes))
    await hass.async_block_till_done()


HOME_TODO = [{"uid": "d", "summary": "Fix the squeaky door at home"}]


@pytest.fixture
def daytime(freezer):
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=12, minute=0)))
    return freezer


async def test_home_list_waits_20_minutes_then_once_a_day(hass, world, daytime):
    eng = await start(hass, world, HOME_TODO)
    await move(hass, "home")
    assert not lists(world)  # not the moment you walk in
    await tick(hass, eng, 19)
    assert not lists(world)
    await tick(hass, eng, 21)
    assert lists(world)[-1]["title"] == "📋 At Home: 1 to-do" and lists(world)[-1]["message"] == "• Fix the squeaky door"
    await tick(hass, eng, 40)
    assert len(lists(world)) == 1  # once per visit
    # Out and back the same day: home's list doesn't show again.
    await move(hass, "not_home")
    await move(hass, "home")
    await tick(hass, eng, 30)
    assert len(lists(world)) == 1


async def test_leaving_before_the_delay_sends_nothing(hass, world, daytime):
    eng = await start(hass, world, HOME_TODO)
    await move(hass, "home")
    await move(hass, "not_home")
    await tick(hass, eng, 30)
    assert not lists(world)


async def test_shops_show_on_arrival(hass, world, daytime):
    await setup(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    await move(hass, "Gym")
    assert lists(world)[-1]["title"] == "📋 At Gym: 1 to-do"


async def test_later_shows_it_again_in_an_hour_if_still_there(hass, world, daytime):
    eng = await start(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick(hass, eng, 21)
    await tap(hass, "NUDGE_LIST_LATER::home")
    assert "nudge-list-home" in world.cleared
    await tick(hass, eng, 50)
    assert len(lists(world)) == 1
    await tick(hass, eng, 61)
    assert len(lists(world)) == 2  # Later beats "once a day"


async def test_delayed_list_waits_out_quiet_hours(hass, world, freezer):
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=21, minute=50)))
    eng = await start(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick(hass, eng, 30)  # 22:20: quiet
    assert not lists(world)
    due = dt_util.as_local(dt_util.parse_datetime(eng.place_opts.visits["home"]["due"]))
    assert (due.hour, due.minute) == (7, 0)


async def test_place_options_service_and_sensor(hass, world, daytime):
    eng = await start(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    opts = sensor(hass)["place_options"]
    assert opts["home"] == {"delay": 20, "daily": True, "times": []} and opts["Gym"] == {"delay": 0, "daily": False, "times": []}
    await call(hass, "set_place_options", zone="Gym", delay_minutes=5, once_a_day=True)
    assert sensor(hass)["place_options"]["Gym"] == {"delay": 5, "daily": True, "times": []}
    assert sensor(hass)["reminders"][0]["zone"] == "Gym"
    await move(hass, "Gym")
    assert not lists(world)
    await tick(hass, eng, 6)
    assert len(lists(world)) == 1


async def test_waiting_list_survives_a_restart(hass, world, daytime):
    entry = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await reload(hass, entry)
    eng = engine(hass, entry)
    await tick(hass, eng, 21)
    assert len(lists(world)) == 1


# -- giving a task a zone -------------------------------------------------------


async def move_to(hass, uid, zone):
    await call(hass, "move_to_place", uid=uid, zone=zone)


async def test_plain_task_moves_to_a_zone_and_back(hass, world):
    eng = await start(hass, world, [{"uid": "p", "summary": "Fix the squeaky door."}])
    assert "p" not in eng.reminders
    await move_to(hass, "p", "home")
    assert world.items[0]["summary"] == "Fix the squeaky door at home"
    assert eng.reminders["p"]["kind"] == "list" and eng.reminders["p"]["zones"] == ["zone.home"]
    await move_to(hass, "p", "Gym")
    assert world.items[0]["summary"] == "Fix the squeaky door at Gym" and eng.reminders["p"]["zones"] == ["zone.gym"]
    await move_to(hass, "p", "")
    assert world.items[0]["summary"] == "Fix the squeaky door" and "p" not in eng.reminders


async def test_move_to_place_refuses_what_it_cant_do(hass, world):
    await setup(hass, world, [{"uid": "r", "summary": "Stretch when I get to the gym"}, {"uid": "p", "summary": "Call mom"}])
    with pytest.raises(ServiceValidationError, match="is a reminder"):
        await move_to(hass, "r", "home")
    with pytest.raises(ServiceValidationError, match="no zone called"):
        await move_to(hass, "p", "Narnia")
    with pytest.raises(ServiceValidationError, match="No open task"):
        await move_to(hass, "gone", "home")
    assert [i["summary"] for i in world.items] == ["Stretch when I get to the gym", "Call mom"]
