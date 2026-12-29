"""The quick-add dashboard card: nudge.add, what it answers, and how the card gets loaded."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeassistant.components import frontend, panel_custom
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util.yaml import load_yaml

from custom_components.nudge import panel
from custom_components.nudge.const import DOMAIN

from nudge_common import sensor, start


async def add(hass: HomeAssistant, text: str, **data) -> dict:
    answer = await hass.services.async_call(DOMAIN, "add", {"text": text, **data}, blocking=True, return_response=True)
    await hass.async_block_till_done()
    return answer


@pytest.mark.parametrize(
    ("typed", "title", "kind", "text", "understood"),
    [
        ("buy milk when I get home", "buy milk when I get home", "reminder", "Buy milk", "Reminds you when you get home"),
        (
            "Lock up when I leave home on weekdays after 6 pm", "Lock up when I leave home on weekdays after 6 pm",
            "reminder", "Lock up", "Reminds you when you leave home on weekdays after 6 PM",
        ),
        ("Remind me to stretch when I get to the gym!!", "Stretch when I get to the gym!!", "reminder", "Stretch", "Reminds you when you get to Gym"),
        ("Add tea to my gym list", "Tea at Gym", "list", "Tea", "On your Gym list"),
        ("add the red towels to the gym shopping list.", "The red towels at Gym", "list", "The red towels", "On your Gym list"),
        ("Batteries at the gym", "Batteries at the gym", "list", "Batteries", "On your Gym list"),
        ("Put milk on my shopping list", "Milk in Shopping", "label", "Milk", "In Shopping"),
        ("Add stamps to my to-do list", "Stamps", "todo", "Stamps", "A to-do without a place, so no reminder"),
        ("call mom after 6 pm", "call mom after 6 pm", "todo", "call mom after 6 pm", "A to-do without a place, so no reminder"),
    ],
)
async def test_typed_sentence(hass, world, typed, title, kind, text, understood):
    await start(hass, world, [])
    answer = await add(hass, typed)
    assert world.added == [title] == [answer["title"]]
    assert (answer["kind"], answer["text"], answer["understood"]) == (kind, text, understood)
    assert not answer["needs_place"]
    # What the card says is what Nudge then does with the task.
    tracked = [(r["kind"], r["text"], r["place"]) for r in sensor(hass)["reminders"]]
    assert tracked == ([(kind, text, answer["place"])] if kind in ("reminder", "list") else [])


async def test_place_without_a_zone(hass, world):
    await start(hass, world, [])
    answer = await add(hass, "Add batteries to my Costco list")
    assert world.added == ["Batteries at Costco"] and answer["needs_place"]
    assert answer["understood"] == "On your Costco list. Not on the map yet"
    assert sensor(hass)["reminders"][0]["status"] == "no zone"


async def test_priority(hass, world):
    await start(hass, world, [])
    assert (await add(hass, "Urgent: call the vet when I get home"))["priority"] == "urgent"


async def test_works_without_asking_for_an_answer(hass, world):
    await start(hass, world, [])
    await hass.services.async_call(DOMAIN, "add", {"text": "Tea at the gym"}, blocking=True)
    assert world.added == ["Tea at the gym"]


async def test_nothing_added_is_an_error(hass, world):
    await start(hass, world, [])
    with pytest.raises(ServiceValidationError, match="Type what to add"):
        await add(hass, "   ")
    with pytest.raises(ServiceValidationError, match="main task list"):
        await add(hass, "Tea", list="todo.other")
    # Home Assistant skips an unavailable list without an error: the card has to say it.
    hass.states.async_set("todo.my_tasks", "unavailable", {"friendly_name": "My Tasks"})
    with pytest.raises(ServiceValidationError, match="My Tasks isn't available"):
        await add(hass, "Tea")
    assert world.added == []


async def test_failure_of_the_list_reaches_the_card(hass, world):
    await start(hass, world, [])

    async def fail(call):
        raise HomeAssistantError("Google said no")

    hass.services.async_register("todo", "add_item", fail)
    with pytest.raises(HomeAssistantError, match="Google said no"):
        await add(hass, "Tea at the gym", list="todo.my_tasks")


async def test_not_set_up(hass, world):
    await start(hass, world, [])
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    with pytest.raises(ServiceValidationError, match="isn't set up"):
        await add(hass, "Tea")


def test_described_like_the_other_services():
    folder = Path(panel.__file__).parent
    fields = set(load_yaml(str(folder / "services.yaml"))["add"]["fields"])
    assert fields == set(json.loads((folder / "strings.json").read_text())["services"]["add"]["fields"]) == {"text", "list"}


async def test_card_is_loaded_on_every_page_once(hass, world, monkeypatch):
    """No dashboard resource to add by hand. Stays when Nudge stops, so the card can say so."""
    paths, urls = [], []

    async def register_paths(configs):
        paths.extend(configs)

    async def register_panel(hass, **kwargs):
        hass.data.setdefault(frontend.DATA_PANELS, {})[kwargs["frontend_url_path"]] = None

    monkeypatch.setattr(hass, "http", SimpleNamespace(async_register_static_paths=register_paths), raising=False)
    monkeypatch.setattr(panel_custom, "async_register_panel", register_panel)
    monkeypatch.setattr(frontend, "add_extra_js_url", lambda hass, url: urls.append(url))
    hass.config.components.add("frontend")
    await panel.async_register(hass, "1.2.3")
    panel.async_unregister(hass)
    await panel.async_register(hass, "1.2.3")
    assert urls == ["/nudge_static/nudge-quick-add-card.js?v=1.2.3"]
    assert (Path(paths[0].path) / "nudge-quick-add-card.js").is_file() and len(paths) == 1
