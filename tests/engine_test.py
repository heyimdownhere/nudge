"""The engine inside a test Home Assistant: triggers, repeats, buttons, Google-side changes."""

from __future__ import annotations

from datetime import datetime, timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def setup(hass: HomeAssistant, world, items=(), options=None) -> MockConfigEntry:
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def engine(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


async def move(hass: HomeAssistant, state: str) -> None:
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, old.attributes)
    await hass.async_block_till_done()


async def later(hass: HomeAssistant, freezer, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def at_local(freezer, hour: int, minute: int = 0) -> None:
    """Pin the clock to today at hour:minute in Home Assistant's time zone."""
    now = dt_util.now()
    freezer.move_to(dt_util.as_utc(now.replace(hour=hour, minute=minute, second=0, microsecond=0)))


async def resync(hass, entry) -> None:
    await engine(hass, entry).async_sync()
    await hass.async_block_till_done()


async def test_arrive_fires_once_with_buttons(hass, world):
    await setup(hass, world, [{"uid": "a", "summary": "Buy milk when I get to the gym"}])
    assert world.shown == []
    await move(hass, "Gym")
    assert len(world.shown) == 1
    n = world.shown[0]
    assert n["title"] == "📍 Arrived at Gym"
    assert n["message"] == "Buy milk"
    assert [a["action"] for a in n["data"]["actions"]] == ["NUDGE_DONE::a", "NUDGE_SNOOZE::a"]
    await move(hass, "not_home")
    await move(hass, "Gym")
    assert len(world.shown) == 1  # already firing; arriving again doesn't double up


async def test_plain_tasks_are_ignored(hass, world):
    entry = await setup(hass, world, [{"uid": "p", "summary": "Call mum at 6"}])
    await move(hass, "home")
    assert world.shown == [] and engine(hass, entry).reminders == {}


async def test_leave(hass, world):
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)
    await setup(hass, world, [{"uid": "l", "summary": "Take the bins out when I leave home"}])
    await move(hass, "not_home")
    assert world.shown[0]["title"] == "📍 Leaving home"


async def test_any_train_station(hass, world):
    await setup(hass, world, [{"uid": "t", "summary": "Top up my card when I get to the station"}])
    await move(hass, "Train - Central")
    assert len(world.shown) == 1


async def test_repeats_by_priority_until_done(hass, world, freezer):
    at_local(freezer, 12)  # midday: outside quiet hours
    entry = await setup(hass, world, [{"uid": "h", "summary": "Important: pay rent when I get home"}])
    await move(hass, "home")
    assert len(world.shown) == 1
    await later(hass, freezer, 10)
    assert len(world.shown) == 1
    await later(hass, freezer, 16)
    assert len(world.shown) == 2 and world.shown[1]["title"].endswith("reminder 2")
    hass.bus.async_fire("mobile_app_notification_action", {"action": "NUDGE_DONE::h"})
    await hass.async_block_till_done()
    assert world.updated == [{"entity_id": ["todo.my_tasks"], "item": "h", "status": "completed"}] or (
        world.updated[0]["item"] == "h" and world.updated[0]["status"] == "completed"
    )
    assert "nudge-h" in world.cleared
    assert engine(hass, entry).reminders == {}
    await later(hass, freezer, 60)
    assert len(world.shown) == 2


async def test_repeat_option_and_snooze(hass, world, freezer):
    at_local(freezer, 12)  # midday: outside quiet hours
    await setup(
        hass, world, [{"uid": "n", "summary": "Water plants when I get home"}], options={"repeat_normal": 0, "snooze_minutes": 5}
    )
    await move(hass, "home")
    assert world.shown[0]["data"]["actions"][1]["title"] == "⏰ 5 min"
    await later(hass, freezer, 120)
    assert len(world.shown) == 1  # repeat 0 = once
    hass.bus.async_fire("mobile_app_notification_action", {"action": "NUDGE_SNOOZE::n"})
    await hass.async_block_till_done()
    await later(hass, freezer, 6)
    assert len(world.shown) == 2


async def test_completed_in_google_clears(hass, world):
    entry = await setup(hass, world, [{"uid": "g", "summary": "Buy milk when I get home"}])
    await move(hass, "home")
    world.items = []
    await resync(hass, entry)
    assert "nudge-g" in world.cleared and engine(hass, entry).reminders == {}


async def test_renamed_in_google(hass, world):
    entry = await setup(hass, world, [{"uid": "r", "summary": "Buy milk when I get home"}])
    world.items = [{"uid": "r", "summary": "Buy milk when I get to the gym"}]
    await resync(hass, entry)
    assert engine(hass, entry).reminders["r"]["zones"] == ["zone.gym"]
    await move(hass, "home")
    assert world.shown == []
    await move(hass, "Gym")
    assert len(world.shown) == 1
    world.items = [{"uid": "r", "summary": "Buy milk"}]  # no place any more
    await resync(hass, entry)
    assert engine(hass, entry).reminders == {} and "nudge-r" in world.cleared


async def test_unknown_place_then_zone_added(hass, world):
    entry = await setup(hass, world, [{"uid": "u", "summary": "Get stamps when I get to the post office"}])
    assert world.shown[0]["title"] == "📍 Where is Post Office?"  # nothing found: "I'm here now" only
    hass.states.async_set("zone.post_office", "0", {"friendly_name": "Post Office"})
    await resync(hass, entry)
    assert len(world.shown) == 1  # no repeat of the notice
    await move(hass, "Post Office")
    assert world.shown[-1]["title"] == "📍 Arrived at Post Office"


async def test_already_there_default_waits(hass, world):
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)
    await setup(hass, world, [{"uid": "w", "summary": "Buy milk when I get home"}])
    assert world.shown == []
    await move(hass, "not_home")
    await move(hass, "home")
    assert len(world.shown) == 1


async def test_already_there_now(hass, world):
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)
    await setup(hass, world, [{"uid": "x", "summary": "Buy milk when I get home"}], options={"already_there": "now"})
    assert len(world.shown) == 1


async def test_survives_restart(hass, world, freezer):
    at_local(freezer, 12)  # midday: outside quiet hours
    entry = await setup(hass, world, [{"uid": "s", "summary": "Urgent: feed Lilly when I get home"}])
    await move(hass, "home")
    assert world.shown[0]["data"]["channel"] == "alarm_stream" and world.shown[0]["data"]["sticky"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await later(hass, freezer, 6)
    assert len(world.shown) == 2


async def test_gps_dropout_is_not_an_arrival(hass, world):
    hass.states.async_set("person.sam", "home", hass.states.get("person.sam").attributes)
    await setup(hass, world, [{"uid": "d", "summary": "Buy milk when I get home"}, {"uid": "e", "summary": "Lock up when I leave home"}])
    await move(hass, "unavailable")
    await move(hass, "home")
    await move(hass, "unknown")
    await move(hass, "home")
    assert world.shown == []  # never really left
    await move(hass, "not_home")
    assert [n["message"] for n in world.shown] == ["Lock up"]


async def test_new_zone_joins_waiting_reminder(hass, world):
    entry = await setup(hass, world, [{"uid": "z", "summary": "Top up card when I get to the station"}])
    assert engine(hass, entry).reminders["z"]["zones"] == ["zone.train_central"]
    hass.states.async_set("zone.train_westfield", "0", {"friendly_name": "Train - Westfield"})
    await resync(hass, entry)
    await move(hass, "Train - Westfield")
    assert len(world.shown) == 1


async def test_sensor_lists_reminders(hass, world):
    await setup(
        hass,
        world,
        [
            {"uid": "1", "summary": "Buy milk when I get home"},
            {"uid": "2", "summary": "Urgent: stamps when I get to the post office"},
            {"uid": "3", "summary": "Call mum at 6"},
        ],
    )
    state = hass.states.get("sensor.nudge_reminders")
    assert state is not None, [s.entity_id for s in hass.states.async_all("sensor")]
    assert state.state == "2"
    assert state.attributes["reminding"] == 0
    assert {(r["text"], r["status"]) for r in state.attributes["reminders"]} == {("Buy milk", "waiting"), ("Stamps", "no zone")}
    await move(hass, "home")
    state = hass.states.get("sensor.nudge_reminders")
    assert state.attributes["reminding"] == 1
    assert state.attributes["reminders"][0]["text"] == "Buy milk"


async def test_quiet_hours_hold_repeats_until_morning(hass, world, freezer):
    at_local(freezer, 21, 50)
    await setup(hass, world, [{"uid": "q", "summary": "Important: pay rent when I get home"}])
    await move(hass, "home")  # arriving always reminds, even late
    assert len(world.shown) == 1
    await later(hass, freezer, 16)  # 22:06: a repeat would be due, but it is quiet
    await later(hass, freezer, 60 * 4)  # 02:06
    assert len(world.shown) == 1
    at_local(freezer, 7, 1)
    freezer.tick(timedelta(days=1))
    await later(hass, freezer, 0.5)
    assert len(world.shown) == 2


async def test_quiet_hours_do_not_hold_urgent(hass, world, freezer):
    at_local(freezer, 23, 0)
    await setup(hass, world, [{"uid": "u", "summary": "Urgent: take pills when I get home"}])
    await move(hass, "home")
    await later(hass, freezer, 6)
    assert len(world.shown) == 2


async def test_quiet_hours_off(hass, world, freezer):
    at_local(freezer, 23, 0)
    await setup(
        hass,
        world,
        [{"uid": "o", "summary": "Important: pay rent when I get home"}],
        options={"quiet_start": "00:00:00", "quiet_end": "00:00:00"},
    )
    await move(hass, "home")
    await later(hass, freezer, 16)
    assert len(world.shown) == 2


async def test_overdue_repeat_after_downtime_waits_for_morning(hass, world, freezer):
    at_local(freezer, 21, 0)
    entry = await setup(hass, world, [{"uid": "x", "summary": "Pay rent when I get home"}])
    await move(hass, "home")
    rem = engine(hass, entry).reminders["x"]
    assert len(world.shown) == 1
    at_local(freezer, 3, 0)  # as if HA was off and comes back at 3 AM with the repeat overdue
    freezer.tick(timedelta(days=1))
    rem["next_at"] = (dt_util.utcnow() - timedelta(hours=1)).isoformat()
    await later(hass, freezer, 0.5)
    assert len(world.shown) == 1
    assert dt_util.as_local(dt_util.parse_datetime(rem["next_at"])).hour == 7


async def test_diagnostics(hass, world):
    from custom_components.nudge.diagnostics import async_get_config_entry_diagnostics

    entry = await setup(hass, world, [{"uid": "g", "summary": "Buy milk when I get to the gym"}])
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["reminders"]["g"]["zones"] == ["zone.gym"] and diag["person_state"] == "not_home"



async def test_task_said_just_before_arriving(hass, world):
    await setup(hass, world, [])
    world.google = [{"uid": "j", "summary": "Buy milk when I get to the gym"}]  # Google has it, HA not yet
    await move(hass, "Gym")
    assert world.refreshes >= 1
    assert [n["message"] for n in world.shown] == ["Buy milk"]


async def test_refreshes_google_every_30_seconds(hass, world, freezer):
    at_local(freezer, 12)
    await setup(hass, world, [])
    start = world.refreshes
    for _ in range(120):  # one hour in 30-second steps
        await later(hass, freezer, 0.5)
    assert 118 <= world.refreshes - start <= 121  # every tick, not every other one



async def test_refresh_option_and_floor(hass, world, freezer):
    at_local(freezer, 12)
    entry = await setup(hass, world, [], options={"refresh_seconds": 120})
    start = world.refreshes
    for _ in range(30):  # 15 minutes
        await later(hass, freezer, 0.5)
    assert 7 <= world.refreshes - start <= 8
    assert engine(hass, entry).refresh.total_seconds() == 120
    hass.config_entries.async_update_entry(entry, options={"refresh_seconds": 5})
    await hass.async_block_till_done()
    assert engine(hass, entry).refresh.total_seconds() == 30  # never below the floor
