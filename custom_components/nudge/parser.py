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
    days: tuple[int, ...] = ()  # weekdays it counts on (0 = Monday); () = any day


# -- days ("…when I get to work on weekdays") -----------------------------------
# A reminder can name days. Arriving (or leaving) on another day doesn't count: it
# keeps waiting. Said at the end ("... when I get to work on weekdays", "...,
# weekdays only") or just before the trigger ("... on Mondays when I get to the gym").

_DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# "Thursday nights": the part of the day is dropped, as "tonight" is (see _TIME_TAIL).
_DAY = (
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|week\s*days?|week\s*nights?|week\s*ends?"
    r"|the\s+week(?:\s*end)?|a\s+week\s*day)(?:\s+(?:mornings?|afternoons?|evenings?|nights?))?"
)
_DAY_LIST = rf"{_DAY}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|&)\s+){_DAY})*"
_DAYS = rf"(?P<days>{_DAY_LIST})"
# A word that says "these are days" is needed ("on", "every", "only"...), so a place
# like "TGI Fridays" or a task like "Plan the weekend" stays as it is.
_DAYS_INTRO = r"(?:only\s+)?(?:on|every|each|during|at|over)\s+(?:the\s+)?"
_DAYS_TAIL_RE = re.compile(
    rf"\s*,?\s+(?:{_DAYS_INTRO}|(?:the\s+)?(?={_DAY_LIST}\s+only\b)){_DAYS}(?:\s+only)?\s*[.!]*\s*$", re.IGNORECASE
)
_DAYS_BEFORE_RE = re.compile(rf"\s*,?\s+{_DAYS_INTRO}{_DAYS}(?:\s+only)?\s*,?$", re.IGNORECASE)
_DAYS_LEAD_RE = re.compile(rf"^{_DAYS_INTRO}{_DAYS}\s*,?\s+", re.IGNORECASE)  # "On weekdays, remind me to ..."


def _days(phrase: str) -> tuple[int, ...]:
    """ "weekdays", "Mondays and Fridays", "the weekend" -> (0, 1, 2, 3, 4), (0, 4), (5, 6)."""
    found: set[int] = set()
    for word in re.findall(r"week\s*(?:days?|ends?|nights?)|[a-z]+", phrase.lower()):
        word = word.replace(" ", "")
        if word in ("and", "or", "the", "a"):
            continue
        if word.startswith("weekend"):
            found |= {5, 6}
        elif word.startswith(("weekday", "weeknight")) or word == "week":
            found |= {0, 1, 2, 3, 4}  # "during the week"
        else:
            for i, name in enumerate(_DAY_NAMES):
                if word.rstrip("s") == name:
                    found.add(i)
    return tuple(sorted(found))


def days_label(days: tuple[int, ...] | list[int] | None) -> str:
    """(0, 1, 2, 3, 4) -> "weekdays", (5, 6) -> "weekends", (0, 4) -> "Mondays and Fridays"; () -> ""."""
    days = tuple(sorted(set(days or ())))
    if not days or len(days) == 7:
        return ""
    if days == (0, 1, 2, 3, 4):
        return "weekdays"
    if days == (5, 6):
        return "weekends"
    names = [_DAY_NAMES[d].title() + "s" for d in days]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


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
    days: tuple[int, ...] = ()
    if d := _DAYS_TAIL_RE.search(title):
        days = _days(d.group("days"))
        title = title[: d.start()]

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
    if not days and (d := _DAYS_BEFORE_RE.search(text)):  # "Gym bag on Mondays when I leave home"
        days = _days(d.group("days"))
        text = text[: d.start()].strip(" ,.")
    if not days and (d := _DAYS_LEAD_RE.search(text)):
        days = _days(d.group("days"))
        text = text[d.end() :]
    text = re.sub(r"^(?:remind me to|remind me|reminder to)\s+", "", text, flags=re.IGNORECASE)
    if not text:
        return None
    return Parsed(
        text=text[0].upper() + text[1:], place=canonical_place(raw_place), event=event, priority=priority, days=days
    )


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


# -- place to-do lists ---------------------------------------------------------
# "Batteries at Costco" / "Get batteries at Costco" is an item on Costco's list:
# shown on every arrival there until it is checked off. Reminders ("... when I get
# to Costco") are tried first; times and verb phrases are not places.

_LIST_RE = re.compile(r"^(?P<text>.+?)\s+(?:at|@)\s+(?P<place>[^\s\d][\w’'&. -]*?)\s*[.!]*$", re.IGNORECASE)
_NOT_A_PLACE = re.compile(
    r"^(?:the\s+)?(?:noon|midnight|night|dawn|dusk|sunrise|sunset|lunch(?:time)?|dinner(?:time)?|breakfast|bedtime|"
    r"once|least|most|all|first|last|some\s*point|the\s+(?:end|latest|earliest|moment|same\s+time)|"
    r"(?:this|the)\s+(?:morning|afternoon|evening|weekend|end\b.*)|"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b.*|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day\b.*|any\s*time|it|him|her|them|me|you|us|that|this)$",
    re.IGNORECASE,
)
# "look at the car", "good at math": the words before "at" make it not a place.
_VERB_BEFORE_AT = re.compile(
    r"\b(?:look|looking|stare|glance|point|aim|yell|shout|laugh|smile|throw|shoot|work on|good|bad|better|best|"
    r"great|terrible|arrive|arriving|be|get back|start|starting|finish|end|ends|leave|leaving|wake|wake up)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ListItem:
    text: str  # "Batteries", "Get batteries"
    place: str  # canonical, as for reminders


def parse_list_item(title: str) -> ListItem | None:
    """ "Batteries at Costco" -> ListItem("Batteries", "costco"); None if it isn't one."""
    title = " ".join(title.split())
    if parse(title) is not None:
        return None  # a reminder ("when I get to ...") wins
    m = _LIST_RE.match(title)
    if not m:
        return None
    text, place = m.group("text").strip(" ,"), m.group("place").strip()
    if _NOT_A_PLACE.match(place) or _VERB_BEFORE_AT.search(text) or re.search(r"\d", place):
        return None
    text = re.sub(r"^(?:remind me to|remind me|reminder to|add)\s+", "", text, flags=re.IGNORECASE)
    if not text:
        return None
    return ListItem(text=text[0].upper() + text[1:], place=canonical_place(place))
