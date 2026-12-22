"""Times ("... when I get home after 6 pm"): windows, and arriving before one opens."""

from __future__ import annotations

import pytest

from homeassistant.util import dt as dt_util

from custom_components.nudge.engine import FIRING, WAITING

from days_test import on_day
from engine_test import at_local, engine, later, move, resync, setup

AFTER_6 = [{"uid": "t", "summary": "Call mum when I get home after 6 pm"}]


def sensor(hass):
    return hass.states.get("sensor.nudge_reminders").attributes["reminders"][0]


async def test_inside_the_window_reminds_on_arrival(hass, world, freezer):
    at_local(freezer, 19)
    await setup(hass, world, AFTER_6)
    assert sensor(hass)["time"] == "after 6 PM" and sensor(hass)["place"] == "home"
    await move(hass, "home")
    assert [n["message"] for n in world.shown] == ["Call mum"]


async def test_early_arrival_reminds_when_the_window_opens(hass, world, freezer):
    at_local(freezer, 16)
    await setup(hass, world, AFTER_6)
    await move(hass, "home")
    assert world.shown == [] and sensor(hass)["opens_at"] and sensor(hass)["status"] == "waiting"
    await move(hass, "unavailable")  # a GPS dropout isn't leaving
    await later(hass, freezer, 119)
    assert world.shown == []
    await later(hass, freezer, 1.1)
    assert [n["message"] for n in world.shown] == ["Call mum"]
    await later(hass, freezer, 1)
    assert len(world.shown) == 1


async def test_left_before_the_window_waits_for_the_next_arrival(hass, world, freezer):
    at_local(freezer, 16)
    await setup(hass, world, AFTER_6)
    await move(hass, "home")
    await move(hass, "not_home")
    await later(hass, freezer, 180)
    assert world.shown == [] and sensor(hass)["opens_at"] is None
    await move(hass, "home")
    assert len(world.shown) == 1


async def test_waiting_for_the_window_survives_a_restart(hass, world, freezer):
    at_local(freezer, 16)
    entry = await setup(hass, world, AFTER_6)
    await move(hass, "home")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await later(hass, freezer, 121)
    assert len(world.shown) == 1


async def test_gone_after_a_restart_forgets_the_arrival(hass, world, freezer):
    at_local(freezer, 16)
    entry = await setup(hass, world, AFTER_6)
    await move(hass, "home")
    assert await hass.config_entries.async_unload(entry.entry_id)
    await move(hass, "not_home")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await later(hass, freezer, 121)
    assert world.shown == [] and "opens_at" not in engine(hass, entry).reminders["t"]


async def test_after_the_window_waits(hass, world, freezer):
    at_local(freezer, 21)
    entry = await setup(
        hass, world, [{"uid": "b", "summary": "Tea when I get home between 6 and 8 pm"}, {"uid": "c", "summary": "Run when I get home before 9 am"}]
    )
    await move(hass, "home")
    assert world.shown == []
    assert all("opens_at" not in r and r["state"] == WAITING for r in engine(hass, entry).reminders.values())


async def test_leaving_counts_only_inside_the_window(hass, world, freezer):
    at_local(freezer, 16)
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)
    await setup(hass, world, [{"uid": "l", "summary": "Lock up when I leave home after 6 pm"}])
    await move(hass, "not_home")
    await later(hass, freezer, 121)
    assert world.shown == []
    await move(hass, "home")
    await move(hass, "not_home")
    assert [n["title"] for n in world.shown] == ["📍 Leaving home"]


async def test_with_days(hass, world, freezer):
    on_day(freezer, 6, 16)  # Sunday
    await setup(hass, world, [{"uid": "d", "summary": "Call mum when I get home on weekdays after 6 pm"}])
    assert sensor(hass)["days"] == "weekdays"
    await move(hass, "home")
    assert sensor(hass)["opens_at"] is None  # not today
    await move(hass, "not_home")
    on_day(freezer, 0, 16)  # Monday
    await move(hass, "home")
    assert world.shown == [] and sensor(hass)["opens_at"]
    await later(hass, freezer, 121)
    assert len(world.shown) == 1


def at_home(hass) -> None:
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)


@pytest.mark.parametrize("options", [None, {"already_there": "next"}, {"already_there": "now"}])
async def test_already_there_says_so_and_reminds_at_its_time(hass, world, freezer, options):
    at_local(freezer, 16)
    at_home(hass)
    entry = await setup(hass, world, AFTER_6, options=options)
    assert [(n["title"], n["message"]) for n in world.shown] == [("📍 You're already home", "I'll remind you at 6 PM: Call mum")]
    await resync(hass, entry)
    assert len(world.shown) == 1  # said once
    await later(hass, freezer, 121)
    assert [n["title"] for n in world.shown[1:]] == ["📍 Arrived at home"]
    assert world.shown[0]["data"]["tag"] == world.shown[1]["data"]["tag"]  # takes the notice's place
    assert world.cleared == []


async def test_already_there_then_left_clears_the_notice(hass, world, freezer):
    at_local(freezer, 16)
    at_home(hass)
    await setup(hass, world, AFTER_6)
    await move(hass, "not_home")
    assert world.cleared == ["nudge-t"]
    await later(hass, freezer, 121)
    assert len(world.shown) == 1  # only the notice
    await move(hass, "home")
    assert world.shown[-1]["title"] == "📍 Arrived at home"


async def test_already_there_left_while_restarting_clears_the_notice(hass, world, freezer):
    at_local(freezer, 16)
    at_home(hass)
    entry = await setup(hass, world, AFTER_6)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await move(hass, "not_home")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert world.cleared == ["nudge-t"] and "told" not in engine(hass, entry).reminders["t"]


async def test_already_there_notice_follows_an_edit(hass, world, freezer):
    at_local(freezer, 16)
    at_home(hass)
    entry = await setup(hass, world, AFTER_6)
    world.items = [{"uid": "t", "summary": "Call mum when I get home after 7:30 pm"}]
    await resync(hass, entry)
    assert world.shown[-1]["message"] == "I'll remind you at 7:30 PM: Call mum"
    world.items = [{"uid": "t", "summary": "Call mum when I get to the gym after 7:30 pm"}]
    await resync(hass, entry)
    assert world.cleared == ["nudge-t"] and len(world.shown) == 2


async def test_already_there_not_for_leaving_or_other_days(hass, world, freezer):
    on_day(freezer, 6, 16)  # Sunday
    at_home(hass)
    await setup(
        hass,
        world,
        [
            {"uid": "l", "summary": "Lock up when I leave home after 6 pm"},
            {"uid": "w", "summary": "Call mum when I get home on weekdays after 6 pm"},
            {"uid": "g", "summary": "Stretch when I get to the gym after 6 pm"},
        ],
    )
    await later(hass, freezer, 121)
    assert world.shown == []


async def test_already_there_inside_the_window_follows_the_option(hass, world, freezer):
    at_local(freezer, 19)
    at_home(hass)
    await setup(hass, world, AFTER_6)
    assert world.shown == []


async def test_opening_in_quiet_hours_reminds_but_repeats_wait(hass, world, freezer):
    at_local(freezer, 21)
    entry = await setup(hass, world, [{"uid": "q", "summary": "Meds when I get home after 11 pm"}])
    await move(hass, "home")
    await later(hass, freezer, 121)
    assert len(world.shown) == 1  # you chose the time
    nxt = dt_util.as_local(dt_util.parse_datetime(engine(hass, entry).reminders["q"]["next_at"]))
    assert nxt.hour == 7


async def test_renamed_while_waiting_there(hass, world, freezer):
    at_local(freezer, 16)
    entry = await setup(hass, world, AFTER_6)
    await move(hass, "home")
    world.items = [{"uid": "t", "summary": "Call mum when I get home after 5 pm"}]
    await resync(hass, entry)
    assert world.shown == []
    await later(hass, freezer, 61)
    assert len(world.shown) == 1


async def test_time_removed_while_there_reminds_now(hass, world, freezer):
    at_local(freezer, 16)
    entry = await setup(hass, world, AFTER_6)
    await move(hass, "home")
    world.items = [{"uid": "t", "summary": "Call mum when I get home"}]
    await resync(hass, entry)
    assert len(world.shown) == 1


async def test_reminders_stored_by_older_versions(hass, world, freezer):
    """Before times were understood, "home after 6 pm" was stored as a place without a zone."""
    at_local(freezer, 19)
    entry = await setup(hass, world, [*AFTER_6, {"uid": "o", "summary": "Buy milk when I get home"}])
    eng = engine(hass, entry)
    old = {k: v for k, v in eng.reminders["t"].items() if k != "after"}
    eng.reminders["t"] = {**old, "place": "home after 6 pm", "zones": [], "suggestion": None}
    eng._asking_where["home after 6 pm"] = "t"
    await resync(hass, entry)
    assert eng.reminders["t"]["zones"] == ["zone.home"] and eng.reminders["t"]["after"] == "18:00"
    assert "nudge-zone-t" in world.cleared and eng._asking_where == {}
    await move(hass, "home")
    assert sorted(n["message"] for n in world.shown) == ["Buy milk", "Call mum"]
    assert {r["state"] for r in eng.reminders.values()} == {FIRING}


async def test_with_a_project(hass, world, freezer):
    at_local(freezer, 19)
    entry = await setup(hass, world, [{"uid": "p", "summary": "Water it when I get home after 6 pm in garden planner"}])
    await engine(hass, entry).async_save_label("project", "Garden planner", None)
    await hass.async_block_till_done()
    rem = engine(hass, entry).reminders["p"]
    assert (rem["place"], rem["after"]) == ("home", "18:00")
    assert hass.states.get("sensor.nudge_reminders").attributes["task_labels"]["p"]["project"] == "Garden planner"
