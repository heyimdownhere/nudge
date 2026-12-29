"""Voice through Home Assistant's own assistant (Assist).

Nudge registers a few sentence triggers. Home Assistant matches them locally, before its own
intents (without them "add X to my Costco list" ends in "no device called Costco"):

  "Add batteries to my Costco list"           -> task "Batteries at Costco"
  "Remind me to call Mike when I get to work" -> task "Call Mike when I get to work"
  "Add a boss to my moonbase list"           -> task "Add a boss in moonbase" (a project)
  "What's on my Costco list?"                 -> reads out what's still open there

The tasks go into the list Nudge watches, so the rest of Nudge treats them like any other.

The quick-add dashboard card (nudge.add) reads the same sentences, typed, without needing Assist.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .parser import Parsed, canonical_place, capitalize, days_label, join_words, match_zones, place_name, time_label

if TYPE_CHECKING:
    from .engine import NudgeEngine, Reading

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

# "Add milk to my to-do list" names the main list, not a place (unless there's a label or zone called that).
MAIN_LIST = ("to-do", "to do", "todo", "task", "tasks", "shopping", "nudge", "reminder", "reminders")


def _typed(sentences: list[str]) -> list[re.Pattern[str]]:
    """The sentences above as patterns for typed text, the most specific ("shopping list") first."""

    def pattern(sentence: str) -> str:
        optional = re.sub(r"\[(.+?)\] ", r"(?:(?:\1) )?", sentence)
        # "my shopping list" is the shopping list, not the list of a place called "my"
        return re.sub(r"\{(\w+)\}", r"(?P<\1>.+)", optional.replace("{place}", r"(?!(?:my|the)\b){place}"))

    return [re.compile(pattern(s) + r"[.!?]*", re.IGNORECASE) for s in sorted(sentences, key=len, reverse=True)]


TYPED_ADD, TYPED_REMIND = _typed(ADD), _typed(REMIND)


def _match(patterns: list[re.Pattern[str]], text: str) -> re.Match[str] | None:
    return next((m for p in patterns if (m := p.fullmatch(text))), None)


def _task(said: str) -> str:
    return capitalize(said.strip().rstrip(".!?"))


def _lower(text: str) -> str:
    """Only the first letter: the middle of a sentence."""
    return text[:1].lower() + text[1:]


def _when(reminder: Parsed) -> str:
    """ "when you get home on weekdays after 6 PM"."""
    home = reminder.place == "home"
    place = place_name(reminder.place)
    if reminder.event == "leave":
        where = "leave home" if home else f"leave {place}"
    else:
        where = "get home" if home else f"get to {place}"
    on = f" on {days_label(reminder.days)}" if reminder.days else ""
    time = f" {t}" if (t := time_label(reminder.after, reminder.before)) else ""
    return f"when you {where}{on}{time}"


class NudgeAssist:
    def __init__(self, engine: NudgeEngine) -> None:
        self.engine = engine
        self.hass: HomeAssistant = engine.hass

    async def _add_task(self, title: str, context: Context | None = None) -> None:
        await self.hass.services.async_call(
            "todo", "add_item", {"item": title}, target={"entity_id": self.engine.todo}, blocking=True, context=context
        )
        self.hass.async_create_task(self.engine.async_refresh())

    def _label(self, said: str) -> str | None:
        """The project or category a list name means, unless there's a zone of that name."""
        if match_zones(canonical_place(said), self.engine._zones()):
            return None
        found = self.engine.find_label(said)
        return found[1] if found else None

    @staticmethod
    def _list_title(item: str, place: str, label: str | None) -> str:
        return f"{item} in {label}" if label else f"{item} at {place_name(place)}"

    def _typed_title(self, text: str) -> str:
        """The task for a typed sentence: "Add tea to my gym list" -> "Tea at Gym"; most stay as they are."""
        if m := _match(TYPED_ADD, text):
            item, place = _task(m["item"]), m["place"].strip()
            label = self._label(place)
            if label is None and place.lower() in MAIN_LIST and not match_zones(place.lower(), self.engine._zones()):
                return item
            return self._list_title(item, place, label)
        if m := _match(TYPED_REMIND, text):
            return capitalize(text[m.start("task") :])  # "!!" at the end stays: it's a priority
        return text

    async def async_add_typed(self, text: str, context: Context | None = None) -> dict[str, Any]:
        """Add what was typed on the quick-add card. Returns how it was read, in words and in parts."""
        text = " ".join(text.split())
        if not text:
            raise ServiceValidationError("Type what to add first")
        state = self.hass.states.get(self.engine.todo)
        if state is None or state.state == STATE_UNAVAILABLE:
            # todo.add_item skips an unavailable list without an error, and the task would be lost.
            raise ServiceValidationError(f"The task list {state.name if state else self.engine.todo} isn't available right now")
        title = self._typed_title(text)
        reading = self.engine.read_title(title)
        await self._add_task(title, context)
        return {"title": title, **self._understood(reading)}

    def _understood(self, reading: Reading) -> dict[str, Any]:
        found = reading.reminder or reading.list_item
        place = found.place if found else None
        needs_place = bool(place) and not match_zones(place, self.engine._zones())
        if reading.reminder:
            kind, understood = "reminder", f"Reminds you {_when(reading.reminder)}"
        elif reading.list_item:
            kind, understood = "list", f"On your {place_name(place)} list"
        elif reading.label:
            kind, understood = "label", f"In {reading.label.name}"
        else:
            kind, understood = "todo", "A to-do without a place, so no reminder"
        if needs_place:
            understood += ". Not on the map yet"
        return {
            "kind": kind,
            "text": reading.full_text(found.text) if found else reading.label.text if reading.label else reading.title,
            "understood": understood,
            "place": place,
            "needs_place": needs_place,
            "priority": reading.reminder.priority if reading.reminder else "normal",
        }

    async def on_add(self, user_input: Any, result: Any) -> str:
        item = _task(_slot(result, "item"))
        place = _slot(result, "place").rstrip(".!?")
        if not item or not place:
            return "Sorry, I didn't catch that. Try: add batteries to my Costco list."
        label = self._label(place)
        title = self._list_title(item, place, label)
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
        return f"OK, I'll remind you to {_lower(reminder.text)} {_when(reminder)}."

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
