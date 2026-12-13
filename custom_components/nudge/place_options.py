"""When a zone's to-do list shows: right on arrival, or after some minutes there, and
whether at most once a day. Plus the visit in progress, so a restart doesn't lose it.

Kept in its own store (nudge.<entry>.places) next to the reminders. Zones are keyed by
the name the person's state shows there ("home", "Costco"), case-insensitively.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

# Home and work are places you stay: show their list once you've settled in, and home's
# only once a day (in and out of the house shouldn't repeat it). Shops: right away.
DEFAULTS: dict[str, dict[str, Any]] = {
    "home": {"delay": 20, "daily": True},
    "work": {"delay": 20, "daily": False},
}
FALLBACK = {"delay": 0, "daily": False}
MAX_DELAY = 720  # minutes


def key(zone_name: str) -> str:
    return zone_name.strip().lower()


class PlaceOptions:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.places")
        self.settings: dict[str, dict[str, Any]] = {}  # zone key -> {"delay", "daily"} set by the user
        # zone key -> {"due": iso or None, "later": bool}: the visit in progress (one at a time)
        self.visits: dict[str, dict[str, Any]] = {}
        self.posted: dict[str, str] = {}  # zone key -> local date the list last showed

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.settings = data.get("settings", {})
        self.visits = data.get("visits", {})
        self.posted = data.get("posted", {})

    def _data(self) -> dict[str, Any]:
        return {"settings": self.settings, "visits": self.visits, "posted": self.posted}

    def save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def get(self, zone_name: str) -> dict[str, Any]:
        """{"delay": minutes, "daily": bool} for a zone: the user's choice, else the default."""
        k = key(zone_name)
        return {**DEFAULTS.get(k, FALLBACK), **self.settings.get(k, {})}

    def set(self, zone_name: str, delay: int | None = None, daily: bool | None = None) -> dict[str, Any]:
        current = self.get(zone_name)
        if delay is not None:
            current["delay"] = max(0, min(MAX_DELAY, int(delay)))
        if daily is not None:
            current["daily"] = bool(daily)
        self.settings[key(zone_name)] = current
        self.save()
        return current

    def shown_today(self, zone_name: str, today: date) -> bool:
        return self.posted.get(key(zone_name)) == today.isoformat()

    def mark_shown(self, zone_name: str, today: date) -> None:
        self.posted[key(zone_name)] = today.isoformat()
        self.save()
