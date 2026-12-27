"""Turn a task title like "Buy milk when I get home" into a location reminder.

Pure Python with no Home Assistant imports, so it can be unit-tested alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

PRIORITIES = ("low", "normal", "high", "urgent")


def capitalize(text: str) -> str:
    """Only the first letter; str.capitalize would lower the rest."""
    return text[:1].upper() + text[1:]


def place_name(place: str) -> str:
    """ "mom's house" -> "Mom's House" (title() would give "Mom'S House")."""
    return " ".join(capitalize(w) for w in place.split())


def join_words(words: list[str]) -> str:
    """ "a", "a and b", "a, b and c"."""
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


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
    after: str = ""  # only from this time of day, "HH:MM"; "" = no limit
    before: str = ""  # only until this time of day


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
    return join_words([_DAY_NAMES[d].title() + "s" for d in days])


# -- time of day ("…when I get home after 6 pm") --------------------------------
# A reminder can name a time window. Said at the end ("... when I get home after 6 pm",
# "... between 6 and 8 on weekdays") or first ("After 6 pm, remind me to ..."). A time on
# its own ("Call mum after 6") has no place, so it is still not a location reminder.

_HOUR_WORDS = ("twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven")
_CLOCK = (
    rf"(?:noon|midday|midnight|(?:(?:[01]?\d|2[0-4])(?:[:.][0-5]\d)?|{'|'.join(_HOUR_WORDS)})(?![\d:])"
    r"(?:\s*o['’]?clock)?(?:\s*[ap]\.?m\b\.?)?)"
    r"(?:\s+(?:(?:in\s+the|this)\s+(?:morning|afternoon|evening)|at\s+night|tonight|today|tomorrow)\b)?"
)
_WINDOW = (
    rf"(?:(?:any\s*time\s+)?(?:between\s+(?P<b1>{_CLOCK})\s*(?:and|to|[-–])\s*(?P<b2>{_CLOCK})"
    rf"|from\s+(?P<f1>{_CLOCK})\s*(?:to|until|till|[-–])\s*(?P<f2>{_CLOCK})"
    rf"|(?:not\s+after|no\s+later\s+than|earlier\s+than|before)\s+(?P<before>{_CLOCK})"
    rf"|(?:not\s+(?:before|until)|no\s+earlier\s+than|later\s+than|(?:at\s+or\s+)?after|past|from)\s+(?P<after>{_CLOCK})"
    r"(?:\s+on(?:wards?)?)?"
    rf"|(?:at\s+)?(?P<later>{_CLOCK})\s+or\s+(?:later|after)))"
)
# "... when I get home, but only if it's after 6 pm"
_WINDOW_LINK = r"\s*,?\s+(?:(?:and|but|only|if|as\s+long\s+as|it['’]?s|it\s+is)\s+)*"
_WINDOW_TAIL_RE = re.compile(rf"{_WINDOW_LINK}{_WINDOW}(?:\s+only)?\s*[.!]*\s*$", re.IGNORECASE)
_WINDOW_LEAD_RE = re.compile(rf"^(?:only\s+)?{_WINDOW}(?:\s*,\s*|\s+(?=remind\b|on\b|every\b))", re.IGNORECASE)
_AFTER_BEFORE_TRIGGER_RE = re.compile(rf"\s*,?\s+after\s+(?P<after>{_CLOCK})\s*,?$", re.IGNORECASE)
# Before the trigger a time is often part of the task ("Book a table after 8 pm when I get
# to work"): then it stays in the text, where it can be seen, and doesn't hold the reminder.
_ABOUT_A_TIME = re.compile(
    r"\b(?:book|reserve|(?:re)?schedule|arrange|order|move|change|set|plan|table|meeting|appointment|delivery|slot|"
    r"flights?|trains?|tickets?)\b|\b(?:for|about|is|are|look|looks|opens?|closes?|starts?|not|or)$",
    re.IGNORECASE,
)

_LATE = 4 * 60  # an evening runs on till 4 AM: home at 0:30 is still "after 6 pm"


def _clock(said: str, hint: str = "") -> tuple[int, bool]:
    """ "6:30 pm" -> (1110, True); "6" -> (360, False): minutes, and whether am/pm is known."""
    said = said.lower()
    if said.startswith(("noon", "midday")):
        return 12 * 60, True
    if said.startswith("midnight"):
        return 0, True
    if m := re.match(r"(\d+)(?:[:.](\d+))?", said):
        hour, minute = int(m[1]), int(m[2] or 0)
        if hour > 12 or m[1].startswith("0"):
            return hour % 24 * 60 + minute, True
    else:
        hour, minute = _HOUR_WORDS.index(re.match("[a-z]+", said)[0]), 0
    hour %= 12
    half = re.search(r"([ap])\.?m\b", said)
    part = re.search(r"morning|afternoon|evening|night", said) or re.search(r"morning|afternoon|evening|night", hint.lower())
    if half:
        pm = half[1] == "p"
    elif part:  # "8 in the evening"; "2 at night" is after midnight
        pm = part[0] in ("afternoon", "evening") or (part[0] == "night" and hour >= 5)
    else:
        return hour * 60 + minute, False
    return (hour + 12 * pm) * 60 + minute, True


def _window(m: re.Match[str], hint: str, place: str, event: str) -> tuple[str, str]:
    """The (after, before) a match says, as "HH:MM" or "".

    No am or pm said: 1 to 6 means the afternoon or evening. 7 to 11 is the morning on the
    way out (leaving home, getting to work or the train), the evening otherwise. A range
    takes the reading that makes it short and doesn't cross midnight.
    """
    said = {k: v for k, v in m.groupdict().items() if v}
    noon = 12 * 60
    outbound = (event, place) in (("leave", "home"), ("arrive", "work"), ("arrive", "train"))

    def guess(minutes: int, before: bool = False) -> int:
        morning = outbound and minutes >= (5 if before else 7) * 60
        return minutes if morning else minutes + noon

    def text(minutes: int) -> str:
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    first, second = said.get("b1") or said.get("f1"), said.get("b2") or said.get("f2")
    if first and second:
        (start, start_known), (end, end_known) = _clock(first, hint), _clock(second, hint)
        starts = [start] if start_known else [guess(start), (guess(start) + noon) % (2 * noon)]
        ends = [end] if end_known else [end, end + noon]
        pairs = [(s, min(ends, key=lambda e: (e - s - 1) % (2 * noon))) for s in starts]
        if end_known:
            pairs.sort(key=lambda p: (p[1] - p[0] - 1) % (2 * noon))
        else:
            pairs.sort(key=lambda p: p[1] <= p[0])
        start, end = pairs[0]
        return ("", "") if start == end else (text(start), text(end))
    if "before" in said:
        minutes, known = _clock(said["before"], hint)
        return "", text(minutes if known else guess(minutes, before=True))
    minutes, known = _clock(said.get("after") or said["later"], hint)
    return text(minutes if known else guess(minutes)), ""


def _span(after: str, before: str) -> tuple[int, int] | None:
    """The window as (start, end) minutes; end <= start: it runs past midnight. None: any time."""
    start, end = (int(t[:2]) * 60 + int(t[3:]) if t else None for t in (after, before))
    if start is not None and end is not None:
        return start, end
    if start is not None:  # "after 6 pm" lasts into the night, "after midnight" till noon
        return start, _LATE if start >= _LATE + 60 else 12 * 60
    if end is not None:  # "before 9 am" from midnight, "before 9 pm" or "before midnight" from the morning
        return (0 if _LATE < end <= 12 * 60 else _LATE + 60 if end <= _LATE else _LATE), end
    return None


def counts_now(now: datetime, days: list[int] | None = None, after: str = "", before: str = "") -> bool:
    """now (local) is on one of the days and inside the time window; what isn't given doesn't limit.

    After midnight a window still belongs to the day it began: 0:30 on Saturday is
    "on Fridays after 10 pm".
    """
    day, span = now.weekday(), _span(after, before)
    if span:
        start, end = span
        minutes = now.hour * 60 + now.minute
        if start < end:
            inside = start <= minutes < end
        else:
            inside = minutes >= start or minutes < end
            if minutes < end:
                day = (day - 1) % 7
        if not inside:
            return False
    return not days or day in days


def opens_today(now: datetime, days: list[int] | None = None, after: str = "", before: str = "") -> datetime | None:
    """When "after ..." or "between ..." begins later today (local), or None."""
    if not after or (days and now.weekday() not in days):
        return None
    opens = now.replace(hour=int(after[:2]), minute=int(after[3:]), second=0, microsecond=0)
    return opens if opens > now else None


def clock_label(t: str) -> str:
    """"18:00" -> "6 PM", "20:30" -> "8:30 PM", "12:00" -> "noon"."""
    if t in ("00:00", "12:00"):
        return "midnight" if t == "00:00" else "noon"
    hour, minute = int(t[:2]), t[3:]
    return f"{hour % 12 or 12}{'' if minute == '00' else ':' + minute} {'PM' if hour >= 12 else 'AM'}"


def time_label(after: str | None, before: str | None) -> str:
    """("18:00", "") -> "after 6 PM"; ("18:00", "20:30") -> "between 6 PM and 8:30 PM"; none -> ""."""
    if after and before:
        return f"between {clock_label(after)} and {clock_label(before)}"
    return f"after {clock_label(after)}" if after else f"before {clock_label(before)}" if before else ""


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
    window: re.Match[str] | None = None
    hint = ""  # "on Monday mornings", "this evening": tells am from pm
    for _ in range(2):  # "... on weekdays after 6 pm" or "... after 6 pm on weekdays"
        if not days and (d := _DAYS_TAIL_RE.search(title)):
            days, hint = _days(d.group("days")), hint + d.group("days")
            title = title[: d.start()]
        if not window and (w := _WINDOW_TAIL_RE.search(title)) and _names_a_place(title[: w.start()]):
            window = w
            title = title[: w.start()]

    m = _TRIGGER_RE.search(title)
    if not m:
        return None
    trigger = m.group("trigger").lower()
    event = "leave" if re.search(r"leav|get out|head out", trigger) else "arrive"
    raw_place = m.group("place").strip()
    if t := _TIME_TAIL.search(raw_place):
        raw_place, hint = raw_place[: t.start()], hint + t.group()
    if not raw_place:
        if event == "arrive" and re.search(r"\bback$", trigger):
            raw_place = "home"  # "when I get back"
        else:
            return None
    text = title[: m.start()].strip(" ,.")
    for _ in range(2):
        if not days and (d := _DAYS_BEFORE_RE.search(text)):  # "Gym bag on Mondays when I leave home"
            days, hint = _days(d.group("days")), hint + d.group("days")
            text = text[: d.start()].strip(" ,.")
        if (  # "Take pills after 8 pm when I get home"
            not window
            and (w := _AFTER_BEFORE_TRIGGER_RE.search(text))
            and not _ABOUT_A_TIME.search(text[: w.start()])
        ):
            window = w
            text = text[: w.start()].strip(" ,.")
    for _ in range(2):  # "On weekdays after 6 pm, remind me to ..."
        if not days and (d := _DAYS_LEAD_RE.search(text)):
            days, hint = _days(d.group("days")), hint + d.group("days")
            text = text[d.end() :]
        if not window and (w := _WINDOW_LEAD_RE.search(text)):
            window = w
            text = text[w.end() :]
    text = re.sub(r"^(?:remind me to|remind me|reminder to)\s+", "", text, flags=re.IGNORECASE)
    if not text:
        return None
    place = canonical_place(raw_place)
    after, before = _window(window, hint, place, event) if window else ("", "")
    return Parsed(capitalize(text), place, event, priority, days, after, before)


def _names_a_place(title: str) -> bool:
    """title still ends in a trigger with its place: what was cut off wasn't the place's name."""
    m = _TRIGGER_RE.search(title)
    return bool(m and (m.group("place").strip() or m.group("trigger").lower().endswith("back")))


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
    return ListItem(capitalize(text), canonical_place(place))
