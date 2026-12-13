"""When a zone's to-do list shows: right on arrival, or after some minutes there, and
whether at most once a day, and set times of day when it shows again while you are
there (e.g. 10:00 and 14:00). Plus the visit in progress, so a restart doesn't lose it.

Kept in its own store (nudge.<entry>.places) next to the reminders. Zones are keyed by
the name the person's state shows there ("home", "Costco"), case-insensitively.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

# Home and work are places you stay: show their list once you've settled in, and home's
# only once a day (in and out of the house shouldn't repeat it). Shops: right away.
DEFAULTS: dict[str, dict[str, Any]] = {
    "home": {"delay": 20, "daily": True, "times": []},
    "work": {"delay": 20, "daily": False, "times": []},
}
FALLBACK = {"delay": 0, "daily": False, "times": []}
MAX_DELAY = 720  # minutes
MAX_TIMES = 6  # set times per zone
# A set time missed by up to this much (HA was restarting) still shows; older ones are skipped.
SLOT_GRACE = timedelta(minutes=30)


def key(zone_name: str) -> str:
    return zone_name.strip().lower()


class PlaceOptions:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.places")
        self.settings: dict[str, dict[str, Any]] = {}  # zone key -> {"delay", "daily"} set by the user
        # zone key -> {"due": iso or None, "later": bool}: the visit in progress (one at a time)
        self.visits: dict[str, dict[str, Any]] = {}
        self.posted: dict[str, str] = {}  # zone key -> local date the list last showed
        # zone key -> the last set time handled ("2026-12-13T10:00", local): each time shows once
        self.slots: dict[str, str] = {}

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.settings = data.get("settings", {})
        self.visits = data.get("visits", {})
        self.posted = data.get("posted", {})
        self.slots = data.get("slots", {})

    def _data(self) -> dict[str, Any]:
        return {"settings": self.settings, "visits": self.visits, "posted": self.posted, "slots": self.slots}

    def save(self) -> None:
        self._store.async_delay_save(self._data, 1)

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def get(self, zone_name: str) -> dict[str, Any]:
        """{"delay": minutes, "daily": bool, "times": ["HH:MM", ...]} for a zone: the user's choice, else the default."""
        k = key(zone_name)
        return {**DEFAULTS.get(k, FALLBACK), **self.settings.get(k, {})}

    def set(
        self, zone_name: str, delay: int | None = None, daily: bool | None = None, times: list[str] | None = None
    ) -> dict[str, Any]:
        current = self.get(zone_name)
        if delay is not None:
            current["delay"] = max(0, min(MAX_DELAY, int(delay)))
        if daily is not None:
            current["daily"] = bool(daily)
        if times is not None:
            current["times"] = sorted(set(times))[:MAX_TIMES]  # "HH:MM" sorts by time
        self.settings[key(zone_name)] = current
        self.save()
        return current

    def shown_today(self, zone_name: str, today: date) -> bool:
        return self.posted.get(key(zone_name)) == today.isoformat()

    def mark_shown(self, zone_name: str, today: date) -> None:
        self.posted[key(zone_name)] = today.isoformat()
        self.save()

    def slot_due(self, zone_name: str, now: datetime) -> str | None:
        """The zone's latest set time today that is due (now local) and not handled yet."""
        k, today = key(zone_name), now.date().isoformat()
        past = [t for t in self.get(zone_name)["times"] if t <= now.strftime("%H:%M")]
        if not past:
            return None
        slot = f"{today}T{past[-1]}"
        if self.slots.get(k) == slot:
            return None
        late = now - datetime.fromisoformat(slot).replace(tzinfo=now.tzinfo)
        return slot if late <= SLOT_GRACE else None

    def mark_slot(self, zone_name: str, now: datetime) -> None:
        """Count every set time up to now as handled (on arrival, a change, or after showing)."""
        past = [t for t in self.get(zone_name)["times"] if t <= now.strftime("%H:%M")]
        if past:
            self.slots[key(zone_name)] = f"{now.date().isoformat()}T{past[-1]}"
            self.save()
