"""Place to-do lists, and voice through Assist."""

from __future__ import annotations

import pytest

from homeassistant.components.conversation import async_converse
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nudge.const import DOMAIN

from nudge_common import DATA, lists, move, sensor, start, tap

# -- place to-do lists ---------------------------------------------------------


async def test_list_shows_on_every_arrival_until_checked_off(hass, world):
    eng = await start(
        hass, world,
        [{"uid": "a", "summary": "Batteries at the gym"}, {"uid": "b", "summary": "Get towels at Gym"}, {"uid": "c", "summary": "Call mom at 6"}],
    )
    assert {u: r["kind"] for u, r in eng.reminders.items() if r.get("kind")} == {"a": "list", "b": "list"}
    await move(hass, "Gym")
    n = lists(world)[-1]
    assert n["title"] == "📋 At Gym: 2 to-dos"
    assert n["message"] == "• Batteries\n• Get towels"
    assert [a["title"] for a in n["data"]["actions"]] == ["✅ All done", "⏰ 1 h", "📋 Open"]
    assert n["data"]["actions"][2] == {"action": "URI", "title": "📋 Open", "uri": "/nudge/list/Gym"}
    assert n["data"]["clickAction"] == "/nudge/list/Gym"  # a tap on it opens that list
    await move(hass, "not_home")
    assert "nudge-list-Gym" in world.cleared  # leaving clears it
    # Ticked off one in Google Tasks: next arrival shows only what's left.
    world.items = [i for i in world.items if i["uid"] != "a"]
    await eng.async_sync()
    await move(hass, "Gym")
    assert lists(world)[-1]["message"] == "• Get towels" and lists(world)[-1]["title"] == "📋 At Gym: 1 to-do"
    # Nags? No: no repeats while there.
    shown = len(lists(world))
    eng._on_tick(__import__("homeassistant.util.dt", fromlist=["utcnow"]).utcnow())
    await hass.async_block_till_done()
    assert len(lists(world)) == shown


async def test_ticking_off_while_there_updates_then_clears(hass, world):
    eng = await start(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}, {"uid": "b", "summary": "Towels at the gym"}])
    await move(hass, "Gym")
    world.items = [i for i in world.items if i["uid"] != "a"]
    await eng.async_sync()
    assert lists(world)[-1]["message"] == "• Towels" and lists(world)[-1]["data"]["alert_once"] is True
    world.items = []
    await eng.async_sync()
    assert "nudge-list-Gym" in world.cleared


async def test_all_done(hass, world):
    eng = await start(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}, {"uid": "b", "summary": "Towels at the gym"}])
    await move(hass, "Gym")
    await tap(hass, "NUDGE_LIST_DONE::Gym")
    assert sorted(u["item"] for u in world.updated) == ["a", "b"]
    assert all(u["status"] == "completed" for u in world.updated)
    assert "nudge-list-Gym" in world.cleared and not any(r.get("kind") == "list" for r in eng.reminders.values())


async def test_list_item_and_reminder_together(hass, world):
    await start(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}, {"uid": "r", "summary": "Stretch when I get to the gym"}])
    await move(hass, "Gym")
    assert lists(world)[-1]["message"] == "• Batteries"
    assert any(n["title"] == "📍 Arrived at Gym" and n["message"] == "Stretch" for n in world.shown)


async def test_list_place_without_zone_asks_where(hass, world):
    eng = await start(hass, world, [{"uid": "a", "summary": "Batteries at Costco"}])
    assert world.shown[-1]["title"] == "📍 Where is Costco?"
    assert eng.reminders["a"]["kind"] == "list"


async def test_sensor_shows_list_items(hass, world):
    await start(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    r = sensor(hass)["reminders"][0]
    assert (r["kind"], r["status"], r["text"], r["place"]) == ("list", "on list", "Batteries", "gym")


# -- voice through Assist ------------------------------------------------------


@pytest.fixture
async def assist(hass: HomeAssistant):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    await hass.async_block_till_done()


async def say(hass, text):
    result = await async_converse(hass, text, None, Context(), language="en")
    return result.response.speech["plain"]["speech"]


async def test_voice_add_to_list(hass, world, assist):
    eng = await start(hass, world, [])
    assert await say(hass, "Add batteries to my Costco list") == "Added batteries to your Costco list."
    assert world.added == ["Batteries at Costco"]
    await hass.async_block_till_done()
    assert any(r.get("kind") == "list" and r["place"] == "costco" for r in eng.reminders.values())
    assert await say(hass, "put paper towels on the gym list") == "Added paper towels to your Gym list."
    assert world.added[-1] == "Paper towels at Gym"


async def test_voice_remind(hass, world, assist):
    eng = await start(hass, world, [])
    assert await say(hass, "remind me to call Mike when I get to work") == "OK, I'll remind you to call Mike when you get to Work."
    assert await say(hass, "remind me to lock the door when I leave home") == "OK, I'll remind you to lock the door when you leave home."
    assert await say(hass, "remind me to buy milk when I get home") == "OK, I'll remind you to buy milk when you get home."
    assert await say(hass, "remind me to get batteries at Costco") == "Added get batteries to your Costco list."
    assert world.added == [
        "Call Mike when I get to work", "Lock the door when I leave home", "Buy milk when I get home", "Get batteries at Costco"
    ]
    await hass.async_block_till_done()
    assert {r["text"] for r in eng.reminders.values()} >= {"Call Mike", "Lock the door", "Buy milk"}
    assert await say(hass, "remind me to email Dave when I get to work on weekdays") == (
        "OK, I'll remind you to email Dave when you get to Work on weekdays."
    )
    assert await say(hass, "remind me to call mum when I get home after 6 pm") == (
        "OK, I'll remind you to call mum when you get home after 6 PM."
    )


async def test_voice_remind_without_place_adds_nothing(hass, world, assist):
    await start(hass, world, [])
    assert (await say(hass, "remind me to call Mike")).startswith("I didn't hear a place or a project.")
    assert world.added == []


async def test_voice_read_list(hass, world, assist):
    await start(hass, world, [{"uid": "a", "summary": "Batteries at Costco"}, {"uid": "b", "summary": "Paper towels at Costco"}])
    assert await say(hass, "what's on my Costco list") == "On your Costco list: batteries and paper towels."
    assert await say(hass, "what is on the gym list") == "Your Gym list is empty."


async def test_voice_unregistered_on_unload(hass, world, assist):
    await start(hass, world, [])
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert "Costco" not in (await say(hass, "Add batteries to my Costco list"))[:30] or world.added == []
    assert world.added == []


async def test_voice_moves_to_the_other_setup_and_back(hass, world, assist):
    """Two setups: one answers at a time. The other takes over while the first is unloaded."""
    await start(hass, world, [])
    first = hass.config_entries.async_entries(DOMAIN)[0]
    second = MockConfigEntry(domain=DOMAIN, title="Alex", data={**DATA, "todo_entity": "todo.alex"})
    hass.states.async_set("todo.alex", "0", {"friendly_name": "Alex"})
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    went_to = []

    async def add_item(call):
        went_to.append(call.data["entity_id"])

    hass.services.async_register("todo", "add_item", add_item)

    async def added_to() -> list[str]:
        went_to.clear()
        await say(hass, "Add batteries to my gym list")
        await hass.async_block_till_done()
        return list(went_to)

    assert await added_to() == ["todo.my_tasks"]
    assert await hass.config_entries.async_unload(first.entry_id)
    assert await added_to() == ["todo.alex"]
    assert await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()
    assert await added_to() == ["todo.my_tasks"]
    assert await hass.config_entries.async_unload(second.entry_id)  # not the one that answers
    assert await added_to() == ["todo.my_tasks"]
    assert await hass.config_entries.async_unload(first.entry_id)
    assert await added_to() == []
