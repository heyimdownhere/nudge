"""Labels for tasks: projects ("Moonbase") and categories ("Errands").

Google Tasks and Home Assistant's lists have no field for them, so Nudge keeps them in its
own stores (nudge.<entry>.projects and nudge.<entry>.categories). A task gets a label by
saying it ("Add a boss in moonbase", matched by label_match.py on every read, so a new
"also called" name applies to tasks already there) or by picking one on the Nudge screen.
A pick is kept by the task's uid and wins over what the title says.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

PROJECT = "project"
CATEGORY = "category"
DEFAULT_CATEGORIES = ("Errands", "Chores", "Calls", "Shopping", "Work")
MAX_NAME = 40
MAX_ALIASES = 20


def _clean(name: str | None) -> str:
    return " ".join((name or "").split())[:MAX_NAME]


class Labels:
    """One kind of label: the names, what else each is called, and which tasks were given one."""

    def __init__(self, hass: HomeAssistant, entry_id: str, store_key: str, defaults: Iterable[str] = ()) -> None:
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.{store_key}")
        self.names: list[str] = list(defaults)  # in the order they're offered
        self.aliases: dict[str, list[str]] = {}  # name -> what else it's called ("moon crew")
        self.items: dict[str, str] = {}  # task uid -> name picked by hand; "" = picked "none"

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.names = data.get("names", self.names)
        self.aliases = data.get("aliases", {})
        self.items = data.get("items", {})

    def _data(self) -> dict[str, Any]:
        return {"names": self.names, "aliases": self.aliases, "items": self.items}

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def known(self, name: str) -> str | None:
        """The label with this exact name (any capitals), as it is written."""
        return next((n for n in self.names if n.lower() == name.lower()), None)

    def also_called(self) -> dict[str, list[str]]:
        """name -> what else it's called, in the order they're offered."""
        return {n: list(self.aliases.get(n, [])) for n in self.names}

    def spoken_names(self) -> dict[str, list[str]]:
        """name -> everything it can be called."""
        return {n: [n, *also] for n, also in self.also_called().items()}

    def save_label(self, name: str, aliases: Iterable[str] | None = None) -> str:
        """Add a label, or change what else it's called (None: leave that alone)."""
        name = _clean(name)
        if not name:
            raise ValueError("A label needs a name")
        label = self.known(name)
        if label is None:
            self.names.append(name)
            label = name
        if aliases is not None:
            unique = {a.lower(): a for a in map(_clean, aliases) if a and a.lower() != label.lower()}
            self.aliases[label] = list(unique.values())[:MAX_ALIASES]
        self._save()
        return label

    def delete_label(self, name: str) -> str:
        label = self.known(_clean(name))
        if label is None:
            raise ValueError(f"There's no label called {name}")
        self.names.remove(label)
        self.aliases.pop(label, None)
        self.items = {uid: n for uid, n in self.items.items() if n != label}
        self._save()
        return label

    def pick(self, uid: str, name: str | None) -> str | None:
        """Give a task a label by hand (a new name is added to the choices); None/"" = none."""
        name = _clean(name)
        self.items[uid] = self.save_label(name) if name else ""
        self._save()
        return self.items[uid] or None

    def of(self, uid: str, said: str | None) -> str | None:
        """A task's label: the one picked by hand, else the one its title says."""
        return (self.items[uid] or None) if uid in self.items else said

    def forget(self, open_uids: Iterable[str]) -> None:
        """Drop the picks for tasks that are gone (completed or deleted)."""
        keep = set(open_uids)
        gone = [uid for uid in self.items if uid not in keep]
        for uid in gone:
            del self.items[uid]
        if gone:
            self._save()
