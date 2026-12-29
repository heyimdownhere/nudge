"""What Nudge writes to disk: every change, and nothing when nothing changed."""

from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from nudge_common import engine, later, move, reload, setup

ITEMS = [{"uid": "m", "summary": "Buy milk when I get home"}, {"uid": "p", "summary": "Call mum"}]


@pytest.fixture
def writes(monkeypatch) -> list[str]:
    """The keys of the stores asked to write, as it happens."""
    keys: list[str] = []
    delay_save = Store.async_delay_save

    def spy(self, *args, **kwargs):
        keys.append(self.key)
        return delay_save(self, *args, **kwargs)

    monkeypatch.setattr(Store, "async_delay_save", spy)
    return keys


async def test_syncs_without_a_change_write_nothing(hass: HomeAssistant, world, writes, freezer, hass_storage):
    entry = await setup(hass, world, ITEMS)
    await later(hass, freezer, 0.1)
    assert hass_storage[f"nudge.{entry.entry_id}"]["data"]["m"]["text"] == "Buy milk"
    writes.clear()
    for _ in range(3):
        await engine(hass, entry).async_sync()
        await later(hass, freezer, 0.5)
    assert writes == []


async def test_every_change_is_written(hass: HomeAssistant, world, writes, freezer, hass_storage):
    entry = await setup(hass, world, ITEMS)
    eng = engine(hass, entry)
    stored = lambda key="": hass_storage[f"nudge.{entry.entry_id}{key}"]["data"]  # noqa: E731
    await later(hass, freezer, 0.1)

    world.items.append({"uid": "t", "summary": "Tea at the gym"})  # a new task
    await eng.async_sync()
    await later(hass, freezer, 0.1)
    assert "t" in stored()

    await move(hass, "home")  # it goes off
    await later(hass, freezer, 0.1)
    assert stored()["m"]["state"] == "firing"

    eng.reminders["t"]["priority"] = "high"  # changed in place, without a save: the next sync has it
    await eng.async_sync()
    await later(hass, freezer, 0.1)
    assert stored()["t"]["priority"] == "high"

    eng.claude.cache["p"] = {"summary": "Call mum", "answer": None, "prompt": 3}
    world.items = [i for i in world.items if i["uid"] == "t"]  # two tasks gone
    await eng.async_sync()
    await later(hass, freezer, 0.1)
    assert set(stored()) == {"t"} and stored(".claude")["cache"] == {}


async def test_change_just_before_a_restart_is_kept(hass: HomeAssistant, world):
    entry = await setup(hass, world, ITEMS)
    await move(hass, "home")
    await reload(hass, entry)  # right away: the delayed write hasn't happened yet
    assert engine(hass, entry).reminders["m"]["state"] == "firing"
