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


def conf_repeat(priority: str) -> str:
    """Option key for a priority's repeat interval in minutes (0 = no repeat)."""
    return f"repeat_{priority}"


ACTION_DONE = "NUDGE_DONE::"
ACTION_SNOOZE = "NUDGE_SNOOZE::"
TICK = timedelta(seconds=30)
RESYNC = timedelta(minutes=2)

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
