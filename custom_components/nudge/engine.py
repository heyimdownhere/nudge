"""The reminder engine: sync tasks, watch zones, nag until done."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_DONE,
    ACTION_SNOOZE,
    CONF_ALREADY_THERE,
    CONF_NOTIFY,
    CONF_PERSON,
    CONF_SNOOZE,
    CONF_TODO,
    DEFAULT_SNOOZE,
    DOMAIN,
    PRIORITY,
    RESYNC,
    TICK,
)
from .logic import ALREADY_THERE_NOW, fires_when_added, moved, repeat_minutes
from .parser import match_zones, parse

_LOGGER = logging.getLogger(__name__)

WAITING = "waiting"  # waiting to arrive at / leave the place
FIRING = "firing"  # triggered; nagging until done


class NudgeEngine:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.todo: str = entry.data[CONF_TODO]
        self.person: str = entry.data[CONF_PERSON]
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.reminders: dict[str, dict[str, Any]] = {}
        self._unsubs: list = []
        self._last_sync: datetime | None = None

    # -- lifecycle -------------------------------------------------------

    async def async_start(self) -> None:
        self.reminders = (await self._store.async_load()) or {}
        self._unsubs = [
            async_track_state_change_event(self.hass, [self.todo], self._on_todo_change),
            async_track_state_change_event(self.hass, [self.person], self._on_person_change),
            async_track_time_interval(self.hass, self._on_tick, TICK),
            self.hass.bus.async_listen("mobile_app_notification_action", self._on_action),
        ]
        self.hass.async_create_task(self.async_sync())

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        await self._store.async_save(self.reminders)  # don't lose a pending save

    # Options are read live, so changes apply without a restart.

    @property
    def notify(self) -> str:
        return self.entry.options.get(CONF_NOTIFY, self.entry.data[CONF_NOTIFY])

    @property
    def snooze(self) -> int:
        return int(self.entry.options.get(CONF_SNOOZE, DEFAULT_SNOOZE))

    @property
    def already_there(self) -> str:
        return self.entry.options.get(CONF_ALREADY_THERE, ALREADY_THERE_NOW)

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self.reminders, 1)

    # -- task list -------------------------------------------------------

    async def async_sync(self) -> None:
        """Pick up new location tasks; drop ones completed elsewhere."""
        self._last_sync = dt_util.utcnow()
        try:
            resp = await self.hass.services.async_call(
                "todo",
                "get_items",
                {"status": ["needs_action"]},
                target={"entity_id": self.todo},
                blocking=True,
                return_response=True,
            )
        except Exception:  # list unavailable, e.g. Google offline
            _LOGGER.debug("Could not read %s", self.todo, exc_info=True)
            return
        items = (resp or {}).get(self.todo, {}).get("items", [])
        open_uids = {item["uid"] for item in items}

        for item in items:
            known = self.reminders.get(item["uid"])
            if known is not None:
                if not known["zones"]:  # the zone may have been added since
                    known["zones"] = match_zones(known["place"], self._zones())
                    self._check_already_there(item["uid"])
                continue
            parsed = parse(item["summary"])
            if parsed is None:
                continue  # not a location reminder: Google handles it
            zones = match_zones(parsed.place, self._zones())
            self.reminders[item["uid"]] = {
                "text": parsed.text,
                "place": parsed.place,
                "event": parsed.event,
                "priority": parsed.priority,
                "zones": zones,
                "state": WAITING,
                "next_at": None,
                "count": 0,
            }
            if not zones:
                await self._send_no_zone(item["uid"], parsed.place)
            else:
                self._check_already_there(item["uid"])

        for uid in [u for u in self.reminders if u not in open_uids]:
            await self._clear(uid)
            del self.reminders[uid]
        self._save()

    @callback
    def _on_todo_change(self, event: Event) -> None:
        self.hass.async_create_task(self.async_sync())

    def _check_already_there(self, uid: str) -> None:
        """A new "when I get home" said while home: remind now (by default)."""
        rem = self.reminders[uid]
        person = self.hass.states.get(self.person)
        current = person.state if person else None
        if rem["state"] == WAITING and rem["zones"] and fires_when_added(
            rem["event"], current, self._inside(rem), self.already_there
        ):
            rem["state"] = FIRING
            rem["here"] = True
            self.hass.async_create_task(self._fire(uid))

    def _inside(self, rem: dict[str, Any]) -> set[str]:
        return {self._zone_state(z) for z in rem["zones"]}

    def _zones(self) -> dict[str, str]:
        return {s.entity_id: s.name for s in self.hass.states.async_all("zone")}

    def _zone_state(self, zone_id: str) -> str:
        """The person state that means "in this zone"."""
        if zone_id == "zone.home":
            return "home"
        state = self.hass.states.get(zone_id)
        return state.name if state else ""

    # -- triggers --------------------------------------------------------

    @callback
    def _on_person_change(self, event: Event) -> None:
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if old is None or new is None or old.state == new.state:
            return
        for uid, rem in self.reminders.items():
            if rem["state"] != WAITING or not rem["zones"]:
                continue
            if moved(rem["event"], old.state, new.state, self._inside(rem)):
                rem["state"] = FIRING
                self.hass.async_create_task(self._fire(uid))
        self._save()

    @callback
    def _on_tick(self, now: datetime) -> None:
        for uid, rem in self.reminders.items():
            if rem["state"] == FIRING and rem["next_at"] and dt_util.parse_datetime(rem["next_at"]) <= now:
                self.hass.async_create_task(self._fire(uid))
        # The Google Tasks list only changes state when its open count does,
        # so also re-read it now and then (catches edits and renames).
        if self._last_sync is None or now - self._last_sync >= RESYNC:
            self.hass.async_create_task(self.async_sync())

    @callback
    def _on_action(self, event: Event) -> None:
        action: str = event.data.get("action", "")
        if action.startswith(ACTION_DONE):
            self.hass.async_create_task(self.async_done(action.removeprefix(ACTION_DONE)))
        elif action.startswith(ACTION_SNOOZE):
            rem = self.reminders.get(action.removeprefix(ACTION_SNOOZE))
            if rem:
                rem["next_at"] = (dt_util.utcnow() + timedelta(minutes=self.snooze)).isoformat()
                self._save()

    async def async_done(self, uid: str) -> None:
        if uid not in self.reminders:
            return
        await self._clear(uid)
        del self.reminders[uid]
        self._save()
        await self.hass.services.async_call(
            "todo",
            "update_item",
            {"item": uid, "status": "completed"},
            target={"entity_id": self.todo},
            blocking=False,
        )

    # -- notifications ---------------------------------------------------

    async def _fire(self, uid: str) -> None:
        rem = self.reminders.get(uid)
        if not rem:
            return
        cfg = PRIORITY[rem["priority"]]
        rem["count"] += 1
        repeat = repeat_minutes(rem["priority"], {p: c["repeat"] for p, c in PRIORITY.items()}, self.entry.options)
        rem["next_at"] = (dt_util.utcnow() + timedelta(minutes=repeat)).isoformat() if repeat else None
        self._save()

        if rem.get("here"):  # added while already there
            where = "At"
        else:
            where = "Arrived at" if rem["event"] == "arrive" else "Leaving"
        place = "home" if rem["place"] == "home" else rem["place"].title()
        data: dict[str, Any] = {
            "tag": f"nudge-{uid}",
            "channel": cfg["channel"],
            "importance": cfg["importance"],
            "vibrationPattern": cfg["vibration"],
            "ttl": 0,
            "priority": "high",
            "notification_icon": "mdi:map-marker-alert",
            "actions": [
                {"action": f"{ACTION_DONE}{uid}", "title": "✅ Done"},
                {"action": f"{ACTION_SNOOZE}{uid}", "title": f"⏰ {self.snooze} min"},
            ],
        }
        if rem["priority"] == "urgent":
            data["sticky"] = True
        title = f"📍 {where} {place}" + (f" · reminder {rem['count']}" if rem["count"] > 1 else "")
        await self._notify({"title": title, "message": rem["text"], "data": data})

    async def _send_no_zone(self, uid: str, place: str) -> None:
        await self._notify(
            {
                "title": "Nudge: unknown place",
                "message": f"No zone matches \"{place}\". Add a zone with \"{place}\" in its name "
                "and this reminder will start working.",
                "data": {"tag": f"nudge-{uid}", "channel": PRIORITY["normal"]["channel"]},
            }
        )

    async def _clear(self, uid: str) -> None:
        await self._notify({"message": "clear_notification", "data": {"tag": f"nudge-{uid}"}})

    async def _notify(self, payload: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call("notify", self.notify, payload, blocking=False)
        except Exception:
            _LOGGER.warning("Could not notify via %s", self.notify, exc_info=True)
