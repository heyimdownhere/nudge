"""Zone to-do lists: when they show (after N minutes there, once a day, Later), and
giving a task a zone from the Nudge screen."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def setup(hass, world, items, options=None):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]


async def move(hass, state):
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, old.attributes)
    await hass.async_block_till_done()


async def tick(hass, eng, minutes):
    eng._on_tick(dt_util.utcnow() + timedelta(minutes=minutes))
    await hass.async_block_till_done()


def lists(world):
    return [n for n in world.shown if n["title"].startswith("📋")]


HOME_TODO = [{"uid": "d", "summary": "Fix the squeaky door at home"}]


@pytest.fixture
def daytime(freezer):
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=12, minute=0)))
    return freezer


async def test_home_list_waits_20_minutes_then_once_a_day(hass, world, daytime):
    _, eng = await setup(hass, world, HOME_TODO)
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
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await move(hass, "not_home")
    await tick(hass, eng, 30)
    assert not lists(world)


async def test_shops_show_on_arrival(hass, world, daytime):
    await setup(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    await move(hass, "Gym")
    assert lists(world)[-1]["title"] == "📋 At Gym: 1 to-do"


async def test_later_shows_it_again_in_an_hour_if_still_there(hass, world, daytime):
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick(hass, eng, 21)
    hass.bus.async_fire("mobile_app_notification_action", {"action": "NUDGE_LIST_LATER::home"})
    await hass.async_block_till_done()
    assert "nudge-list-home" in world.cleared
    await tick(hass, eng, 50)
    assert len(lists(world)) == 1
    await tick(hass, eng, 61)
    assert len(lists(world)) == 2  # Later beats "once a day"


async def test_delayed_list_waits_out_quiet_hours(hass, world, freezer):
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=21, minute=50)))
    _, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    await tick(hass, eng, 30)  # 22:20: quiet
    assert not lists(world)
    due = dt_util.as_local(dt_util.parse_datetime(eng.place_opts.visits["home"]["due"]))
    assert (due.hour, due.minute) == (7, 0)


async def test_place_options_service_and_sensor(hass, world, daytime):
    _, eng = await setup(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    opts = hass.states.get("sensor.nudge_reminders").attributes["place_options"]
    assert opts["home"] == {"delay": 20, "daily": True, "times": []} and opts["Gym"] == {"delay": 0, "daily": False, "times": []}
    await hass.services.async_call(DOMAIN, "set_place_options", {"zone": "Gym", "delay_minutes": 5, "once_a_day": True}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nudge_reminders").attributes["place_options"]["Gym"] == {"delay": 5, "daily": True, "times": []}
    assert hass.states.get("sensor.nudge_reminders").attributes["reminders"][0]["zone"] == "Gym"
    await move(hass, "Gym")
    assert not lists(world)
    await tick(hass, eng, 6)
    assert len(lists(world)) == 1


async def test_waiting_list_survives_a_restart(hass, world, daytime):
    entry, eng = await setup(hass, world, HOME_TODO)
    await move(hass, "home")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    eng = hass.data[DOMAIN][entry.entry_id]
    await tick(hass, eng, 21)
    assert len(lists(world)) == 1


# -- giving a task a zone -------------------------------------------------------


async def move_to(hass, uid, zone):
    await hass.services.async_call(DOMAIN, "move_to_place", {"uid": uid, "zone": zone}, blocking=True)
    await hass.async_block_till_done()


async def test_plain_task_moves_to_a_zone_and_back(hass, world):
    _, eng = await setup(hass, world, [{"uid": "p", "summary": "Fix the squeaky door."}])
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
