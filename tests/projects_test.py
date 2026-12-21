"""Projects and categories said in the title, and popups that stay on the phone."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.conversation import async_converse
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from custom_components.nudge import engine as engine_module
from custom_components.nudge.const import DOMAIN

DATA = {"todo_entity": "todo.my_tasks", "person": "person.sam", "notify_service": "mobile_app_s25ultra"}


async def setup(hass, world, items=()):
    world.items = [dict(i) for i in items]
    entry = MockConfigEntry(domain=DOMAIN, title="Nudge", data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


async def call(hass, service, **data):
    await hass.services.async_call(DOMAIN, service, data, blocking=True)
    await hass.async_block_till_done()


async def project(hass, name, *aliases):
    await call(hass, "save_label", kind="project", name=name, aliases=list(aliases))


async def move(hass, state):
    old = hass.states.get("person.sam")
    hass.states.async_set("person.sam", state, old.attributes)
    await hass.async_block_till_done()


async def tap(hass, action):
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()


def sensor(hass):
    return hass.states.get("sensor.nudge_reminders").attributes


# -- projects ---------------------------------------------------------------------


async def test_a_plain_task_gets_its_project_from_the_title(hass, world):
    eng = await setup(hass, world, [{"uid": "b", "summary": "Add a boss to the moon crew"}])
    assert sensor(hass)["task_labels"] == {}
    await project(hass, "moonbase")
    assert sensor(hass)["task_labels"] == {}
    await project(hass, "moonbase", "moon crew", "Moon Crew", "")  # tasks already there follow
    assert sensor(hass)["projects"] == {"moonbase": ["Moon Crew"]}
    assert sensor(hass)["task_labels"] == {"b": {"project": "moonbase", "text": "Add a boss"}}
    assert "b" not in eng.reminders  # still a plain to-do
    await call(hass, "delete_label", kind="project", name="Moonbase")
    assert sensor(hass)["projects"] == {} and sensor(hass)["task_labels"] == {}


async def test_project_and_place_together(hass, world):
    eng = await setup(hass, world)
    await project(hass, "moonbase")
    await project(hass, "nudge")
    world.items = [
        {"uid": "a", "summary": "Add a boss in moonbase when I get home"},
        {"uid": "b", "summary": "Add a boss when I get home in moonbase"},
        {"uid": "c", "summary": "Print the logo at home for moonbase"},
        {"uid": "d", "summary": "Print the logo when I get to nudge"},  # a place, whatever it's called
    ]
    await eng.async_sync()
    labels = sensor(hass)["task_labels"]
    for uid in "abc":
        assert labels[uid]["project"] == "moonbase" and eng.reminders[uid]["zones"] == ["zone.home"], uid
    assert (labels["a"]["text"], labels["b"]["text"], labels["c"]["text"]) == ("Add a boss", "Add a boss", "Print the logo")
    assert eng.reminders["b"]["text"] == "Add a boss in moonbase"  # what the phone shows
    assert eng.reminders["d"]["place"] == "nudge" and "d" not in labels
    # Moving it to another zone keeps the project in its title.
    await call(hass, "move_to_place", uid="c", zone="Gym")
    assert next(i for i in world.items if i["uid"] == "c")["summary"] == "Print the logo for moonbase at Gym"
    assert sensor(hass)["task_labels"]["c"]["project"] == "moonbase"


async def test_a_label_added_later_fixes_a_misread_place(hass, world):
    eng = await setup(hass, world, [{"uid": "c", "summary": "Print the logo at home in moonbase"}])
    assert eng.reminders["c"]["place"] == "home in moonbase"
    await project(hass, "moonbase")
    assert eng.reminders["c"]["zones"] == ["zone.home"]


async def test_a_pick_wins_over_the_title(hass, world):
    await setup(hass, world, [{"uid": "b", "summary": "Add a boss in moonbase"}, {"uid": "p", "summary": "Call mom"}])
    await project(hass, "moonbase")
    await call(hass, "set_project", uid="p", project="Family")  # a new one
    await call(hass, "set_project", uid="b", project="")
    assert sensor(hass)["task_labels"] == {"p": {"project": "Family"}}
    assert list(sensor(hass)["projects"]) == ["moonbase", "Family"]


async def test_label_errors_are_clear(hass, world):
    await setup(hass, world)
    with pytest.raises(ServiceValidationError, match="no label called"):
        await call(hass, "delete_label", kind="project", name="nope")
    with pytest.raises(ServiceValidationError, match="needs a name"):
        await call(hass, "save_label", kind="project", name="  ")


async def test_labels_survive_a_restart(hass, world):
    await setup(hass, world, [{"uid": "b", "summary": "Fix the moon crew"}])
    await project(hass, "moonbase", "moon crew")
    await call(hass, "set_project", uid="b", project="moonbase")
    assert await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()
    assert sensor(hass)["projects"] == {"moonbase": ["moon crew"]}
    assert sensor(hass)["task_labels"]["b"]["project"] == "moonbase"


async def test_voice(hass, world):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    await setup(hass, world)
    await project(hass, "moonbase", "moon crew")

    async def say(text):
        reply = (await async_converse(hass, text, None, Context(), language="en")).response.speech["plain"]["speech"]
        await hass.async_block_till_done()
        return reply

    assert await say("remind me to add a boss in moon base") == "OK, in moonbase: add a boss."
    assert await say("add fix the menu to my moon crew list") == "Added fix the menu to your moonbase list."
    assert await say("add new music to the moonbase project") == "Added new music to your moonbase list."
    assert world.added == ["Add a boss in moon base", "Fix the menu in moonbase", "New music in moonbase"]
    assert await say("what's on my moonbase list") == "In moonbase: add a boss, fix the menu and new music."
    assert await say("add tape to my gym list") == "Added tape to your Gym list."  # places still work


# -- popups --------------------------------------------------------------------------


async def test_done_on_a_popup_that_stayed_clears_it_again(hass, world, freezer):
    """2026-12-19: the clear never reached the phone; 7 more taps on Done did nothing."""
    await setup(hass, world, [{"uid": "w", "summary": "Water plants when I get to the gym"}])
    await move(hass, "Gym")
    assert world.shown[-1]["data"]["clickAction"] == "/nudge/item/w"  # a tap on it opens it in Nudge
    await tap(hass, "NUDGE_DONE::w")
    clear = world.sent[-1]
    assert clear["data"] == {"tag": "nudge-w", "ttl": 0, "priority": "high"}  # not held back while asleep
    await tap(hass, "NUDGE_DONE::w")  # the same tap, delivered twice
    assert world.cleared.count("nudge-w") == 1
    freezer.tick(timedelta(minutes=60))
    await tap(hass, "NUDGE_DONE::w")
    await tap(hass, "NUDGE_DONE::w")
    assert world.cleared.count("nudge-w") == 2
    await tap(hass, "NUDGE_LIST_DONE::Gym")
    assert "nudge-list-Gym" in world.cleared


async def test_done_is_tried_again_and_a_failure_is_reported(hass, world, monkeypatch):
    monkeypatch.setattr(engine_module, "COMPLETE_RETRIES", (0, 0, 0))
    eng = await setup(hass, world, [{"uid": "w", "summary": "Water plants when I get to the gym"}])
    await move(hass, "Gym")
    tries = []

    async def update_item(service_call):
        tries.append(service_call.data["item"])
        await eng.async_sync()  # a sync meanwhile still reads it as open: not picked up again
        assert "w" not in eng.reminders
        if len(tries) <= failures:
            raise HomeAssistantError("Google timed out")
        world.items = []

    hass.services.async_register("todo", "update_item", update_item)
    failures = 3
    await tap(hass, "NUDGE_DONE::w")
    assert len(tries) == 3 and eng.reminders["w"]["state"] == "firing"  # back, and still nagging
    assert "Couldn't tick off \u201cWater plants\u201d" in world.shown[-1]["message"]
    tries.clear()
    failures = 1
    await tap(hass, "NUDGE_DONE::w")
    assert len(tries) == 2 and eng.reminders == {}
    assert "nudge-problem-complete" in world.cleared


async def test_one_item_list_says_done(hass, world):
    await setup(hass, world, [{"uid": "a", "summary": "Batteries at the gym"}])
    await move(hass, "Gym")
    assert world.shown[-1]["data"]["actions"][0] == {"action": "NUDGE_LIST_DONE::Gym", "title": "✅ Done"}
