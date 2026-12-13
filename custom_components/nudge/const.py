"""Constants for Nudge."""

from datetime import timedelta

DOMAIN = "nudge"

CONF_TODO = "todo_entity"
CONF_PERSON = "person"
CONF_NOTIFY = "notify_service"

# Options (Settings > Devices & services > Nudge > Configure).
CONF_ALREADY_THERE = "already_there"
CONF_SNOOZE = "snooze_minutes"
CONF_REPEAT = "repeat_{}"  # .format(priority), minutes, 0 = remind once
DEFAULT_SNOOZE = 15

ACTION_DONE = "NUDGE_DONE::"
ACTION_SNOOZE = "NUDGE_SNOOZE::"
TICK = timedelta(seconds=30)
RESYNC = timedelta(minutes=2)

# "repeat" is the default minutes between nags (None = once); users can
# change it in the options.
# Android keeps a channel's sound and vibration from the first notification
# sent on it. Change one here? Rename the channel too, or Android ignores it.
PRIORITY = {
    "low": {"channel": "Nudge low", "importance": "low", "repeat": None, "vibration": "0"},
    "normal": {"channel": "Nudge normal", "importance": "default", "repeat": 60, "vibration": "0, 200"},
    "high": {"channel": "Nudge high", "importance": "high", "repeat": 15, "vibration": "0, 250, 150, 250"},
    # alarm_stream is the Companion app's special channel: it rings like an
    # alarm, even on silent or Do Not Disturb.
    "urgent": {"channel": "alarm_stream", "importance": "max", "repeat": 5, "vibration": "0, 800, 300, 800, 300, 800"},
}
