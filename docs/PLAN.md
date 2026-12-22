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

## Priorities
Android notification channels (fixed once created, so changes need a new channel name):
Low: quiet, no repeat · Normal: short buzz, 60 min · High: double buzz, 15 min · Urgent: `alarm_stream` (rings through silent/DND), sticky, 5 min.

## Roadmap
- **0.1**: parser, engine, config flow.
- **0.2**: engine tests inside a test Home Assistant; options (repeat times, snooze, "already there": wait for next arrival by default, or fire now); follows renames in Google Tasks; phone picked from the person; "Urgent:" with a colon; state saved on reload. Still to do: first test on the real server and phone.
- **0.2.1**: more phrasings ("next time I'm at", "when I get back", "as I leave", "when I'm leaving", "my apartment", "…tonight"); GPS dropouts ignored; zones added later join waiting reminders; reminders sensor for dashboards.
- **0.2.2**: quiet hours for repeats (default 22:00–07:00, urgent exempt; overdue repeats after downtime wait too); diagnostics download; HACS minimum HA 2024.12.
- **0.2.3**: fetches the chosen Google Tasks list every 5 min and on every arrive/leave (HA itself only every 30 min), so a reminder said just before arriving still fires.
- **0.2.4**: Google Tasks fetched every 2 min instead of 5 (~720-800 API calls a day). First GitHub release (HACS installs releases).
- **0.2.5**: accepts Gemini's rewrites without "I" ("Test Nudge when leaving home", "upon arriving at", "when at the gym", "before leaving the house"). Found in the first real voice test.
- **0.3.0**: optional Claude fallback: tasks the rules can't read are logged, then asked once to Claude Haiku (lowest cost), with a daily cap and a persistent log (diagnostics, sensor, HA log warnings for rule gaps). Rules also strip "over at" / "down at".
- **0.3.1**: Claude prompt tightened (an errand that only names a place, "Go to the store for X", is a plain to-do); answers from an older prompt are re-checked. Found on the first real run: 40 tasks for $0.0035, 2 errands misread.
- **0.3.2**: icon (green pin, red-to-amber arcs, OLED theme) in custom_components/nudge/brand/; fixed duplicate Claude calls (a sync during a running batch re-queued the same tasks: 100 calls for ~43 tasks on day one, ~$0.009); reminders that came from Claude follow its latest answer, so re-checked errands are dropped.
- **0.4.0**: auto zones: unknown places are looked up on OpenStreetMap near home (exact name first, then nearest) and the phone asks "Use it / I'm here now"; either creates a normal HA zone, "I'm here now" also reminds right away. One question per place; all logged; settings for search distance and zone size.
- **0.4.1**: Google Tasks fetched every 30 s by default (option, 30 s minimum; ~2,880 API calls a day); "Where is X?" gets a Map button (opens Google Maps on the phone, question stays up: sticky, URI action) and is shown again after a restart if unanswered.
- **0.4.2**: docs: full setup guide (docs/SETUP.md) with the Google Cloud steps and the snags hit on the first real install; README flow pictures at the top.
- **0.5.0**: place to-do lists ("Batteries at Costco": one notification per arrival listing what's open there, All done / Open list, cleared on leaving or when all ticked off; times and verb phrases are not places); voice through Home Assistant Assist (Nudge registers "add X to my Y list", "remind me to ...", "what's on my Y list" as sentence triggers, matched locally; Gemini sends lists to Google Keep, which HA can't read). Fixed: an on-unload callback that returned a value made reloads log an error.
- **0.5.1**: a new task for a place still waiting on "Where is X?" shows the question again listing every task there (it used to arrive silently, found in a real test); Claude stops queuing once the daily cap is used up (no repeated cap_reached log entries after restarts).
- **0.5.2**: fixed "Use it" / "I'm here now" on Home Assistant 2026.12 (the zone list moved into a ZoneData wrapper; the 2026.10 test harness has the old layout, so this only showed on the real install); one tap delivered 8 times makes one zone; every error or warning now goes to the HA log (rate-limited), Nudge's log and, when it affects you, the phone (problems.py); anthropic imported off the event loop (HA flagged it as blocking).
- **0.6.0**: the Nudge screen in the sidebar (custom panel, plain web component, no build): reminding now with Done/Snooze, needs a place with Pick on map (Leaflet bundled, OSM tiles + Nominatim search, OSM guess pre-pinned), waiting grouped by place, place lists, quick add into the task list. New services nudge.done, nudge.snooze, nudge.set_place (same code as the phone buttons); sensor adds uid, next_at, suggestion, todo_entity, snooze_minutes, zone_radius_m. The screen is optional: Nudge still sets up without a frontend (tests).
- **0.6.1**: the phone's "Where is X?" question has **Pick on map** (replaces the Google Maps button, found in the first real use: the map picker was only on the screen); it and a tap on the notification open /nudge?pick=<uid>, which opens the map for that place. Also offered when nothing was found.
- **0.6.2**: the map works inside Home Assistant (Leaflet's CSS was added via a document-wide lookup that can't see into HA's nested shadow roots, so tiles were scattered); "Jean's House" no longer shows as "Jean'S House". The preview page now nests the panel in shadow roots like HA does.
- **0.6.3**: Google-like map: MapLibre GL 5.24.1 (bundled, BSD-3) with OpenFreeMap's Liberty style (free, no key, no limits) instead of Leaflet + OSM raster tiles; flat buildings, no rotation; the zone drawn as a polygon. Google Maps itself was considered: free at this use, but needs an API key on a billing-enabled Google Cloud project. CARTO Voyager now needs a key too.
- **0.6.4**: buildings show flat at street level too (Liberty draws flat buildings only up to zoom 14 and 3D above; 0.6.3 hid the 3D layer, so close up there were none).
- **0.6.5**: the three count boxes at the top are filters: tap one to show only that group (highlighted), tap again for everything (Sam tapped "Waiting" and nothing happened). "Waiting for a place" renamed "Waiting" (it counts reminders waiting for you to arrive or leave).
- **0.6.6**: swipe a reminder left or right to tick it off (past ~35% of the width; a shorter swipe snaps back), with **Undo** on the Done toast (reopens the task in the list; Nudge reads it again within seconds). The screen now redraws only when a Nudge sensor changes, not on every HA state change (that would cut swipes and taps short).
- **0.6.7**: the notification's Pick on map and a tap on it open /nudge/pick/<uid> (a path; the app may drop a ?query, and tapping didn't open Nudge); an already-answered link just shows the screen. A "Where is X?" question whose place has a zone is cleared again on the next sync and after a restart (a map-picked zone's clear never reached the phone once).
- **0.6.8**: a **To-do** section on the Nudge screen (and a fourth count box): the tasks in the list that have no place, read with HA's todo/item/list, sorted by due date (overdue red, today amber, undated last), 8 shown with Show all; tick or swipe completes the task in the list (todo.update_item), with Undo. Re-read when the list's open count changes.
- **0.7.0**: zone to-do lists show **after N minutes there** (per zone, set with the ⏱ button on the screen or `nudge.set_place_options`; defaults Home 20 min once a day, Work 20 min, shops on arrival; leaving sooner sends nothing; quiet hours hold a delayed one; the visit survives a restart, kept in its own store `nudge.<entry>.places`). The list notification is "📋 At X: n to-dos" with All done, **⏰ 1 h** (again in an hour if still there) and **Open** (the Nudge screen, not Google Tasks). A plain task gets a zone from the screen (`nudge.move_to_place` renames it "… at Zone" in the list, checked against the parser first). To-do section: Overdue / Today / Upcoming / No date, copies merged into one row, tap for due date / zone / merge, "Clear overdue more than 60 days" with Undo.
- **0.7.1**: the Nudge screen has two tabs in its top bar, **Reminders** (reminding now, needs a place, waiting) and **To-do** (place to-dos, plain to-dos), each with its own two count boxes; the last tab is remembered per device; /nudge/todo opens the To-do tab (the list notification's Open goes there, pick links go to Reminders). Fixed: hassfest rejected the move_to_place description ("<task>" read as HTML).
- **0.8.0**: more lists: besides the main list Nudge reads the HA to-do lists named after a zone (option "Also read these lists" to choose; re-checked on every sync, so lists that load late still count). Everything on a zone's list is that zone's to-do, exactly that zone (not every zone containing the word); a "when I…" task there is still a reminder; done/undo/rename go to the item's own list. Categories (Errands, Chores, Calls, Shopping, Work, or new) per task, kept in Nudge's store `nudge.<entry>.categories` (`nudge.set_category`), forgotten when the task is done. To-do tab **Sort by** Due date / Place / Category. Google Keep was looked at and left out: no API for personal accounts, and the only add-on needs a full-account master token.
- **0.8.1**: the Claude fallback asks once per wording, not once per task: copies of a repeating task ("feed Lily" twice on 2026-12-13) reuse the cached answer.
- **0.9.0**: **set times** per zone (⏱ sheet or `nudge.set_place_options` `times`, up to 6, e.g. 10:00 and 14:00): while you are there and its list isn't empty, the list shows again at each time. Not in quiet hours; times before arrival don't count; a time missed by a restart shows within 30 min. Kept in the places store (`slots` = last time handled per zone).
- **0.10.0**: **projects**, next to categories: said at the end or start of a title ("... in garden planner"), matched loosely (label_match.py: names squashed to letters and digits, difflib ratio >= 0.82, both kinds plus their "also called" names; labels.py keeps names, aliases and hand picks). Matched on every read, never written to Google, so a new alias applies to old tasks. The place rules read the title without a label said after the place. Projects tab, sort by project, `nudge.set_project` / `save_label` / `delete_label`; a labelled plain task isn't sent to Claude. **Popups**: a tap opens /nudge/item/<uid> or /nudge/list/<zone> with that card outlined (it opened HA's home page); clears are sent high priority; a button tapped on a popup that should be gone clears it again (2026-12-19: a lost clear, Done tapped 8 times in 75 minutes with nothing happening); ticking off is awaited, retried (0, 3, 15 s) and reported if it fails, and a sync meanwhile no longer picks the task up again.
- **0.11.0** (now): **days**: "…when I get to work on weekdays", "…at the weekend", "…every Monday and Thursday", "…, weekdays only", "On Mondays, remind me to …". Arriving or leaving on another day doesn't count (the reminder keeps waiting; "already there" too). Needs a word like on/every/at the/only, so "TGI Fridays" stays a place; the part of the day ("Thursday nights") is dropped like "tonight". Shown on the Nudge screen ("on arrival, weekdays") and in Assist's answer. Option **Quiet hours for urgent reminders too** (off by default). CI also runs the tests inside a test Home Assistant (before, only the parser tests ran).
- **0.6.x**: review the Claude log for rule gaps and fold them into the rules.
- **Later**: times of day ("…when I get home after 6 pm"), Bluetooth/Wi-Fi triggers (car connected), watch tile.
