"""More lists (a list named after a zone is that zone's to-dos) and categories."""

from __future__ import annotations

import pytest

from homeassistant.exceptions import ServiceValidationError

from nudge_common import call, move, sensor, start, tap

GYM_LIST = {"todo.gym": ("Gym", [{"uid": "g1", "summary": "Wipe the bench"}, {"uid": "g2", "summary": "Stretch when I leave the gym"}])}


async def test_a_list_named_after_a_zone_is_its_to_dos(hass, world):
    eng = await start(
        hass, world, [{"uid": "m", "summary": "Call mom"}],
        lists={**GYM_LIST, "todo.groceries": ("Groceries", [{"uid": "x", "summary": "Eggs"}])},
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
    await tap(hass, "NUDGE_LIST_DONE::Gym")
    assert world.lists["todo.gym"] == [{"uid": "g2", "summary": "Stretch when I leave the gym"}]


async def test_a_zone_list_item_matches_exactly_its_zone(hass, world):
    hass.states.async_set("zone.mikes_gym", "0", {"friendly_name": "Mike's Gym"})
    eng = await start(hass, world, lists=GYM_LIST)
    assert eng.reminders["g1"]["zones"] == ["zone.gym"]  # not Mike's Gym too


async def test_chosen_lists_option(hass, world):
    eng = await start(
        hass, world, lists={**GYM_LIST, "todo.groceries": ("Groceries", [{"uid": "x", "summary": "Eggs"}])},
        options={"extra_lists": ["todo.groceries"]},
    )
    assert eng.lists == ["todo.my_tasks", "todo.groceries"]
    assert "g1" not in eng.reminders and "x" not in eng.reminders  # Eggs: a plain to-do (screen)


async def test_done_and_moving_work_in_the_items_own_list(hass, world):
    eng = await start(hass, world, lists=GYM_LIST)
    await call(hass, "move_to_place", uid="g1", zone="home")
    assert world.lists["todo.gym"][0]["summary"] == "Wipe the bench at home"
    assert eng.reminders["g1"]["zones"] == ["zone.home"] and not eng.reminders["g1"].get("list_zone")
    await call(hass, "done", uid="g1")
    assert [str(u["entity_id"]).strip("[]'") for u in world.updated if u.get("status") == "completed"] == ["todo.gym"]


async def test_zone_list_item_cant_lose_its_place(hass, world):
    await start(hass, world, lists=GYM_LIST)
    with pytest.raises(ServiceValidationError, match="zone's own list"):
        await call(hass, "move_to_place", uid="g1", zone="")


async def test_unreadable_extra_list_keeps_its_items(hass, world):
    eng = await start(hass, world, lists=GYM_LIST)

    async def broken(call):
        if "todo.gym" in str(call.data["entity_id"]):
            raise RuntimeError("offline")
        return {"todo.my_tasks": {"items": []}}

    hass.services.async_register("todo", "get_items", broken, supports_response="only")
    await eng.async_sync()
    assert "g1" in eng.reminders


# -- categories -------------------------------------------------------------------


async def set_category(hass, uid, name):
    await call(hass, "set_category", uid=uid, category=name)


async def test_categories(hass, world):
    eng = await start(hass, world, [{"uid": "p", "summary": "Call mom"}, {"uid": "c", "summary": "Batteries at the gym"}])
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
