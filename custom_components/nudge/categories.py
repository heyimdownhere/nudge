"""Categories for to-dos ("Errands", "Chores", ...), picked on the Nudge screen.

Google Tasks and Home Assistant's lists have no field for them, so Nudge keeps them in
its own store (nudge.<entry>.categories), keyed by the task's uid (a rename keeps it).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

DEFAULT_NAMES = ["Errands", "Chores", "Calls", "Shopping", "Work"]
MAX_NAME = 30


class Categories:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.categories")
        self.names: list[str] = list(DEFAULT_NAMES)  # in the order they're offered
        self.items: dict[str, str] = {}  # task uid -> category name

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.names = data.get("names", list(DEFAULT_NAMES))
        self.items = data.get("items", {})

    def _data(self) -> dict[str, Any]:
        return {"names": self.names, "items": self.items}

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def set(self, uid: str, name: str | None) -> str | None:
        """Give a task a category (a new name is added to the choices); None/"" clears it."""
        name = " ".join((name or "").split())[:MAX_NAME]
        if not name:
            self.items.pop(uid, None)
        else:
            known = next((n for n in self.names if n.lower() == name.lower()), None)
            if known is None:
                self.names.append(name)
                known = name
            self.items[uid] = known
        self._save()
        return name or None

    def forget(self, open_uids: Iterable[str]) -> None:
        """Drop the categories of tasks that are gone (completed or deleted)."""
        keep = set(open_uids)
        gone = [uid for uid in self.items if uid not in keep]
        for uid in gone:
            del self.items[uid]
        if gone:
            self._save()
