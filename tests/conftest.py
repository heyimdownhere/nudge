"""Shared fixtures: a test Home Assistant with fake Google Tasks, zones, a person and a phone."""

from __future__ import annotations

from typing import Any

import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.setup import async_setup_component


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def fake_openstreetmap(monkeypatch):
    """Never reach the real OpenStreetMap in tests. Set .found to what a search returns."""
    from custom_components.nudge import places

    class Fake:
        found = None
        queries: list[str] = []

    fake = Fake()
    fake.queries = []

    async def find(hass, query, lat, lon, radius_km):
        fake.queries.append(query)
        if isinstance(fake.found, Exception):
            raise fake.found
        return fake.found

    monkeypatch.setattr(places, "async_find", find)
    return fake


class FakeWorld:
    """Fake task list + phone. items: list of {"uid", "summary"}; sent: notifications."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.updated: list[dict[str, Any]] = []
        # What Google has. None = same as items (HA's copy). Set it to model a task
        # Google has but HA hasn't fetched yet; a refresh copies it into items.
        self.google: list[dict[str, Any]] | None = None
        self.refreshes = 0
        self.added: list[str] = []  # todo.add_item calls (voice)
        # Other to-do lists (local HA lists): entity_id -> items. Add a state for each too.
        self.lists: dict[str, list[dict[str, Any]]] = {}

    def items_of(self, entity_id: str) -> list[dict[str, Any]]:
        return self.items if entity_id == "todo.my_tasks" else self.lists.setdefault(entity_id, [])

    @property
    def shown(self) -> list[dict[str, Any]]:
        """Real notifications (not clear_notification commands)."""
        return [n for n in self.sent if n.get("message") != "clear_notification"]

    @property
    def cleared(self) -> list[str]:
        return [n["data"]["tag"] for n in self.sent if n.get("message") == "clear_notification"]


@pytest.fixture
async def world(hass: HomeAssistant) -> FakeWorld:
    w = FakeWorld()
    await async_setup_component(hass, "todo", {})

    def target(call: ServiceCall) -> str:
        ids = call.data.get("entity_id", ["todo.my_tasks"])
        return ids[0] if isinstance(ids, list) else ids

    async def get_items(call: ServiceCall):
        e = target(call)
        return {e: {"items": [dict(i, status="needs_action") for i in w.items_of(e)]}}

    async def update_item(call: ServiceCall):
        w.updated.append(dict(call.data))
        items = w.items_of(target(call))
        if call.data.get("status") == "completed":
            items[:] = [i for i in items if i["uid"] != call.data["item"]]
        if "rename" in call.data:
            for i in items:
                if i["uid"] == call.data["item"]:
                    i["summary"] = call.data["rename"]

    async def update_entity(call: ServiceCall):
        w.refreshes += 1
        if w.google is not None:
            w.items = [dict(i) for i in w.google]

    async def add_item(call: ServiceCall):
        w.added.append(call.data["item"])
        w.items.append({"uid": f"new{len(w.added)}", "summary": call.data["item"]})

    async def notify(call: ServiceCall):
        w.sent.append(dict(call.data))

    # Replace the real todo services with fakes standing in for Google Tasks.
    hass.services.async_register("todo", "get_items", get_items, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("todo", "update_item", update_item)
    hass.services.async_register("todo", "add_item", add_item)
    hass.services.async_register("homeassistant", "update_entity", update_entity)
    hass.services.async_register("notify", "mobile_app_s25ultra", notify)
    hass.services.async_register("notify", "mobile_app_galaxy_watch7", notify)

    hass.states.async_set("todo.my_tasks", "0", {"friendly_name": "My Tasks"})
    hass.states.async_set("zone.home", "1", {"friendly_name": "Home"})
    hass.states.async_set("zone.gym", "0", {"friendly_name": "Gym"})
    hass.states.async_set("zone.train_central", "0", {"friendly_name": "Train - Central"})
    hass.states.async_set(
        "person.sam",
        "not_home",
        {"friendly_name": "Sam", "device_trackers": ["device_tracker.galaxy_watch7", "device_tracker.s25ultra"]},
    )
    return w
