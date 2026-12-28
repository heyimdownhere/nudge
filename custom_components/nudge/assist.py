"""Voice through Home Assistant's own assistant (Assist).

Nudge registers a few sentence triggers. Home Assistant matches them locally, before its own
intents (without them "add X to my Costco list" ends in "no device called Costco"):

  "Add batteries to my Costco list"           -> task "Batteries at Costco"
  "Remind me to call Mike when I get to work" -> task "Call Mike when I get to work"
  "Add a boss to my moonbase list"           -> task "Add a boss in moonbase" (a project)
  "What's on my Costco list?"                 -> reads out what's still open there

The tasks go into the list Nudge watches, so the rest of Nudge treats them like any other.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant

from .parser import canonical_place, capitalize, days_label, join_words, match_zones, place_name, time_label

if TYPE_CHECKING:
    from .engine import NudgeEngine

_LOGGER = logging.getLogger(__name__)

ADD = [
    "add {item} to [my|the] {place} list",
    "add {item} to [my|the] {place} shopping list",
    "put {item} on [my|the] {place} list",
    "put {item} on [my|the] {place} shopping list",
    "add {item} to [my|the] {place} project",
]
REMIND = ["remind me to {task}", "nudge me to {task}"]
READ = [
    "what's on [my|the] {place} list",
    "what is on [my|the] {place} list",
    "read [me] [my|the] {place} list",
    "what's in [my|the] {place} project",
    "what do I need [to get|to do] at {place}",
]


def _task(said: str) -> str:
    return capitalize(said.strip().rstrip(".!?"))


def _lower(text: str) -> str:
    """Only the first letter: the middle of a sentence."""
    return text[:1].lower() + text[1:]


class NudgeAssist:
    def __init__(self, engine: NudgeEngine) -> None:
        self.engine = engine
        self.hass: HomeAssistant = engine.hass

    async def _add_task(self, title: str) -> None:
        await self.hass.services.async_call(
            "todo", "add_item", {"item": title}, target={"entity_id": self.engine.todo}, blocking=True
        )
        self.hass.async_create_task(self.engine.async_refresh())

    def _label(self, said: str) -> str | None:
        """The project or category a list name means, unless there's a zone of that name."""
        if match_zones(canonical_place(said), self.engine._zones()):
            return None
        found = self.engine.find_label(said)
        return found[1] if found else None

    async def on_add(self, user_input: Any, result: Any) -> str:
        item = _task(_slot(result, "item"))
        place = _slot(result, "place").rstrip(".!?")
        if not item or not place:
            return "Sorry, I didn't catch that. Try: add batteries to my Costco list."
        label = self._label(place)
        title = f"{item} in {label}" if label else f"{item} at {place_name(place)}"
        await self._add_task(title)
        self.engine.claude.record(event="voice", said=getattr(user_input, "text", ""), added=title)
        return f"Added {_lower(item)} to your {label or place_name(place)} list."

    async def on_remind(self, user_input: Any, result: Any) -> str | None:
        task = _task(_slot(result, "task"))
        reading = self.engine.read_title(task)
        reminder, item = reading.reminder, reading.list_item
        if reminder is None and item is None and reading.label is None:
            return (
                "I didn't hear a place or a project. Try: remind me to buy milk when I get home, "
                "or add milk to my Costco list."
            )
        await self._add_task(task)
        self.engine.claude.record(event="voice", said=getattr(user_input, "text", ""), added=task)
        if reminder is None:  # "remind me to get batteries at Costco": a list item
            if item is None:  # "remind me to add a boss in moonbase": a project
                return f"OK, in {reading.label.name}: {_lower(reading.label.text)}."
            return f"Added {_lower(item.text)} to your {place_name(item.place)} list."
        what = _lower(reminder.text)
        home = reminder.place == "home"
        place = place_name(reminder.place)
        if reminder.event == "leave":
            where = "leave home" if home else f"leave {place}"
        else:
            where = "get home" if home else f"get to {place}"
        on = f" on {days_label(reminder.days)}" if reminder.days else ""
        time = f" {t}" if (t := time_label(reminder.after, reminder.before)) else ""
        return f"OK, I'll remind you to {what} when you {where}{on}{time}."

    async def on_read(self, user_input: Any, result: Any) -> str:
        said = _slot(result, "place")
        if label := self._label(said):
            tasks = await self.engine.async_label_tasks(label)
            if not tasks:
                return f"Nothing open in {label}."
            return f"In {label}: {join_words([_lower(t) for t in tasks])}."
        place = canonical_place(said)
        items = [r["text"] for r in self.engine.reminders.values() if r.get("kind") == "list" and r["place"] == place]
        name = "home" if place == "home" else place_name(place)
        if not items:
            return f"Your {name} list is empty."
        return f"On your {name} list: {join_words([_lower(i) for i in items])}."


def _slot(result: Any, name: str) -> str:
    entity = getattr(result, "entities", {}).get(name)
    if entity is None:
        return ""
    value = entity.value if isinstance(entity.value, str) else entity.text
    return (value or entity.text or "").strip()


def async_register(hass: HomeAssistant, engine: NudgeEngine) -> CALLBACK_TYPE | None:
    """Teach Assist Nudge's sentences. Returns an undo, or None if Assist isn't available."""
    try:
        from homeassistant.components.conversation.agent_manager import get_agent_manager

        manager = get_agent_manager(hass)
    except Exception:  # conversation not loaded, or its internals moved
        engine.problems.report(
            "voice", "Home Assistant's Assist isn't available, so Nudge's voice sentences are off", notify=True
        )
        return None
    assist = NudgeAssist(engine)
    undo = [
        manager.register_trigger(ADD, assist.on_add),
        manager.register_trigger(REMIND, assist.on_remind),
        manager.register_trigger(READ, assist.on_read),
    ]

    def unregister() -> None:
        for u in undo:
            u()

    return unregister
