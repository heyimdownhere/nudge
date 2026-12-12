"""Turn a task title like "Buy milk when I get home" into a location reminder.

Pure Python with no Home Assistant imports, so it can be unit-tested alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PRIORITIES = ("low", "normal", "high", "urgent")

# Words that name the same place. The key is the canonical place; zones are
# matched against the key and every synonym (see match_zones).
PLACE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "home": ("home", "house", "back home", "the house", "my house", "my place", "my home"),
    "work": ("work", "the office", "office"),
    "gym": ("gym", "the gym"),
    "train": ("train", "the train", "station", "the station", "train station", "the train station"),
}

_WHEN = r"(?:when|once|as soon as|after|as|upon|on|(?:the\s+)?next\s+time)"
# Gemini rewrites what you say, often without "I": "Test Nudge when leaving home",
# "...upon arriving at work", "...when at the gym". Both forms are accepted.
_ARRIVE = (
    rf"{_WHEN}\s+"
    r"(?:(?:i|we)\s+(?:get|arrive|am|are|reach)|i['’]m|we['’]re"
    r"|(?:arriving|getting|reaching|coming)|(?=(?:at|back|home)\b))"
    r"\s*(?:back\b\s*)?(?:(?:to|at|in)\b)?"
)
_LEAVE = (
    r"(?:when|once|as soon as|before|after|as|upon|on|(?:the\s+)?next\s+time)\s+"
    r"(?:(?:i|we)\s+(?:leave|get out of|head out of)|(?:i['’]m|i\s+am|we['’]re|we\s+are)\s+leaving"
    r"|leaving|exiting|getting out of|heading out of)"
)
# Said after the place, not part of it: "when I get home tonight".
_TIME_TAIL = re.compile(
    r"\s+(?:tonight|today|later(?:\s+today)?|tomorrow|this\s+(?:morning|afternoon|evening)|after\s+work)$", re.IGNORECASE
)

_TRIGGER_RE = re.compile(
    rf"\s*(?:,\s*)?(?P<trigger>(?<!\w)(?:{_LEAVE}|{_ARRIVE}))\s*(?P<place>[\w’' -]*?)\s*[.!]*\s*$",
    re.IGNORECASE,
)

_PRIORITY_WORDS = {
    "urgent": "urgent",
    "urgently": "urgent",
    "asap": "urgent",
    "!!!": "urgent",
    "important": "high",
    "!!": "high",
    "low priority": "low",
    "whenever": "low",
}
_PRIORITY_RE = re.compile(
    r"(?:^|\s|,)(?P<word>low priority|urgently|urgent|asap|important|whenever|!!!|!!)(?:\s*[:\u2013\u2014-]|(?=$|\s|,|[.]))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Parsed:
    text: str  # the thing to do, e.g. "Buy milk"
    place: str  # canonical place key, e.g. "home", or the raw name, e.g. "tesco"
    event: str  # "arrive" or "leave"
    priority: str  # one of PRIORITIES


def canonical_place(raw: str) -> str:
    """"Back home", "the station", "my apartment" -> "home", "train", "apartment"."""
    raw = raw.strip().lower().rstrip(".!?")
    raw = re.sub(r"^(?:(?:over|down|out|up|round|around)\s+)?(?:to|at|in)\s+", "", raw)  # "over at the gym"
    raw = re.sub(r"^my\s+(?!house$|place$|home$)", "", raw)  # "my apartment" -> "apartment"
    if raw in ("", "home", "back"):
        return "home"
    for key, words in PLACE_SYNONYMS.items():
        if raw in words:
            return key
    return re.sub(r"^the\s+", "", raw)


def parse(title: str) -> Parsed | None:
    """Return a Parsed reminder, or None if the title has no place trigger."""
    title = " ".join(title.split())
    priority = "normal"
    for m in _PRIORITY_RE.finditer(title):
        priority = _PRIORITY_WORDS[m.group("word").lower()]
    title = _PRIORITY_RE.sub(" ", title).strip(" ,")

    m = _TRIGGER_RE.search(title)
    if not m:
        return None
    trigger = m.group("trigger").lower()
    event = "leave" if re.search(r"leav|get out|head out", trigger) else "arrive"
    raw_place = _TIME_TAIL.sub("", m.group("place").strip())
    if not raw_place:
        if event == "arrive" and re.search(r"\bback$", trigger):
            raw_place = "home"  # "when I get back"
        else:
            return None
    text = title[: m.start()].strip(" ,.")
    text = re.sub(r"^(?:remind me to|remind me|reminder to)\s+", "", text, flags=re.IGNORECASE)
    if not text:
        return None
    return Parsed(text=text[0].upper() + text[1:], place=canonical_place(raw_place), event=event, priority=priority)


def match_zones(place: str, zones: dict[str, str]) -> list[str]:
    """Pick the zones for a place.

    zones maps entity_id -> friendly name, e.g. {"zone.home": "Home",
    "zone.train_central": "Train - Central"}. "home" always means zone.home.
    Other places match every zone whose name or id contains the place or one
    of its synonyms, so all "Train - ..." zones count as "the train".
    """
    if place == "home":
        return ["zone.home"] if "zone.home" in zones else []
    words = {place, *PLACE_SYNONYMS.get(place, ())}
    words = {re.sub(r"^the\s+", "", w) for w in words}
    found = []
    for entity_id, name in zones.items():
        hay = f"{entity_id.removeprefix('zone.').replace('_', ' ')} {name}".lower()
        if any(re.search(rf"\b{re.escape(w)}\b", hay) for w in words):
            found.append(entity_id)
    return sorted(found)
