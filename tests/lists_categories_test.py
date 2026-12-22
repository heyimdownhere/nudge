"""More lists (a list named after a zone is that zone's to-dos) and categories."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import ServiceValidationError

from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def setup(hass, world, items=(), lists=None, options=None):
    world.items = [dict(i) for i in items]
    for entity_id, (name, its) in (lists or {}).items():
        hass.states.async_set(entity_id, str(len(its)), {"friendly_name": name})
        world.lists[entity_id] = [dict(i) for i in its]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA, options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def move(hass, state):
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, old.attributes)
    await hass.async_block_till_done()


def sensor(hass):
    return hass.states.get("sensor.nudge_reminders").attributes


GYM_LIST = {"todo.gym": ("Gym", [{"uid": "g1", "summary": "Wipe the bench"}, {"uid": "g2", "summary": "Stretch when I leave the gym"}])}


async def test_a_list_named_after_a_zone_is_its_to_dos(hass, world):
    eng = await setup(
        hass, world, [{"uid": "m", "summary": "Call mom"}],
        {**GYM_LIST, "todo.groceries": ("Groceries", [{"uid": "x", "summary": "Eggs"}])},
    )
    assert eng.lists == ["todo.my_tasks", "todo.gym"]  # Groceries isn't a zone: not read by default
    g1 = eng.reminders["g1"]
    assert (g1["kind"], g1["text"], g1["zones"], g1["list"]) == ("list", "Wipe the bench", ["zone.gym"], "todo.gym")
    assert eng.reminders["g2"]["event"] == "leave"  # a reminder on that list is still a reminder
    assert "m" not in eng.reminders
    attrs = sensor(hass)
    assert attrs["todo_lists"] == ["todo.my_tasks", "todo.gym"]
    row = next(r for r in attrs["reminders"] if r["uid"] == "g1")
    assert row["list"] == "todo.gym" and row["on_zone_list"] is True and row["zone"] == "Gym"
    # Arriving shows it; "All done" completes it in its own list.
    await move(hass, "Gym")
    assert any(n["title"] == "📋 At Gym: 1 to-do" for n in world.shown)
    hass.bus.async_fire("mobile_app_notification_action", {"action": "NUDGE_LIST_DONE::Gym"})
    await hass.async_block_till_done()
    assert world.lists["todo.gym"] == [{"uid": "g2", "summary": "Stretch when I leave the gym"}]


async def test_a_zone_list_item_matches_exactly_its_zone(hass, world):
    hass.states.async_set("zone.mikes_gym", "0", {"friendly_name": "Mike's Gym"})
    eng = await setup(hass, world, lists=GYM_LIST)
    assert eng.reminders["g1"]["zones"] == ["zone.gym"]  # not Mike's Gym too


async def test_chosen_lists_option(hass, world):
    eng = await setup(
        hass, world, lists={**GYM_LIST, "todo.groceries": ("Groceries", [{"uid": "x", "summary": "Eggs"}])},
        options={"extra_lists": ["todo.groceries"]},
    )
    assert eng.lists == ["todo.my_tasks", "todo.groceries"]
    assert "g1" not in eng.reminders and "x" not in eng.reminders  # Eggs: a plain to-do (screen)


async def test_done_and_moving_work_in_the_items_own_list(hass, world):
    eng = await setup(hass, world, lists=GYM_LIST)
    await hass.services.async_call(DOMAIN, "move_to_place", {"uid": "g1", "zone": "home"}, blocking=True)
    await hass.async_block_till_done()
    assert world.lists["todo.gym"][0]["summary"] == "Wipe the bench at home"
    assert eng.reminders["g1"]["zones"] == ["zone.home"] and not eng.reminders["g1"].get("list_zone")
    await hass.services.async_call(DOMAIN, "done", {"uid": "g1"}, blocking=True)
    await hass.async_block_till_done()
    assert [str(u["entity_id"]).strip("[]'") for u in world.updated if u.get("status") == "completed"] == ["todo.gym"]


async def test_zone_list_item_cant_lose_its_place(hass, world):
    await setup(hass, world, lists=GYM_LIST)
    with pytest.raises(ServiceValidationError, match="zone's own list"):
        await hass.services.async_call(DOMAIN, "move_to_place", {"uid": "g1", "zone": ""}, blocking=True)


async def test_unreadable_extra_list_keeps_its_items(hass, world):
    eng = await setup(hass, world, lists=GYM_LIST)

    async def broken(call):
        if "todo.gym" in str(call.data["entity_id"]):
            raise RuntimeError("offline")
        return {"todo.my_tasks": {"items": []}}

    hass.services.async_register("todo", "get_items", broken, supports_response="only")
    await eng.async_sync()
    assert "g1" in eng.reminders


# -- categories -------------------------------------------------------------------


async def set_category(hass, uid, name):
    await hass.services.async_call(DOMAIN, "set_category", {"uid": uid, "category": name}, blocking=True)
    await hass.async_block_till_done()


async def test_categories(hass, world):
    eng = await setup(hass, world, [{"uid": "p", "summary": "Call mom"}, {"uid": "c", "summary": "Batteries at the gym"}])
    await set_category(hass, "p", "calls")  # matches the existing "Calls"
    await set_category(hass, "c", "Big shop")  # a new one
    assert {u: row["category"] for u, row in sensor(hass)["task_labels"].items()} == {"p": "Calls", "c": "Big shop"}
    names = list(sensor(hass)["categories"])
    assert names[-1] == "Big shop" and "Errands" in names
    await set_category(hass, "p", "")
    assert "p" not in sensor(hass)["task_labels"]
    with pytest.raises(ServiceValidationError, match="No open task"):
        await set_category(hass, "gone", "Calls")
    # A finished task's category is forgotten.
    world.items = [i for i in world.items if i["uid"] != "c"]
    await eng.async_sync()
    assert "c" not in eng.labels["category"].items
