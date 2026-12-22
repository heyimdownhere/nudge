"""Constants for Nudge."""

from datetime import timedelta

DOMAIN = "nudge"

CONF_TODO = "todo_entity"
CONF_PERSON = "person"
CONF_NOTIFY = "notify_service"

# Options (Settings → Devices & services → Nudge → Configure)
CONF_SNOOZE = "snooze_minutes"
CONF_ALREADY_THERE = "already_there"
ALREADY_THERE_NEXT = "next"  # "when I get home" said at home: wait for the next arrival
ALREADY_THERE_NOW = "now"  # ...or remind right away
DEFAULT_SNOOZE = 15
# Quiet hours: repeats that fall in this window wait until it ends (urgent ones
# still ring). Same start and end = no quiet hours.
# Claude fallback for tasks the rules can't read (see claude.py). No key = off.
CONF_CLAUDE_KEY = "claude_api_key"
CONF_CLAUDE_CAP = "claude_daily_cap"
DEFAULT_CLAUDE_CAP = 100  # calls a day; ~$0.0001 each with Claude Haiku
CONF_QUIET_START = "quiet_start"
CONF_EXTRA_LISTS = "extra_lists"  # more to-do lists to read (default: the ones named after a zone)
CONF_QUIET_END = "quiet_end"
DEFAULT_QUIET_START = "22:00:00"
DEFAULT_QUIET_END = "07:00:00"
CONF_QUIET_URGENT = "quiet_urgent"  # True: urgent repeats wait out quiet hours too (default: they ring)


def conf_repeat(priority: str) -> str:
    """Option key for a priority's repeat interval in minutes (0 = no repeat)."""
    return f"repeat_{priority}"


ACTION_DONE = "NUDGE_DONE::"
ACTION_SNOOZE = "NUDGE_SNOOZE::"
ACTION_LIST_DONE = "NUDGE_LIST_DONE::"  # tick off everything on a place's list
ACTION_LIST_LATER = "NUDGE_LIST_LATER::"  # show a place's list again in LIST_LATER if still there
LIST_LATER_MINUTES = 60
ACTION_ZONE_USE = "NUDGE_ZONE_USE::"  # use the place found on OpenStreetMap
ACTION_ZONE_HERE = "NUDGE_ZONE_HERE::"  # save where the person is now

# Ticking a task off in its list is tried again after these waits (Google times out now and then).
COMPLETE_RETRIES = (0, 3, 15)  # seconds
# A tap on a popup that should be gone takes it off the phone again, at most this often per
# popup: one tap can arrive several times.
RECLEAR_AFTER = timedelta(seconds=5)

# Auto zones (see places.py)
CONF_AUTO_ZONES = "auto_zones"
CONF_ZONE_SEARCH_KM = "zone_search_km"
CONF_ZONE_RADIUS = "zone_radius_m"
DEFAULT_ZONE_SEARCH_KM = 30
DEFAULT_ZONE_RADIUS = 150
TICK = timedelta(seconds=30)
RESYNC = timedelta(minutes=2)  # re-read Home Assistant's copy of the list (no API call)
# Home Assistant's Google Tasks integration only fetches from Google every 30
# minutes. Nudge asks it to fetch the chosen list (1 Google API call) every
# refresh_seconds (option) and whenever the person arrives or leaves somewhere.
# Default and floor: Nudge's clock ticks every 30 s, and each fetch is one Google
# API call (30 s = ~2,880 a day of the free 50,000).
CONF_REFRESH_SECONDS = "refresh_seconds"
DEFAULT_REFRESH_SECONDS = 30
MIN_REFRESH_SECONDS = 30

# Android keeps a channel's sound and vibration from the first notification
# sent on it. Change one here? Rename the channel too, or Android ignores it.
# "repeat" is the default interval in minutes (0 = once); users can change it in the options.
PRIORITY = {
    "low": {"channel": "Nudge low", "importance": "low", "repeat": 0, "vibration": "0"},
    "normal": {"channel": "Nudge normal", "importance": "default", "repeat": 60, "vibration": "0, 200"},
    "high": {"channel": "Nudge high", "importance": "high", "repeat": 15, "vibration": "0, 250, 150, 250"},
    # alarm_stream is the Companion app's special channel: it rings like an
    # alarm, even on silent or Do Not Disturb.
    "urgent": {"channel": "alarm_stream", "importance": "max", "repeat": 5, "vibration": "0, 800, 300, 800, 300, 800"},
}
PANEL_URL = "nudge"  # the Nudge screen in the sidebar: /nudge
