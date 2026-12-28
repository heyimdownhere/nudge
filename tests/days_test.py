"""Days ("... when I get to work on weekdays") and quiet hours for urgent reminders."""

from __future__ import annotations

from nudge_common import at_local, engine, later, move, on_day, sensor, setup

WEEKDAY_GYM = [{"uid": "w", "summary": "Pack shoes when I get to the gym on weekdays"}]


async def test_arrival_on_another_day_waits(hass, world, freezer):
    on_day(freezer, 5)  # Saturday
    entry = await setup(hass, world, WEEKDAY_GYM)
    assert engine(hass, entry).reminders["w"]["days"] == [0, 1, 2, 3, 4]
    await move(hass, "Gym")
    assert world.shown == []
    await move(hass, "not_home")
    on_day(freezer, 0)  # Monday
    await move(hass, "Gym")
    assert [n["message"] for n in world.shown] == ["Pack shoes"]


async def test_days_on_the_screen(hass, world, freezer):
    on_day(freezer, 5)
    await setup(hass, world, WEEKDAY_GYM)
    rem = sensor(hass)["reminders"][0]
    assert rem["days"] == "weekdays" and rem["status"] == "waiting"


async def test_already_there_respects_days(hass, world, freezer):
    on_day(freezer, 6)  # Sunday, at the gym
    await move(hass, "Gym")
    await setup(hass, world, WEEKDAY_GYM, options={"already_there": "now"})
    assert world.shown == []


async def test_quiet_hours_for_urgent_option(hass, world, freezer):
    at_local(freezer, 23, 0)
    await setup(hass, world, [{"uid": "u", "summary": "Urgent: take pills when I get home"}], options={"quiet_urgent": True})
    await move(hass, "home")
    assert len(world.shown) == 1  # arriving still reminds straight away
    await later(hass, freezer, 6)
    await later(hass, freezer, 60)  # 00:06
    assert len(world.shown) == 1
