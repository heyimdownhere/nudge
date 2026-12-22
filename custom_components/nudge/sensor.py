"""A sensor with the open reminders, for dashboards: state = how many, attribute = the list."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .engine import NudgeEngine
from .labels import CATEGORY, PROJECT
from .parser import days_label, time_label


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([NudgeRemindersSensor(hass.data[DOMAIN][entry.entry_id], entry)])


class NudgeRemindersSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "reminders"
    _attr_icon = "mdi:map-marker-alert"
    _attr_native_unit_of_measurement = "reminders"
    _attr_should_poll = False

    def __init__(self, engine: NudgeEngine, entry: ConfigEntry) -> None:
        self._engine = engine
        self._attr_unique_id = f"{entry.entry_id}_reminders"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Nudge",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._engine.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> int:
        return len(self._engine.reminders)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = []
        for uid, rem in self._engine.reminders.items():
            items.append(
                {
                    "uid": uid,
                    "text": rem["text"],
                    "place": rem["place"],
                    "when": rem["event"],  # arrive / leave
                    "days": days_label(rem.get("days")) or None,  # "weekdays", "Mondays and Fridays"; None = any day
                    "time": time_label(rem.get("after"), rem.get("before")) or None,  # "after 6 PM"; None = any time
                    "opens_at": rem.get("opens_at"),  # you're there already: reminds then, if you still are
                    "priority": rem["priority"],
                    "status": (
                        "no zone" if not rem["zones"]
                        else "on list" if rem.get("kind") == "list"
                        else "reminding" if rem["state"] == "firing"
                        else "waiting"
                    ),
                    "kind": rem.get("kind", "reminder"),
                    "times_reminded": rem["count"],
                    "next_at": rem["next_at"],
                    "suggestion": rem.get("suggestion"),  # OpenStreetMap guess for a place with no zone
                    # the name the person's state shows there ("home", "Costco"); key of place_options
                    "zone": self._engine._zone_state(rem["zones"][0]) if rem["zones"] else None,
                    "list": rem.get("list", self._engine.todo),  # the to-do list it lives in
                    "on_zone_list": bool(rem.get("list_zone")),  # on a list named after its zone
                }
            )
        # Reminding first, then the rest by text
        items.sort(key=lambda i: (i["status"] != "reminding", i["text"].lower()))
        claude = self._engine.claude
        recent = [
            {k: e.get(k) for k in ("at", "event", "summary", "reminder", "error", "cost_usd") if e.get(k) is not None}
            for e in claude.log[-10:]
        ]
        return {
            "reminders": items,
            "todo_entity": self._engine.todo,
            "todo_lists": self._engine.lists,  # every list read (the screen loads plain to-dos from these)
            # what the Nudge screen offers and shows: name -> what else it's called; uid -> its labels
            "projects": self._engine.labels[PROJECT].also_called(),
            "categories": self._engine.labels[CATEGORY].also_called(),
            "task_labels": self._engine.task_labels(),
            "snooze_minutes": int(self._engine.snooze.total_seconds() // 60),
            "zone_radius_m": self._engine.zone_radius,
            "place_options": self._engine.place_options(),  # zone -> {"delay": min, "daily": bool, "times": ["HH:MM"]}
            "reminding": sum(i["status"] == "reminding" for i in items),
            "claude_fallback": "on" if claude.enabled else "off",
            "claude_calls_today": claude.today.get("calls", 0) if claude.today.get("date") else 0,
            "claude_cost_today_usd": claude.today.get("cost_usd", 0.0),
            "recent_rule_misses": recent,
            "problems": [
                {k: e.get(k) for k in ("at", "event", "kind", "message") if e.get(k) is not None}
                for e in claude.log
                if e["event"] in ("problem", "problem_resolved")
            ][-5:],
        }
