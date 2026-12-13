"""Set times: a zone's list shows again at chosen times of day (e.g. 10:00 and 14:00)
while the person is there, so to-dos come up without arriving anew."""

from __future__ import annotations

from datetime import timedelta

import pytest
import voluptuous as vol

from homeassistant.util import dt as dt_util

from custom_components.nudge.const import DOMAIN

from place_todos_test import HOME_TODO, lists, move, setup


def at(hour, minute=0):
    """A tick time today, local."""
    return dt_util.as_utc(dt_util.now().replace(hour=hour, minute=minute, second=0, microsecond=0))


async def tick_at(hass, eng, hour, minute=0):
    eng._on_tick(at(hour, minute))
    await hass.async_block_till_done()


async def set_times(hass, zone, times):
    await hass.services.async_call(DOMAIN, "set_place_options", {"zone": zone, "times": times}, blocking=True)
    await hass.async_block_till_done()


@pytest.fixture
def morning(freezer):
    freezer.move_to(at(8, 0))
    return freezer


async def test_list_shows_again_at_each_set_time(hass, world, morning):
    _, eng = await setup(hass, world, HOME_TODO)
    await set_times(hass, "home", ["14:00", "10:00"])
    assert eng.place_opts.get("home")["times"] == ["10:00", "14:00"]  # sorted
    await move(hass, "home")
    await tick_at(hass, eng, 8, 25)  # the usual list, 20 min after arriving
    assert len(lists(world)) == 1
    await tick_at(hass, eng, 9, 59)
    assert len(lists(world)) == 1
    await tick_at(hass, eng, 10, 0)
    assert len(lists(world)) == 2 and lists(world)[-1]["title"] == "📋 At Home: 1 to-do"
    await tick_at(hass, eng, 10, 1)
    await tick_at(hass, eng, 13, 0)
    assert len(lists(world)) == 2  # each time once
    await tick_at(hass, eng, 14, 0)
    assert len(lists(world)) == 3


async def test_not_there_or_nothing_on_the_list_sends_nothing(hass, world, morning):
    _, eng = await setup(hass, world, [{"uid": "g", "summary": "Batteries at the gym"}])
    await set_times(hass, "home", ["10:00"])
    await set_times(hass, "Gym", ["10:00"])
    await move(hass, "home")  # at home, but home's list is empty
    await tick_at(hass, eng, 10, 0)
    assert not lists(world)
    await move(hass, "not_home")  # the gym's time passes while elsewhere
    await set_times(hass, "Gym", ["11:00"])
    await tick_at(hass, eng, 11, 0)
    assert not lists(world)


async def test_arriving_after_a_set_time_does_not_add_a_second_list(hass, world, morning):
    _, eng = await setup(hass, world, [{"uid": "g", "summary": "Batteries at the gym"}])
    await set_times(hass, "Gym", ["08:00"])
    morning.move_to(at(8, 10))
    await move(hass, "Gym")  # shops: shown on arrival
    assert len(lists(world)) == 1
    await tick_at(hass, eng, 8, 11)
    assert len(lists(world)) == 1


async def test_a_time_already_past_when_set_waits_for_tomorrow(hass, world, morning):
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick_at(hass, eng, 8, 25)
    morning.move_to(at(9, 0))
    await set_times(hass, "home", ["08:50"])
    await tick_at(hass, eng, 9, 1)
    assert len(lists(world)) == 1


async def test_missed_by_a_restart_shows_within_half_an_hour_only(hass, world, morning):
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick_at(hass, eng, 8, 25)
    await set_times(hass, "home", ["10:00", "12:00"])
    await tick_at(hass, eng, 10, 29)  # ticks at 10:00 lost (HA restarting): still shown
    assert len(lists(world)) == 2
    await tick_at(hass, eng, 12, 45)  # 12:00 missed by 45 min: skipped, not shown late
    assert len(lists(world)) == 2


async def test_quiet_hours_skip_a_set_time(hass, world, morning):
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick_at(hass, eng, 8, 25)
    await set_times(hass, "home", ["22:30"])  # quiet hours 22:00-07:00
    await tick_at(hass, eng, 22, 30)
    assert len(lists(world)) == 1


async def test_times_in_service_and_sensor(hass, world, morning):
    await setup(hass, world, HOME_TODO)
    await hass.services.async_call(DOMAIN, "set_place_options", {"zone": "home", "times": ["10:00:00", "14:00"]}, blocking=True)
    await hass.async_block_till_done()
    opts = hass.states.get("sensor.nudge_reminders").attributes["place_options"]["home"]
    assert opts == {"delay": 20, "daily": True, "times": ["10:00", "14:00"]}
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "set_place_options", {"zone": "home", "times": ["25:00"]}, blocking=True)
    await set_times(hass, "home", [])  # cleared
    assert hass.states.get("sensor.nudge_reminders").attributes["place_options"]["home"]["times"] == []
