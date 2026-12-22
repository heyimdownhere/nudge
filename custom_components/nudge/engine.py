"""The reminder engine: sync tasks, watch zones, nag until done."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ACTION_DONE,
    ACTION_LIST_DONE,
    ACTION_LIST_LATER,
    ACTION_SNOOZE,
    ACTION_ZONE_HERE,
    ACTION_ZONE_USE,
    ALREADY_THERE_NEXT,
    ALREADY_THERE_NOW,
    COMPLETE_RETRIES,
    CONF_ALREADY_THERE,
    CONF_AUTO_ZONES,
    CONF_CLAUDE_CAP,
    CONF_CLAUDE_KEY,
    CONF_EXTRA_LISTS,
    CONF_NOTIFY,
    CONF_PERSON,
    CONF_REFRESH_SECONDS,
    CONF_QUIET_END,
    CONF_QUIET_URGENT,
    CONF_QUIET_START,
    CONF_SNOOZE,
    CONF_ZONE_RADIUS,
    CONF_ZONE_SEARCH_KM,
    CONF_TODO,
    DEFAULT_CLAUDE_CAP,
    DEFAULT_QUIET_END,
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_QUIET_START,
    DEFAULT_SNOOZE,
    DEFAULT_ZONE_RADIUS,
    DEFAULT_ZONE_SEARCH_KM,
    DOMAIN,
    LIST_LATER_MINUTES,
    MIN_REFRESH_SECONDS,
    PRIORITY,
    PANEL_URL,
    RECLEAR_AFTER,
    RESYNC,
    TICK,
    conf_repeat,
)
from . import places
from .claude import ClaudeFallback
from .label_match import LabelMatch, find_label, match_label
from .labels import CATEGORY, DEFAULT_CATEGORIES, PROJECT, Labels
from .place_options import PlaceOptions
from .problems import Problems
from .parser import ListItem, Parsed, clock_label, counts_now, match_zones, opens_today, parse, parse_list_item

_LOGGER = logging.getLogger(__name__)

# Person states that are not a place: a phone dropping off GPS for a moment
# (home -> unavailable -> home) must not count as leaving and arriving.
NOT_A_PLACE = ("unknown", "unavailable")

WAITING = "waiting"  # waiting to arrive at / leave the place
FIRING = "firing"  # triggered; nagging until done


def _place_name(place: str) -> str:
    """\"mom's house\" -> \"Mom's House\" (title() would give \"Mom'S House\")."""
    return " ".join(w[:1].upper() + w[1:] for w in place.split())


@dataclass(frozen=True)
class Reading:
    """What a task's title says."""

    title: str  # the title the place rules read (without a label said after the place)
    reminder: Parsed | None  # "... when I get to X"
    list_item: ListItem | None  # "... at X"
    label: LabelMatch | None  # "... in moonbase"

    def full_text(self, text: str) -> str:
        """text with the label back on, if it was said after the place ("X at home in moonbase")."""
        return f"{text} {self.label.said}" if self.label and self.label.said not in text else text


class NudgeEngine:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.todo: str = entry.data[CONF_TODO]  # the main list: quick add and voice go here
        self.person: str = entry.data[CONF_PERSON]
        self.notify: str = entry.data[CONF_NOTIFY]
        opts = entry.options
        # Extra lists read too; not set = every list named after a zone (see async_start).
        self._extra_option: list[str] | None = opts.get(CONF_EXTRA_LISTS)
        self.lists: list[str] = [self.todo]
        self._lists_unsub = None  # state listener on self.lists
        # Minutes between repeats per priority; 0 = remind once. Low never repeats.
        self.repeat: dict[str, int] = {
            p: (0 if p == "low" else int(opts.get(conf_repeat(p), cfg["repeat"]))) for p, cfg in PRIORITY.items()
        }
        self.snooze = timedelta(minutes=int(opts.get(CONF_SNOOZE, DEFAULT_SNOOZE)) or DEFAULT_SNOOZE)
        self.already_there: str = opts.get(CONF_ALREADY_THERE, ALREADY_THERE_NEXT)
        self.quiet = (
            dt_util.parse_time(opts.get(CONF_QUIET_START, DEFAULT_QUIET_START)),
            dt_util.parse_time(opts.get(CONF_QUIET_END, DEFAULT_QUIET_END)),
        )
        self.quiet_urgent: bool = bool(opts.get(CONF_QUIET_URGENT, False))
        self.refresh = timedelta(seconds=max(MIN_REFRESH_SECONDS, int(opts.get(CONF_REFRESH_SECONDS, DEFAULT_REFRESH_SECONDS))))
        self.auto_zones: bool = bool(opts.get(CONF_AUTO_ZONES, True))
        self.zone_search_km = float(opts.get(CONF_ZONE_SEARCH_KM, DEFAULT_ZONE_SEARCH_KM))
        self.zone_radius = float(opts.get(CONF_ZONE_RADIUS, DEFAULT_ZONE_RADIUS))
        self._list_shown: dict[str, set[str]] = {}  # zone name -> list items in its notification
        self.place_opts = PlaceOptions(hass, entry.entry_id)  # when each zone's list shows
        # Projects come first: a name that is both means the project.
        self.labels: dict[str, Labels] = {
            PROJECT: Labels(hass, entry.entry_id, "projects"),
            CATEGORY: Labels(hass, entry.entry_id, "categories", DEFAULT_CATEGORIES),
        }
        self.said_labels: dict[str, LabelMatch] = {}  # task uid -> the label its title names
        self._finishing: set[str] = set()  # being ticked off in their list right now
        self._cleared_at: dict[str, datetime] = {}  # notification tag -> last taken off the phone
        self._asking_where: dict[str, str] = {}
        self._making_zone: set[str] = set()  # places whose zone is being created right now  # place -> uid whose notification asks about it
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.claude = ClaudeFallback(
            hass, entry.entry_id, opts.get(CONF_CLAUDE_KEY, ""), int(opts.get(CONF_CLAUDE_CAP, DEFAULT_CLAUDE_CAP))
        )
        self.problems = Problems(self)
        self.claude.problems = self.problems
        self.reminders: dict[str, dict[str, Any]] = {}
        self._unsubs: list = []
        self._last_sync: datetime | None = None
        self._last_refresh: datetime | None = None
        self._where: str | None = None  # last real place of the person
        self._listeners: list = []  # entities to refresh when reminders change

    # -- lifecycle -------------------------------------------------------

    async def async_start(self) -> None:
        self.reminders = (await self._store.async_load()) or {}
        await self.claude.async_load()
        await self.place_opts.async_load()
        for labels in self.labels.values():
            await labels.async_load()
        state = self.hass.states.get(self.person)
        if state is not None and state.state not in NOT_A_PLACE:
            self._where = state.state
        # The same goes for a reminder waiting for its time ("after 6 pm") since you arrived.
        for rem in self.reminders.values():
            if "opens_at" in rem and self._where is not None and not self._is_there(rem):
                del rem["opens_at"]
        # A list still waiting to show (HA restarted during the visit) keeps waiting,
        # unless the person has left that place meanwhile.
        for zone in [z for z in self.place_opts.visits if z != (self._where or "").lower()]:
            del self.place_opts.visits[zone]
        self._unsubs = [
            async_track_state_change_event(self.hass, [self.person], self._on_person_change),
            async_track_time_interval(self.hass, self._on_tick, TICK),
            self.hass.bus.async_listen("mobile_app_notification_action", self._on_action),
        ]
        self.hass.async_create_task(self._start_sync())

    async def _start_sync(self) -> None:
        # Questions already asked before this start ("suggestion" is set, maybe to None,
        # once asked) and still unanswered: show them again, silently if the old one is
        # still on the phone. Taken before syncing, so new questions aren't sent twice.
        asked_before = [uid for uid, rem in self.reminders.items() if "suggestion" in rem]
        await self.async_sync()
        for uid in asked_before:
            rem = self.reminders.get(uid)
            if rem and not rem["zones"] and self._asking_where.setdefault(rem["place"], uid) == uid:
                await self._post_where(uid)

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        if self._lists_unsub:
            self._lists_unsub()
            self._lists_unsub = None
        # Write now: a delayed save still pending would be lost on reload.
        await self._store.async_save(self.reminders)
        await self.claude.async_flush()
        await self.place_opts.async_flush()
        for labels in self.labels.values():
            await labels.async_flush()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: self.reminders, 1)
        for listener in self._listeners:
            listener()

    @callback
    def async_add_listener(self, listener) -> Any:
        """Call listener() whenever the reminders change. Returns a remover."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # -- task list -------------------------------------------------------

    def _update_lists(self) -> None:
        """The lists to read: the main one plus the extra ones (option), or every list named
        after a zone. Checked on each sync: lists and zones can appear after Nudge starts."""
        extra = self._extra_option if self._extra_option is not None else self.zone_lists()
        lists = [self.todo, *[e for e in extra if e != self.todo]]
        if lists == self.lists and self._lists_unsub:
            return
        self.lists = lists
        _LOGGER.info("Reading task lists: %s", ", ".join(lists))
        if self._lists_unsub:
            self._lists_unsub()
        self._lists_unsub = async_track_state_change_event(self.hass, lists, self._on_todo_change)

    def zone_lists(self) -> list[str]:
        """Every to-do list named after a zone (the default extra lists)."""
        return sorted(s.entity_id for s in self.hass.states.async_all("todo") if s.entity_id != self.todo and self.list_zone(s.entity_id))

    def list_zone(self, entity_id: str) -> str | None:
        """A list named after a zone ("Home", "Work") is that zone's to-do list: its zone id."""
        state = self.hass.states.get(entity_id)
        name = state.name.strip().lower() if state else ""
        return next((z for z in self._zones() if name and self._zone_state(z).lower() == name), None)

    async def _read_list(self, entity_id: str) -> list[dict[str, Any]] | None:
        """Open items of one list; None (and a logged problem) if it can't be read."""
        key = "tasks_unreadable" if entity_id == self.todo else f"list_unreadable:{entity_id}"
        try:
            resp = await self.hass.services.async_call(
                "todo",
                "get_items",
                {"status": ["needs_action"]},
                target={"entity_id": entity_id},
                blocking=True,
                return_response=True,
            )
        except Exception as err:  # list unavailable, e.g. Google offline
            self.problems.report(
                key,
                f"Can't read the task list {entity_id}: {err or type(err).__name__}. Reminders added meanwhile wait until it's back.",
                notify_after=timedelta(minutes=10),
            )
            return None
        self.problems.resolved(key, f"The task list {entity_id} can be read again.")
        return (resp or {}).get(entity_id, {}).get("items", [])

    def read_title(self, summary: str) -> Reading:
        """Read a title: the project or category it names, and the place part."""
        label = match_label(summary, self._label_names())
        # "Fix it at home in moonbase": the place rules get "Fix it at home". But the end of
        # "Fix it when I get to Nudge" is a place, even with a project of that name.
        if label and (parse(summary) is None or parse(label.text) is not None):
            title = label.text
        else:
            title, label = summary, None
        reminder = parse(title)
        item = parse_list_item(title) if reminder is None else None
        if label is None and (reminder or item):  # "Fix it in moonbase when I get home"
            label = match_label((reminder or item).text, self._label_names())
        return Reading(title, reminder, item, label)

    def _label_names(self) -> dict[str, dict[str, list[str]]]:
        return {kind: labels.spoken_names() for kind, labels in self.labels.items()}

    def find_label(self, said: str) -> tuple[str, str] | None:
        """(kind, name) of the project or category meant by a spoken name; None if there's none."""
        found = find_label(said, self._label_names())
        return found[:2] if found else None

    async def async_sync(self) -> None:
        """Pick up new location tasks; follow renames; drop ones completed elsewhere.

        Reads the main list and the extra lists. On a list named after a zone every task
        is that zone's to-do; anywhere else the title decides (reminder, "… at X", or plain).
        """
        self._last_sync = dt_util.utcnow()
        self._update_lists()
        zones = self._zones()
        found: list[tuple[str, dict[str, Any]]] = []  # (list, item)
        open_uids: set[str] = set()
        unreadable: set[str] = set()
        for lst in self.lists:
            items = await self._read_list(lst)
            if items is None:
                unreadable.add(lst)
            else:
                open_uids |= {item["uid"] for item in items}
                # One being ticked off right now still reads as open: don't pick it up again.
                found += [(lst, item) for item in items if item["uid"] not in self._finishing]
        if self.todo in unreadable:
            return  # the main list decides what's done: wait till it's back
        list_zones = {lst: self.list_zone(lst) for lst in self.lists if lst != self.todo}
        ask_claude: list[tuple[str, str]] = []
        said_labels: dict[str, LabelMatch] = {}

        for lst, item in found:
            uid, summary = item["uid"], item.get("summary", "")
            known = self.reminders.get(uid)
            zone_id = list_zones.get(lst)
            reading = self.read_title(summary)
            if reading.label:
                said_labels[uid] = reading.label
            if (
                known is not None
                and known.get("summary", summary) == summary
                and known.get("title", reading.title) == reading.title  # a label added since can change it
                and known.get("list", self.todo) == lst
                and not self._reads_differently(known, reading.reminder)
            ):
                if known.get("kind") != "list" and reading.reminder is None:
                    # Came from Claude: follow its current answer (re-asked after a prompt change).
                    answered, again = self.claude.lookup(uid, summary)
                    if not answered:
                        if self.claude.rule_miss(uid, summary):
                            ask_claude.append((uid, summary))
                    elif again is None:  # now read as a plain to-do: stop reminding
                        await self._clear(uid)
                        del self.reminders[uid]
                        continue
                    elif known["state"] == WAITING:  # it may know a time now ("after 6 pm")
                        known.update(self._conditions(again))
                if known["state"] == WAITING:  # zones may have been added or renamed since
                    if known.get("list_zone"):
                        known["zones"] = [known["list_zone"]] if known["list_zone"] in zones else []
                    else:
                        known["zones"] = match_zones(known["place"], zones)
                continue
            # New, or renamed: (re)parse the title. Rules first; if they can't read it,
            # an earlier Claude answer, else ask Claude (logged).
            parsed, item = reading.reminder, reading.list_item
            if item is None and parsed is None and zone_id:
                # Any task on the "Home" list is a Home to-do: exactly that zone
                # (match_zones("work") would also take "Mike's Work").
                place = "home" if zone_id == "zone.home" else zones[zone_id].lower()
                text = reading.title.strip()
                item = ListItem(text=text[:1].upper() + text[1:], place=place)
            if item is not None:  # "Batteries at Costco": on Costco's list
                if known is not None and known.get("kind") != "list":
                    await self._clear(uid)  # was a reminder before the rename
                on_zone_list = zone_id is not None and item.place == ("home" if zone_id == "zone.home" else zones[zone_id].lower())
                self.reminders[uid] = {
                    "kind": "list",
                    "list": lst,
                    "summary": summary,
                    "title": reading.title,
                    "text": reading.full_text(item.text),
                    "place": item.place,
                    "event": "arrive",
                    "priority": "normal",
                    "zones": [zone_id] if on_zone_list else match_zones(item.place, zones),
                    "state": WAITING,
                    "next_at": None,
                    "count": 0,
                }
                if on_zone_list:
                    self.reminders[uid]["list_zone"] = zone_id
                if not self.reminders[uid]["zones"] and (known is None or known["place"] != item.place):
                    self.hass.async_create_task(self._ask_where(uid))
                continue
            if parsed is None and reading.label is None:  # (a task for a project is understood)
                answered, parsed = self.claude.lookup(uid, summary)
                if not answered and self.claude.rule_miss(uid, summary):
                    ask_claude.append((uid, summary))
            if parsed is None:
                if known is not None:  # edited into a plain task: stop reminding
                    await self._clear(uid)
                    del self.reminders[uid]
                continue  # not a location reminder: Google handles it
            if known is not None and known["state"] == FIRING:
                # Already nagging: keep going, just show the new text and priority.
                known.update(
                    summary=summary, title=reading.title, text=reading.full_text(parsed.text), priority=parsed.priority
                )
                continue
            rem = {
                "list": lst,
                "summary": summary,
                "title": reading.title,
                "text": reading.full_text(parsed.text),
                "place": parsed.place,
                "event": parsed.event,
                "priority": parsed.priority,
                "zones": match_zones(parsed.place, zones),
                "state": WAITING,
                "next_at": None,
                "count": 0,
            }
            rem.update(self._conditions(parsed))
            self.reminders[uid] = rem
            if known is not None and rem["zones"] and "suggestion" in known and known["place"] != rem["place"]:
                # Its "Where is X?" was about a place it no longer names.
                if self._asking_where.get(known["place"]) == uid:
                    del self._asking_where[known["place"]]
                await self.async_clear_tag(f"nudge-zone-{uid}")
            if not rem["zones"]:
                if known is None or known["place"] != rem["place"]:
                    self.hass.async_create_task(self._ask_where(uid))
            elif (
                (known is None and self._already_there(rem))
                # "... after 6 pm" said at home at 4 means today, whatever the option says.
                or self._there_before_its_time(rem)
                # Edited while you're there waiting for its time ("after 6" -> "after 5").
                or (
                    known is not None and "opens_at" in known and known["place"] == rem["place"]
                    and rem["event"] == "arrive" and self._is_there(rem)
                )
            ):
                self._arrived(uid, rem)
            if known is not None and known.get("told"):
                rem["told"] = True  # the notice is on the phone: update it, or take it off
            if "opens_at" in rem and (known is None or "opens_at" not in known or known.get("told")):
                self.hass.async_create_task(self._tell_already_there(uid))

        for uid in [u for u, r in self.reminders.items() if u not in open_uids and r.get("list", self.todo) not in unreadable]:
            await self._clear(uid)
            del self.reminders[uid]
        self.said_labels = said_labels
        if not unreadable:
            for labels in self.labels.values():
                labels.forget(open_uids)
        # A "Where is X?" question whose place has a zone now (answered, or a zone added by
        # hand): take it off the phone. Sent again here (the sync right after the zone is made, or the first one after a
        # restart), so a clear that never reached the phone (seen 2026-12-12) gets a second try.
        for uid, rem in self.reminders.items():
            if rem["zones"] and "suggestion" in rem:
                del rem["suggestion"]
                self._asking_where.pop(rem["place"], None)
                await self.async_clear_tag(f"nudge-zone-{uid}")
        self.claude.forget(open_uids)
        await self._drop_stale_notices()
        self._save()
        await self._refresh_shown_lists()
        if ask_claude:
            self.hass.async_create_task(self._ask_claude(ask_claude))

    async def _ask_claude(self, todo: list[tuple[str, str]]) -> None:
        if await self.claude.async_ask(todo):
            await self.async_sync()  # pick up what Claude found
            for listener in self._listeners:
                listener()

    def _already_there(self, rem: dict[str, Any]) -> bool:
        """New arrive-reminder while already in the place, and the user wants it now."""
        if rem["event"] != "arrive" or self.already_there != ALREADY_THERE_NOW:
            return False
        state = self.hass.states.get(self.person)
        return state is not None and state.state in {self._zone_state(z) for z in rem["zones"]}

    def _there_before_its_time(self, rem: dict[str, Any]) -> bool:
        """Already in the place, and the reminder's time ("after 6 pm") begins later today."""
        return (
            rem["event"] == "arrive"
            and self._is_there(rem)
            and opens_today(dt_util.now(), rem.get("days"), rem.get("after", ""), rem.get("before", "")) is not None
        )

    # Days and times ("... on weekdays after 6 pm"). Arriving or leaving counts only on those
    # days and in that window. Arriving earlier the same day is remembered ("opens_at"): the
    # reminder goes off when the window opens if you're still there. Leaving can't be.

    @staticmethod
    def _conditions(parsed: Parsed) -> dict[str, Any]:
        """The days and times a title names, as kept in a reminder; only those it has."""
        found = {"days": list(parsed.days), "after": parsed.after, "before": parsed.before}
        return {k: v for k, v in found.items() if v}

    def _reads_differently(self, known: dict[str, Any], parsed: Parsed | None) -> bool:
        """The rules read this title better than the version that stored it did (an update
        that learned times: "home after 6 pm" used to be the name of a place)."""
        if parsed is None or known["state"] != WAITING or known.get("kind") == "list":
            return False
        old = {k: known[k] for k in ("days", "after", "before") if known.get(k)}
        return (known["place"], known["event"], old) != (parsed.place, parsed.event, self._conditions(parsed))

    @staticmethod
    def _counts_now(rem: dict[str, Any]) -> bool:
        return counts_now(dt_util.now(), rem.get("days"), rem.get("after", ""), rem.get("before", ""))

    def _is_there(self, rem: dict[str, Any]) -> bool:
        """The person is in one of the reminder's zones (or was, before a GPS dropout)."""
        return self._where is not None and self._where in {self._zone_state(z) for z in rem["zones"]}

    @callback
    def _arrived(self, uid: str, rem: dict[str, Any]) -> None:
        """At the place: remind now, or when its time comes later today, or not this time."""
        rem.pop("opens_at", None)
        if self._counts_now(rem):
            rem["state"] = FIRING
            self.hass.async_create_task(self._fire(uid))
        elif opens := opens_today(dt_util.now(), rem.get("days"), rem.get("after", ""), rem.get("before", "")):
            rem["opens_at"] = dt_util.as_utc(opens).isoformat()

    @callback
    def _on_todo_change(self, event: Event) -> None:
        self.hass.async_create_task(self.async_sync())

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
        new = event.data.get("new_state")
        if new is None or new.state in NOT_A_PLACE:
            return  # keep the last real place until the phone is back
        before, self._where = self._where, new.state
        if before is None or before == new.state:
            return
        self.hass.async_create_task(self._handle_move(before, new.state))

    async def _handle_move(self, before: str, now_at: str) -> None:
        """Fetch the newest tasks first, so one said just before arriving counts too."""
        await self.async_refresh()
        for zone_name in list(self._list_shown):
            if zone_name != now_at:  # left the place: its list comes back on the next arrival
                await self._clear_list(zone_name)
        await self._arrive_list(now_at)
        for uid, rem in self.reminders.items():
            if rem.get("kind") == "list" or rem["state"] != WAITING or not rem["zones"]:
                continue
            names = {self._zone_state(z) for z in rem["zones"]}
            arrived = now_at in names and before not in names
            left = before in names and now_at not in names
            if now_at not in names:
                rem.pop("opens_at", None)  # left before its time came
            if rem["event"] == "arrive" and arrived:
                self._arrived(uid, rem)
            elif rem["event"] == "leave" and left and self._counts_now(rem):
                rem["state"] = FIRING
                self.hass.async_create_task(self._fire(uid))
        await self._drop_stale_notices()
        self._save()

    @callback
    def _on_tick(self, now: datetime) -> None:
        for uid, rem in self.reminders.items():
            if rem["state"] == FIRING and rem["next_at"] and dt_util.parse_datetime(rem["next_at"]) <= now:
                held = self._next_repeat(now, rem)
                if held != now:  # due during quiet hours (e.g. HA was down): wait for the morning
                    rem["next_at"] = held.isoformat()
                    self._save()
                    continue
                rem["next_at"] = None  # _fire sets the next one; avoids double fires
                self.hass.async_create_task(self._fire(uid))
            elif (
                rem["state"] == WAITING
                and rem.get("opens_at")
                and dt_util.parse_datetime(rem["opens_at"]) <= now
                and self._is_there(rem)
            ):  # arrived earlier, still there, and now it's time (you chose it: quiet hours don't hold it)
                del rem["opens_at"]
                rem["state"] = FIRING
                self.hass.async_create_task(self._fire(uid))
        if self._where and self._list_due(self._where, now):
            self.hass.async_create_task(self._show_list_if_due(self._where, now))
        if self._where and self.place_opts.slot_due(self._where, dt_util.as_local(now)):
            self.place_opts.mark_slot(self._where, dt_util.as_local(now))  # now, so the next tick skips it
            self.hass.async_create_task(self._show_list_at_set_time(self._where, now))
        # The todo entity only changes state when its open count does, so also
        # re-read it now and then (catches edits and renames), and now and then
        # have Google fetched again (refresh_seconds option). The 2 s slack keeps a
        # 30 s setting on every 30 s tick instead of every other one.
        if self._last_refresh is None or now - self._last_refresh >= self.refresh - timedelta(seconds=2):
            self.hass.async_create_task(self.async_refresh())
        elif self._last_sync is None or now - self._last_sync >= RESYNC:
            self.hass.async_create_task(self.async_sync())

    async def async_refresh(self) -> None:
        """Ask the list's integration to fetch from Google now, then sync."""
        self._last_refresh = dt_util.utcnow()
        try:
            await self.hass.services.async_call(
                "homeassistant", "update_entity", {"entity_id": self.lists}, blocking=True
            )
        except Exception as err:  # offline, or the list doesn't support it: use what we have
            self.problems.report("tasks_refresh", f"Couldn't ask Google Tasks for new tasks: {err or type(err).__name__}")
        else:
            self.problems.resolved("tasks_refresh")
        await self.async_sync()

    @callback
    def _on_action(self, event: Event) -> None:
        action: str = event.data.get("action", "")
        if action.startswith(ACTION_DONE):
            self.hass.async_create_task(self.async_done(action.removeprefix(ACTION_DONE)))
        elif action.startswith(ACTION_LIST_DONE):
            self.hass.async_create_task(self.async_list_done(action.removeprefix(ACTION_LIST_DONE)))
        elif action.startswith(ACTION_LIST_LATER):
            self.hass.async_create_task(self.async_list_later(action.removeprefix(ACTION_LIST_LATER)))
        elif action.startswith(ACTION_ZONE_USE):
            self.hass.async_create_task(self._zone_from_search(action.removeprefix(ACTION_ZONE_USE)))
        elif action.startswith(ACTION_ZONE_HERE):
            self.hass.async_create_task(self._zone_here(action.removeprefix(ACTION_ZONE_HERE)))
        elif action.startswith(ACTION_SNOOZE):
            self.hass.async_create_task(self.async_snooze(action.removeprefix(ACTION_SNOOZE)))

    async def async_snooze(self, uid: str) -> bool:
        """Remind again after the snooze time (and take it off the phone till then). False if unknown."""
        rem = self.reminders.get(uid)
        if not rem:
            await self._reclear(f"nudge-{uid}")
            return False
        rem["state"] = FIRING
        rem["next_at"] = (dt_util.utcnow() + self.snooze).isoformat()
        self._save()
        await self._clear(uid)
        return True

    async def async_done(self, uid: str) -> bool:
        """Tick a reminder off here, on the phone and in its task list. False if unknown."""
        if uid not in self.reminders:
            await self._reclear(f"nudge-{uid}")
            return False
        rem = self.reminders.pop(uid)
        self._finishing.add(uid)
        self._save()
        await self._clear(uid)
        await self._complete({uid: rem})
        return True

    async def _complete(self, rems: dict[str, dict[str, Any]]) -> None:
        """Tick tasks off in their lists, one at a time, trying again if a list doesn't answer.

        They are out of self.reminders already. One that keeps failing goes back in, and the
        phone says so.
        """
        self._finishing.update(rems)
        failed: dict[str, dict[str, Any]] = {}
        try:
            for uid, rem in rems.items():
                if await self._complete_one(uid, rem.get("list", self.todo)):
                    _LOGGER.info("Ticked off %r", rem["text"])
                else:
                    failed[uid] = rem
                self._finishing.discard(uid)
        finally:
            self._finishing.difference_update(rems)
        if failed:
            self.reminders.update(failed)
            self._save()
            tasks = ", ".join(f"\u201c{rem['text']}\u201d" for rem in failed.values())
            self.problems.report(
                "complete", f"Couldn't tick off {tasks} in your task list, so it's still open. Try again in a minute.", notify=True
            )
        else:
            self.problems.resolved("complete")

    async def _complete_one(self, uid: str, lst: str) -> bool:
        for wait in COMPLETE_RETRIES:
            await asyncio.sleep(wait)
            try:
                await self.hass.services.async_call(
                    "todo", "update_item", {"item": uid, "status": "completed"}, target={"entity_id": lst}, blocking=True
                )
            except Exception as err:  # Google offline, timed out, ...
                _LOGGER.info("Ticking off %s in %s failed: %s", uid, lst, err or type(err).__name__)
            else:
                return True
        return False

    async def async_find_task(self, uid: str) -> tuple[str, str] | None:
        """(title, list) of an open task in any of the lists read; None if it isn't there."""
        for lst in self.lists:
            for item in await self._read_list(lst) or []:
                if item["uid"] == uid:
                    return item.get("summary", ""), lst
        return None

    async def async_move_to_place(self, uid: str, zone_name: str | None) -> str:
        """Give a task a zone by renaming it "<task> at <zone>" in the list, so it goes on
        that zone's to-do list (Google Tasks stays the one place it lives). No zone: back
        to a plain task. Returns the new title; ValueError if Nudge wouldn't read it so."""
        rem = self.reminders.get(uid)
        if rem is not None and rem.get("kind") != "list":
            raise ValueError(f"“{rem['summary']}” is a reminder; change its place in the task itself")
        if rem is not None:
            text, lst = rem["text"], rem.get("list", self.todo)
        elif (found := await self.async_find_task(uid)) is not None:
            text, lst = found
        else:
            raise ValueError(f"No open task with id {uid}")
        text = text.strip().rstrip(".!")
        if not zone_name:
            if rem is not None and rem.get("list_zone"):
                raise ValueError(f"“{text}” is on a zone's own list; it can only move to another zone")
            new = text
        else:
            zones = self._zones()
            zone_id = next((z for z in zones if self._zone_state(z).lower() == zone_name.lower()), None)
            if zone_id is None:
                raise ValueError(f"There's no zone called {zone_name}")
            new = f"{text} at {'home' if zone_id == 'zone.home' else zones[zone_id]}"
            item = parse_list_item(new)
            if item is None or zone_id not in match_zones(item.place, zones):
                raise ValueError(f"Nudge wouldn't read “{new}” as a to-do at {zone_name}; rename the task first")
        await self.hass.services.async_call(
            "todo", "update_item", {"item": uid, "rename": new}, target={"entity_id": lst}, blocking=True
        )
        _LOGGER.info("Task %s renamed to %r (%s)", uid, new, f"to-do at {zone_name}" if zone_name else "no place")
        await self.async_sync()
        return new

    async def async_pick_label(self, kind: str, uid: str, name: str | None) -> str | None:
        """Put a task in a project or category ("" or None: none). ValueError if it isn't open."""
        if uid not in self.reminders and await self.async_find_task(uid) is None:
            raise ValueError(f"No open task with id {uid}")
        result = self.labels[kind].pick(uid, name)
        _LOGGER.info("Task %s: %s %s", uid, kind, result or "none")
        self._save()  # the screen shows it
        return result

    async def async_save_label(self, kind: str, name: str, aliases: list[str] | None) -> None:
        """Add a project or category, or change what else it's called; then re-read the titles."""
        label = self.labels[kind].save_label(name, aliases)
        also = self.labels[kind].aliases.get(label)
        _LOGGER.info("Saved %s %r, also called: %s", kind, label, ", ".join(also) if also else "nothing else")
        await self.async_sync()

    async def async_delete_label(self, kind: str, name: str) -> None:
        """Remove a project or category. Its tasks stay, without the label."""
        label = self.labels[kind].delete_label(name)
        _LOGGER.info("Deleted %s %r", kind, label)
        await self.async_sync()

    def task_labels(self) -> dict[str, dict[str, str]]:
        """uid -> {"project", "category", "text"} for the tasks that have any (text: without the label)."""
        result: dict[str, dict[str, str]] = {}
        for uid in dict.fromkeys([*self.said_labels, *(u for labels in self.labels.values() for u in labels.items)]):
            said = self.said_labels.get(uid)
            row = {
                kind: name
                for kind, labels in self.labels.items()
                if (name := labels.of(uid, said.name if said and said.kind == kind else None))
            }
            if said and row.get(said.kind) == said.name:
                rem = self.reminders.get(uid)
                row["text"] = rem["text"].replace(f" {said.said}", "") if rem else said.text
            if row:
                result[uid] = row
        return result

    async def async_label_tasks(self, name: str) -> list[str]:
        """The open tasks in a project or category, without the label (read out by voice)."""
        rows = {uid: row for uid, row in self.task_labels().items() if name in (row.get(PROJECT), row.get(CATEGORY))}
        texts: list[str] = []
        for uid, row in rows.items():
            if "text" in row:
                texts.append(row["text"])
            elif uid in self.reminders:
                texts.append(self.reminders[uid]["text"])
            elif found := await self.async_find_task(uid):
                texts.append(found[0])
        return texts

    # -- notifications ---------------------------------------------------

    async def _fire(self, uid: str) -> None:
        rem = self.reminders.get(uid)
        if not rem:
            return
        cfg = PRIORITY[rem["priority"]]
        repeat = self.repeat[rem["priority"]]
        rem["count"] += 1
        rem["next_at"] = self._next_repeat(dt_util.utcnow() + timedelta(minutes=repeat), rem).isoformat() if repeat else None
        self._save()

        where = "Arrived at" if rem["event"] == "arrive" else "Leaving"
        place = "home" if rem["place"] == "home" else rem["place"].title()
        snooze_min = int(self.snooze.total_seconds() // 60)
        data: dict[str, Any] = {
            "tag": f"nudge-{uid}",
            "channel": cfg["channel"],
            "importance": cfg["importance"],
            "vibrationPattern": cfg["vibration"],
            "ttl": 0,
            "priority": "high",
            "notification_icon": "mdi:map-marker-alert",
            **self._opens(f"item/{quote(uid, safe='')}"),
            "actions": [
                {"action": f"{ACTION_DONE}{uid}", "title": "✅ Done"},
                {"action": f"{ACTION_SNOOZE}{uid}", "title": f"⏰ {snooze_min} min"},
            ],
        }
        if rem["priority"] == "urgent":
            data["sticky"] = True
        title = f"📍 {where} {place}" + (f" · reminder {rem['count']}" if rem["count"] > 1 else "")
        await self._notify({"title": title, "message": rem["text"], "data": data})

    async def _tell_already_there(self, uid: str) -> None:
        """Say that a reminder made while you're there comes at its time, not on an arrival.
        Same tag as the reminder itself, so that replaces it."""
        rem = self.reminders.get(uid)
        if not rem or rem["state"] != WAITING or "opens_at" not in rem:
            return
        rem["told"] = True
        self._save()
        there = "home" if rem["place"] == "home" else f"at {rem['place'].title()}"
        await self._notify(
            {
                "title": f"📍 You're already {there}",
                "message": f"I'll remind you at {clock_label(rem['after'])}: {rem['text']}",
                "data": {
                    "tag": f"nudge-{uid}",
                    "channel": PRIORITY["normal"]["channel"],
                    "importance": PRIORITY["normal"]["importance"],
                    "vibrationPattern": PRIORITY["normal"]["vibration"],
                    "ttl": 0,
                    "priority": "high",
                    "notification_icon": "mdi:map-marker-alert",
                    **self._opens(f"item/{quote(uid, safe='')}"),
                    "actions": [{"action": f"{ACTION_DONE}{uid}", "title": "✅ Done"}],
                },
            }
        )

    async def _drop_stale_notices(self) -> None:
        """You left before the time came (or the task changed): "I'll remind you at 6" isn't true any more."""
        for uid, rem in list(self.reminders.items()):
            if rem.get("told") and "opens_at" not in rem:
                del rem["told"]
                if rem["state"] == WAITING:  # else the reminder itself has taken its place
                    await self._clear(uid)

    def _next_repeat(self, when: datetime, rem: dict[str, Any]) -> datetime:
        """Move a repeat that falls in quiet hours to their end (urgent ones too only if the option says so)."""
        return when if rem["priority"] == "urgent" and not self.quiet_urgent else self._after_quiet(when)

    def _after_quiet(self, when: datetime) -> datetime:
        """when, or the end of quiet hours if it falls inside them."""
        start, end = self.quiet
        if not start or not end or start == end:
            return when
        local = dt_util.as_local(when)
        t = local.time()
        quiet = start <= t < end if start < end else (t >= start or t < end)
        if not quiet:
            return when
        wake = local.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
        if wake <= local:
            wake += timedelta(days=1)
        return dt_util.as_utc(wake)

    # -- place to-do lists ------------------------------------------------

    def _list_items(self, zone_name: str) -> dict[str, dict[str, Any]]:
        """Open list items for the place the person is in (zone friendly name or "home")."""
        return {
            uid: r
            for uid, r in self.reminders.items()
            if r.get("kind") == "list" and zone_name in {self._zone_state(z) for z in r["zones"]}
        }

    # When a list shows: on arrival the visit gets a due time (now, or after the zone's delay,
    # moved out of quiet hours); the tick shows it once due, if the person is still there,
    # the list isn't empty and (for "once a day" zones) it hasn't shown yet today.

    async def _arrive_list(self, zone_name: str) -> None:
        self.place_opts.visits.clear()  # one place at a time: leaving drops a list not shown yet
        if zone_name == "not_home":
            self.place_opts.save()
            return
        # Set times before arrival don't count: arriving shows the list the usual way.
        self.place_opts.mark_slot(zone_name, dt_util.now())
        delay = self.place_opts.get(zone_name)["delay"]
        now = dt_util.utcnow()
        due = self._after_quiet(now + timedelta(minutes=delay)) if delay else now
        self.place_opts.visits[zone_name.lower()] = {"due": due.isoformat(), "later": False}
        self.place_opts.save()
        _LOGGER.debug("At %s: its to-do list is due %s", zone_name, due)
        await self._show_list_if_due(zone_name, now)

    def _list_due(self, zone_name: str, now: datetime) -> bool:
        visit = self.place_opts.visits.get(zone_name.lower())
        return bool(visit and visit["due"] and dt_util.parse_datetime(visit["due"]) <= now)

    async def _show_list_if_due(self, zone_name: str, now: datetime | None = None) -> None:
        if not self._list_due(zone_name, now or dt_util.utcnow()):
            return
        visit = self.place_opts.visits[zone_name.lower()]
        visit["due"] = None  # shown (or skipped) once per visit
        self.place_opts.save()
        if not self._list_items(zone_name):
            return
        today = dt_util.now().date()
        if self.place_opts.get(zone_name)["daily"] and not visit["later"] and self.place_opts.shown_today(zone_name, today):
            _LOGGER.debug("%s's to-do list already showed today", zone_name)
            return
        await self._post_list(zone_name)
        self.place_opts.mark_shown(zone_name, today)

    async def _show_list_at_set_time(self, zone_name: str, now: datetime) -> None:
        """A set time (e.g. 10:00) while there: the list again, unless it's empty or quiet hours."""
        if self._after_quiet(now) != now:
            _LOGGER.debug("%s's set time falls in quiet hours: skipped", zone_name)
            return
        items = self._list_items(zone_name)
        if not items:
            _LOGGER.debug("%s's set time: nothing on its list", zone_name)
            return
        _LOGGER.info("Set time at %s: showing its %d to-do(s)", zone_name, len(items))
        await self._post_list(zone_name)

    async def async_list_later(self, zone_name: str) -> None:
        """Later: take the list off the phone, and show it again in an hour if still there."""
        await self._clear_list(zone_name)
        if (self._where or "").lower() != zone_name.lower():
            return
        due = self._after_quiet(dt_util.utcnow() + timedelta(minutes=LIST_LATER_MINUTES))
        self.place_opts.visits = {zone_name.lower(): {"due": due.isoformat(), "later": True}}
        self.place_opts.save()

    def place_options(self) -> dict[str, dict[str, Any]]:
        """Every zone's list timing, by the name the person's state shows there."""
        names = {self._zone_state(z) for z in self._zones()}
        return {name: self.place_opts.get(name) for name in sorted(names) if name}

    async def async_set_place_options(
        self, zone_name: str, delay: int | None, daily: bool | None, times: list[str] | None = None
    ) -> dict[str, Any]:
        current = self.place_opts.set(zone_name, delay, daily, times)
        self.place_opts.mark_slot(zone_name, dt_util.now())  # a time already past today waits for tomorrow
        _LOGGER.info(
            "To-do list timing for %s: after %s min, once a day: %s, set times: %s",
            zone_name, current["delay"], current["daily"], ", ".join(current["times"]) or "none",
        )
        self._save()  # the screen shows the new timing
        return current

    async def _post_list(self, zone_name: str, silent: bool = False) -> None:
        """One notification per visit with everything still on that place's list."""
        items = self._list_items(zone_name)
        if not items:
            return
        self._list_shown[zone_name] = set(items)
        place = "Home" if zone_name == "home" else zone_name
        texts = [r["text"] for r in items.values()]
        opens = self._opens(f"list/{quote(zone_name, safe='')}")
        await self._notify(
            {
                "title": f"📋 At {place}: {len(texts)} to-do{'s' if len(texts) > 1 else ''}",
                "message": "\n".join(f"• {t}" for t in texts),
                "data": {
                    "tag": f"nudge-list-{zone_name}",
                    "channel": PRIORITY["normal"]["channel"],
                    "alert_once": silent,
                    "notification_icon": "mdi:format-list-checks",
                    **opens,
                    "actions": [
                        {"action": f"{ACTION_LIST_DONE}{zone_name}", "title": "✅ All done" if len(texts) > 1 else "✅ Done"},
                        {"action": f"{ACTION_LIST_LATER}{zone_name}", "title": f"⏰ {LIST_LATER_MINUTES // 60} h"},
                        {"action": "URI", "title": "📋 Open", "uri": opens["clickAction"]},
                    ],
                },
            }
        )

    async def _clear_list(self, zone_name: str) -> None:
        self._list_shown.pop(zone_name, None)
        await self.async_clear_tag(f"nudge-list-{zone_name}")

    async def _refresh_shown_lists(self) -> None:
        """Items ticked off in Google Tasks drop off the notification on the phone."""
        for zone_name, shown in list(self._list_shown.items()):
            now = set(self._list_items(zone_name))
            if not now:
                await self._clear_list(zone_name)
            elif now != shown:
                await self._post_list(zone_name, silent=True)

    async def async_list_done(self, zone_name: str) -> None:
        """All done: tick off everything on that place's list."""
        items = self._list_items(zone_name)
        if not items:
            await self._reclear(f"nudge-list-{zone_name}")
            return
        for uid in items:
            del self.reminders[uid]
        self._finishing.update(items)
        self._save()
        await self._clear_list(zone_name)
        await self._complete(items)

    # -- auto zones ------------------------------------------------------

    async def _ask_where(self, uid: str) -> None:
        """A reminder names a place with no zone: look it up, then ask on the phone."""
        rem = self.reminders.get(uid)
        if not rem or rem["zones"]:
            return
        place = rem["place"]
        other = self._asking_where.get(place)
        if other and other != uid and other in self.reminders and not self.reminders[other]["zones"]:
            # One question per place (its answer fixes every task there), but show it
            # again, now listing this task too, so a new task never arrives silently.
            await self._post_where(other, alert=True)
            return
        self._asking_where[place] = uid
        found = None
        if self.auto_zones:
            home = self.hass.states.get("zone.home")
            lat = (home.attributes.get("latitude") if home else None) or self.hass.config.latitude
            lon = (home.attributes.get("longitude") if home else None) or self.hass.config.longitude
            try:
                found = await places.async_find(self.hass, place, lat, lon, self.zone_search_km)
            except Exception as err:  # offline, rate limited...: fall back to "I'm here now"
                self.problems.report("place_search", f"OpenStreetMap search for {place!r} failed: {err or type(err).__name__}")
                self.claude.record(event="zone_lookup", place=place, error=str(err) or type(err).__name__)
            else:
                self.claude.record(
                    event="zone_lookup",
                    place=place,
                    found=found.label if found else None,
                    distance=places.miles(found.distance_m) if found else None,
                )
        rem["suggestion"] = found.as_dict() if found else None
        self._save()
        await self._post_where(uid)

    async def _post_where(self, uid: str, alert: bool = False) -> None:
        """The "Where is X?" notification, from the stored search result.

        alert=False: re-posted silently (after a restart); True: buzz (a new task)."""
        rem = self.reminders.get(uid)
        if not rem or rem["zones"]:
            return
        place = rem["place"]
        waiting = [rem["text"]] + [
            r["text"] for u, r in self.reminders.items() if u != uid and r["place"] == place and not r["zones"]
        ]
        quoted = [f"\u201c{t}\u201d" for t in waiting]
        tasks = quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1]
        found = places.Found(**rem["suggestion"]) if rem.get("suggestion") else None
        name = _place_name(place)
        actions = [{"action": f"{ACTION_ZONE_HERE}{uid}", "title": "📍 I'm here now"}]
        data: dict[str, Any] = {
            "tag": f"nudge-zone-{uid}",
            "channel": PRIORITY["normal"]["channel"],
            "actions": actions,
            "sticky": True,  # tapping it to look at the map doesn't dismiss the question
            "alert_once": not alert,  # re-posting it after a restart doesn't buzz again
        }
        if found:
            message = (
                f"For {tasks}. Closest match: {found.label}, {places.miles(found.distance_m)} "
                f"from home. Save it as the \u201c{name}\u201d zone? Or pick the spot on the map."
            )
            actions.insert(0, {"action": f"{ACTION_ZONE_USE}{uid}", "title": "✅ Use it"})
        else:
            message = (
                f"For {tasks}: couldn't find \u201c{place}\u201d near home. "
                f"Pick it on the map, or tap \u201cI'm here now\u201d when you're there."
            )
        # Opens the Nudge screen in the app with the map up for this place (the guess
        # pre-pinned). A URI button sends nothing back, so the question stays up to
        # answer afterwards. Android shows 3 buttons max.
        pick = f"/{PANEL_URL}/pick/{uid}"  # a path: the app may drop a ?query
        actions.append({"action": "URI", "title": "🗺️ Pick on map", "uri": pick})
        data["clickAction"] = data["url"] = pick
        await self._notify({"title": f"📍 Where is {name}?", "message": message, "data": data})

    async def _zone_from_search(self, uid: str) -> None:
        rem = self.reminders.get(uid)
        if not rem or not rem.get("suggestion"):
            return
        s = rem["suggestion"]
        await self._make_zone(uid, s["latitude"], s["longitude"], how=f"OpenStreetMap: {s['label']}")

    async def async_set_place(self, uid: str, lat: float, lon: float) -> bool:
        """A spot picked on the Nudge screen's map: save it as the zone for this reminder's place."""
        if uid not in self.reminders:
            return False
        await self._make_zone(uid, lat, lon, how="the spot picked on the map")
        return True

    async def _zone_here(self, uid: str) -> None:
        rem = self.reminders.get(uid)
        if not rem:
            return
        person = self.hass.states.get(self.person)
        lat = person.attributes.get("latitude") if person else None
        lon = person.attributes.get("longitude") if person else None
        if lat is None or lon is None:
            self.claude.record(event="zone_error", place=rem["place"], error="no location for the person")
            await self._notify(
                {
                    "title": "Nudge: couldn't read your location",
                    "message": "Check that location is on in the Home Assistant app, then try again.",
                    "data": {"tag": f"nudge-zone-{uid}-err", "channel": PRIORITY["low"]["channel"]},
                }
            )
            return
        await self._make_zone(uid, lat, lon, how="where you were", fire_now=True)

    async def _make_zone(self, uid: str, lat: float, lon: float, how: str, fire_now: bool = False) -> None:
        rem = self.reminders.get(uid)
        if not rem:
            return
        place = rem["place"]
        if rem["zones"]:  # answered already (other button, or a zone added meanwhile)
            await self.async_clear_tag(f"nudge-zone-{uid}")
            return
        # One tap arrives several times (8 events per tap seen on a real phone), and
        # both buttons may be tapped: only the first makes the zone.
        if place in self._making_zone:
            return
        self._making_zone.add(place)
        try:
            await self._make_zone_once(uid, rem, place, lat, lon, how, fire_now)
        finally:
            self._making_zone.discard(place)

    async def _make_zone_once(
        self, uid: str, rem: dict[str, Any], place: str, lat: float, lon: float, how: str, fire_now: bool
    ) -> None:
        try:
            name = await places.async_create_zone(self.hass, _place_name(place), lat, lon, self.zone_radius)
        except places.ZoneError as err:
            self.claude.record(event="zone_error", place=place, error=str(err))
            self.problems.report(
                "zone_create", f"Couldn't create the \u201c{_place_name(place)}\u201d zone: {err}", notify=True
            )
            return
        self.problems.resolved("zone_create")
        self.claude.record(event="zone_created", place=place, zone=name, how=how, latitude=round(lat, 5), longitude=round(lon, 5))
        _LOGGER.info("Created zone %r for %r (%s)", name, place, how)
        self._asking_where.pop(place, None)
        await self.async_clear_tag(f"nudge-zone-{uid}")
        for _ in range(50):  # the zone entity appears a moment after it is created
            if any(s.name == name for s in self.hass.states.async_all("zone")):
                break
            await asyncio.sleep(0.1)
        await self.async_sync()  # waiting reminders pick up the new zone
        if fire_now:  # you're standing there: remind now instead of on the next arrival
            if self._list_items(name):
                await self._post_list(name)
            for rid, r in self.reminders.items():
                if r.get("kind") != "list" and r["state"] == WAITING and r["event"] == "arrive" and r["place"] == place and r["zones"]:
                    if r.get("after") or r.get("before"):
                        self._arrived(rid, r)  # "... after 6 pm": then, if you're still there
                        continue
                    r["state"] = FIRING
                    self.hass.async_create_task(self._fire(rid))
            self._save()
        await self._notify(
            {
                "title": f"📍 Saved the \u201c{name}\u201d zone",
                "message": f"From {how}. Move or delete it any time in Settings \u2192 Areas, labels & zones \u2192 Zones.",
                "data": {"tag": f"nudge-zone-{uid}-saved", "channel": PRIORITY["low"]["channel"]},
            }
        )

    @staticmethod
    def _opens(path: str) -> dict[str, str]:
        """What a tap on a notification opens in the app: a path on the Nudge screen (iOS: url)."""
        target = f"/{PANEL_URL}/{path}"
        return {"clickAction": target, "url": target}

    async def _clear(self, uid: str) -> None:
        await self.async_clear_tag(f"nudge-{uid}")

    async def async_clear_tag(self, tag: str) -> None:
        """Take a notification off the phone, right away even if the phone is asleep."""
        now = dt_util.utcnow()
        self._cleared_at = {t: at for t, at in self._cleared_at.items() if now - at < RECLEAR_AFTER}
        self._cleared_at[tag] = now
        await self._notify({"message": "clear_notification", "data": {"tag": tag, "ttl": 0, "priority": "high"}})

    async def _reclear(self, tag: str) -> None:
        """A button was tapped on a popup that should be gone: the clear never reached the phone
        (2026-12-19: Done tapped 8 times in 75 minutes on a task the first tap had finished)."""
        at = self._cleared_at.get(tag)
        if at is None or dt_util.utcnow() - at >= RECLEAR_AFTER:
            _LOGGER.info("Button tapped on %s, which is already done: taking it off the phone again", tag)
            await self.async_clear_tag(tag)

    async def _notify(self, payload: dict[str, Any], report: bool = True) -> None:
        try:
            await self.hass.services.async_call("notify", self.notify, payload, blocking=False)
        except Exception as err:
            if report:  # (a failing notification can't be reported by notification)
                self.problems.report("notify", f"Couldn't send to notify.{self.notify}: {err or type(err).__name__}", exc=err)
