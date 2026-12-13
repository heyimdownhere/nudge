"""When a reminder should fire, and how often it repeats.

Pure Python with no Home Assistant imports, so it can be unit-tested alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# What to do with "remind me to X when I get home" said while already home.
ALREADY_THERE_NOW = "now"  # remind straight away (default)
ALREADY_THERE_NEXT = "next"  # wait until the next time you arrive
ALREADY_THERE_CHOICES = (ALREADY_THERE_NOW, ALREADY_THERE_NEXT)


def moved(event: str, old: str, new: str, inside: set[str]) -> bool:
    """Did going from person state old to new trigger an arrive/leave reminder?

    inside is the set of person states that mean "at this place".
    """
    if event == "arrive":
        return new in inside and old not in inside
    if event == "leave":
        return old in inside and new not in inside
    return False


def fires_when_added(event: str, current: str | None, inside: set[str], already_there: str) -> bool:
    """Should a new reminder fire at once because the person is already there?

    Only for arrive reminders: "when I leave work" said at work just waits for
    you to leave, and said elsewhere waits for the next time you leave.
    """
    return already_there == ALREADY_THERE_NOW and event == "arrive" and current is not None and current in inside


def repeat_minutes(priority: str, defaults: Mapping[str, int | None], options: Mapping[str, Any]) -> int | None:
    """Minutes between nags for a priority; None means remind once only.

    options holds the user's choices as repeat_<priority>; 0 turns repeats off.
    """
    value = options.get(f"repeat_{priority}", defaults.get(priority))
    if value is None:
        return None
    value = int(value)
    return value if value > 0 else None
