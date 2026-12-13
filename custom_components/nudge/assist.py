"""Voice through Home Assistant's own assistant (Assist): no Gemini needed.

Nudge teaches Assist a few sentences, matched locally on the Home Assistant server
(no AI, so fast and exact), from the Companion app, a Wear OS watch or a Voice
speaker:

  "Add batteries to my Costco list"      -> task "Batteries at Costco" (a place to-do)
  "Remind me to call Mike when I get to work" -> task "Call Mike when I get to work"
  "What's on my Costco list?"            -> reads out what's still open there

Everything still goes into the Google Tasks list Nudge watches, so it shows up in
the Tasks app and the rest of Nudge (zones, "Where is ...?", ticking off) works as
for anything said to Gemini. Sentence triggers are the same mechanism as
automations' "sentence" trigger; they are matched before Home Assistant's own
intents, so "add X to my Costco list" no longer ends in "no device called Costco".
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant

from .parser import canonical_place, days_label, parse, parse_list_item

if TYPE_CHECKING:
    from .engine import NudgeEngine

_LOGGER = logging.getLogger(__name__)

ADD = [
    "add {item} to [my|the] {place} list",
    "add {item} to [my|the] {place} shopping list",
    "put {item} on [my|the] {place} list",
    "put {item} on [my|the] {place} shopping list",
]
REMIND = ["remind me to {task}", "nudge me to {task}"]
READ = [
    "what's on [my|the] {place} list",
    "what is on [my|the] {place} list",
    "read [me] [my|the] {place} list",
    "what do I need [to get|to do] at {place}",
]


def _cap(text: str) -> str:
    text = text.strip().rstrip(".!?")
    return text[:1].upper() + text[1:]


def _say_place(place: str) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in place.split())


def _join(words: list[str]) -> str:
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


class NudgeAssist:
    def __init__(self, engine: NudgeEngine) -> None:
        self.engine = engine
        self.hass: HomeAssistant = engine.hass

    async def _add_task(self, title: str) -> None:
        await self.hass.services.async_call(
            "todo", "add_item", {"item": title}, target={"entity_id": self.engine.todo}, blocking=True
        )
        self.hass.async_create_task(self.engine.async_refresh())

    async def on_add(self, user_input: Any, result: Any) -> str:
        item = _cap(_slot(result, "item"))
        place = _slot(result, "place").strip().rstrip(".!?")
        if not item or not place:
            return "Sorry, I didn't catch that. Try: add batteries to my Costco list."
        title = f"{item} at {_say_place(place)}"
        await self._add_task(title)
        self.engine.claude.record(event="voice", said=getattr(user_input, "text", ""), added=title)
        return f"Added {item[:1].lower() + item[1:]} to your {_say_place(place)} list."

    async def on_remind(self, user_input: Any, result: Any) -> str | None:
        task = _cap(_slot(result, "task"))
        reminder = parse(task)
        if reminder is None and parse_list_item(task) is None:
            return (
                "I didn't hear a place. Try: remind me to buy milk when I get home, "
                "or add milk to my Costco list."
            )
        await self._add_task(task)
        self.engine.claude.record(event="voice", said=getattr(user_input, "text", ""), added=task)
        if reminder is None:  # "remind me to get batteries at Costco": a list item
            item = parse_list_item(task)
            return f"Added {item.text[:1].lower() + item.text[1:]} to your {_say_place(item.place)} list."
        what = reminder.text[:1].lower() + reminder.text[1:]
        where = "get home" if reminder.place == "home" else f"get to {_say_place(reminder.place)}"
        if reminder.event == "leave":
            where = "leave home" if reminder.place == "home" else f"leave {_say_place(reminder.place)}"
        on = f" on {days_label(reminder.days)}" if reminder.days else ""
        return f"OK, I'll remind you to {what} when you {where}{on}."

    async def on_read(self, user_input: Any, result: Any) -> str:
        place = canonical_place(_slot(result, "place"))
        items = [r["text"] for r in self.engine.reminders.values() if r.get("kind") == "list" and r["place"] == place]
        name = "home" if place == "home" else _say_place(place)
        if not items:
            return f"Your {name} list is empty."
        return f"On your {name} list: {_join([i[:1].lower() + i[1:] for i in items])}."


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
