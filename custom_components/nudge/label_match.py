"""Find the project or category named in a task title: "Add a boss in moon base" -> Moonbase.

Pure Python with no Home Assistant imports, so it can be unit-tested alone. Speech to text
rarely spells a repo name right ("moon bass", "next step"), so names are compared with the
spaces, dashes and capitals taken out, and a close spelling counts too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .parser import PLACE_SYNONYMS

MIN_SCORE = 0.82  # how alike two names must be (1 = the same); "fudge"/"nudge" is 0.8
MIN_FUZZY_LENGTH = 5  # shorter names ("HA") must be said exactly

# "... in moonbase", "... for the moonbase project". Every in/to/for/on is tried.
_JOIN = re.compile(r"\s+(?:in|into|to|for|on)\s+", re.IGNORECASE)
_PREFIX = re.compile(r"^(?P<name>[^:]{2,40}):\s+(?P<text>\S.*)$")  # "Moonbase: add a boss"
_FILLER = re.compile(r"^(?:(?:my|the|our)\s+)+", re.IGNORECASE)
_KIND = re.compile(r"\s+(?:project|repo|repository|app|category|list)$", re.IGNORECASE)
# A place or a "when" after the name means the phrase goes past the name.
_PAST_THE_NAME = re.compile(r"(?:^|\s)(?:at|@|when|once|after|before|upon)\s", re.IGNORECASE)
# "Bring the laptop to work" is about the place, not a category called Work.
_PLACES = {word for words in PLACE_SYNONYMS.values() for word in words}


@dataclass(frozen=True)
class LabelMatch:
    text: str  # the title without the label: "Add a boss"
    said: str  # the label as it was said, with its joining word: "in moon base"
    kind: str  # which group of names it came from ("project", "category")
    name: str  # the label's real name: "moonbase"
    score: float


def _squash(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.lower())


def similarity(said: str, name: str) -> float:
    """0 to 1: how alike two names are, ignoring spaces, dashes and capitals."""
    a, b = _squash(said), _squash(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if min(len(a), len(b)) < MIN_FUZZY_LENGTH:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def find_label(said: str, groups: dict[str, dict[str, list[str]]]) -> tuple[str, str, float] | None:
    """The label a spoken name means: (kind, name, score), or None.

    groups: kind -> label -> everything it can be called. On a tie the earlier kind wins.
    """
    phrase = _FILLER.sub("", said.strip().rstrip(".!?"))
    bare = _KIND.sub("", phrase)
    if not bare or _PAST_THE_NAME.search(phrase) or (bare == phrase and phrase.lower() in _PLACES):
        return None
    best: tuple[str, str, float] | None = None
    for kind, labels in groups.items():
        for name, called in labels.items():
            score = max(similarity(form, c) for form in (phrase, bare) for c in called)
            if score >= MIN_SCORE and (best is None or score > best[2]):
                best = (kind, name, score)
    return best


def match_label(title: str, groups: dict[str, dict[str, list[str]]]) -> LabelMatch | None:
    """The label at the end ("... in moonbase") or the start ("Moonbase: ...") of a title."""
    title = " ".join(title.split())
    candidates = [(title[: j.start()], title[j.start() :].strip(), title[j.end() :]) for j in _JOIN.finditer(title)]
    if m := _PREFIX.match(title):
        candidates.append((m["text"], f"in {m['name']}", m["name"]))
    best: LabelMatch | None = None
    for text, said, name in candidates:
        found = find_label(name, groups) if text.strip(" ,") else None
        if found and (best is None or found[2] > best.score):
            text = text.strip(" ,")
            best = LabelMatch(text[0].upper() + text[1:], said.rstrip(".!?"), *found)
    return best
