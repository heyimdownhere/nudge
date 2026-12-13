# Nudge: plan

## Goal
A reminder system that's quick, easy and light, with good UI/UX first:
- **Location reminders** (key feature): home, work, the train, the gym, anywhere with a zone.
- **Voice through Google Assistant / Gemini** (must have): "remind me to X when I get home".
- **Follow-ups**: keeps reminding until marked done.
- **Priorities**: different vibrations and sounds.

## Why Home Assistant, not a standalone app
Home Assistant already has the hard parts: zones on a map, arrive/leave detection from the Companion app, actionable notifications, per-channel vibration, alarm-style alerts and Wear OS. A standalone app would rebuild all of that.

Trade-offs: reminders need the HA server up and reachable from outside; quick add in the HA UI is weak (voice covers most of it).

## Voice: Gemini → Google Tasks → Nudge
Tested 2026-12-12: "remind me to buy milk when I get home" makes Gemini save a task titled **"Buy milk when I get home"** in *My Tasks* with no date. The place stays in the title, so Nudge only needs to parse the title.

Flow:
1. Gemini saves the task to Google Tasks.
2. HA's Google Tasks integration exposes the list as a `todo` entity.
3. Nudge reads open tasks (on change and every 2 min), parses titles with a place, and leaves the rest alone.
4. When the person enters (or leaves) a matching zone, Nudge notifies and repeats per priority.
5. ✅ Done marks the Google task complete. Completing it in Google Tasks clears the reminder.

Fallbacks if Gemini changes behaviour: phrase as "add … to my tasks"; or use HA Assist with Gemini as its conversation agent.

## Places
- `home` → `zone.home`.
- Others match any zone whose name or id contains the word or a synonym (work/office, gym, train/station). All train stations = one "train" place.
- Unknown place → a notice asking for a zone; the reminder starts working once the zone exists.

## Already there
A new "when I get home" reminder (or one whose zone was just added) while the person is already in that zone fires **straight away** by default, titled "📍 At home": you're where the reminder is for, so waiting until the next arrival would mostly mean forgetting. Option: "Wait until I next arrive". "When I leave…" reminders always wait for an actual leave. Reminders already known (e.g. after a restart) aren't re-checked, so nothing fires twice.

## Settings (options flow)
Setup asks only for the task list, person and phone. Configure changes the phone, "already there", repeat minutes per priority (0 = once) and the snooze length. Read live, so no reload. The list and person identify the entry, so they stay fixed.

## Priorities
Android notification channels (fixed once created, so changes need a new channel name):
Low: quiet, no repeat · Normal: short buzz, 60 min · High: double buzz, 15 min · Urgent: `alarm_stream` (rings through silent/DND), sticky, 5 min. Repeat times are defaults; change them under Configure.

## Roadmap
- **0.1**: parser, engine, config flow.
- **0.2** (now): "already there" handling (fires straight away by default, option to wait) ✓; options flow for phone, repeat times and snooze ✓; still to do: test on the real server.
- **0.3**: quick-add dashboard card (`milk @tesco !!`), a list of waiting reminders with their places.
- **Later**: time windows ("only weekdays"; also quiet hours so urgent repeats don't ring at night), Bluetooth/Wi-Fi triggers (car connected), Assist intent as a second voice route, watch tile.
