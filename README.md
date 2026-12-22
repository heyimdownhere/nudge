<img src="docs/icon.png" alt="Nudge icon" width="96" align="right">

# Nudge

**Location reminders and place to-do lists for Home Assistant, set by voice, that nag you until they're done.**

Nudge does three things, all straight from your Google Tasks:

| | You add | Nudge does |
|---|---|---|
| **Reminders** | "Buy milk **when I get home**" | Reminds you when you arrive (or leave), and keeps at it until you tap **Done** |
| **Projects** | "Add a dark mode **in garden planner**" | Puts the task in that project on the Nudge screen, however you say the name |
| **Place to-do lists** | "Batteries **at Costco**", "Fix the door **at home**" | One notification with everything still open there: when you arrive, or after you've been there a while (Home: 20 min, once a day), until it's all ticked off |

**Add them however you like; Nudge can add them itself.**
- **Say it to Nudge** through Home Assistant's own assistant: *"Add batteries to my Costco list"*, *"Remind me to call Mike when I get to work"*, *"What's on my Costco list?"*. Nudge writes the task into Google Tasks for you and answers out loud.
- **Say it to Google / Gemini:** *"Remind me to buy milk when I get home"*. Gemini saves it to Google Tasks and Nudge picks it up within 30 seconds.
- **Type it** in the Google Tasks app, on any device.

Ticking a task off anywhere (in Google Tasks, or with **✅ Done** / **✅ All done** on the notification) clears it everywhere.

## What it looks like
On your phone, Nudge notifications have buttons, so you never need to open anything. The **Nudge** screen in Home Assistant (in the phone app and in a browser on your computer) shows everything at once.

![Two phones. Left: the notification shade with three Nudge notifications: "At Home, reminder 2: Take the bins out" with Done and 15 min buttons; "At Costco: 3 to-dos" with All done, 1 h and Open; "Where is Maple Street Library?" with Use it, I am here now and Pick on map. Right: the Nudge screen in the Home Assistant app with Reminders and To-do tabs, counts for reminding now and waiting, a quick-add box, and two reminders with Done and snooze buttons.](docs/img/phone.png)

![The Nudge screen in Home Assistant in a desktop browser, with the sidebar on the left: counts, quick add, reminders that are going off now, a place that needs a zone with a Pick on map button, waiting reminders grouped by Home, Gym and Work and the Costco and Hardware Store lists.](docs/img/pc.png)

<sub>Example data. The screenshots come from the real Nudge screen code; `scripts/screenshots/shoot.js` regenerates them.</sub>

## How it works
**1. Set a reminder by voice.** Say it to Google, and Nudge reminds you when you get there:

![Say "Hey Google, remind me to buy batteries when I get to Costco". Gemini saves it to Google Tasks. When you arrive at Costco, Nudge notifies you until you tap Done.](docs/img/how-it-works.svg)

**2. A place you have no zone for?** Nudge finds it and asks once:

![No zone for Costco yet: Nudge finds it on OpenStreetMap and asks "Where is Costco?" with Use it or I'm here now. Either button creates a normal zone.](docs/img/where-is.svg)

**3. A to-do list for a place?** Say it to Home Assistant's own assistant, and it shows up every time you arrive until it's all ticked off:

![Say to Home Assistant Assist "Add batteries to my Costco list". Nudge adds Batteries at Costco to Google Tasks. Every time you arrive at Costco, one notification lists what is still open, until it is all ticked off.](docs/img/lists-voice.svg)

Plan and design notes: [docs/PLAN.md](docs/PLAN.md) · Site: https://heyimdownhere.github.io/nudge/

> **Status: 0.10, running on a real Home Assistant with Google Tasks.** Reminders, place to-do lists, voice through Assist, the Claude fallback, auto zones and the Nudge screen are in daily use; the engine is covered by tests that run inside a test Home Assistant (including Assist's real sentence matching).

## What you can say
| You say | Nudge does |
|---|---|
| "Remind me to buy milk **when I get home**" (or "when I get back", "when I get to my place") | Notifies on arriving at `zone.home` |
| "…**when I get to work**" / "…to the office" | Any zone named *work* or *office* |
| "…**when I get to the gym**" | Any zone named *gym* |
| "…**when I get to the train**" / "…the station" | **Every** zone named *train* or *station*, so one reminder covers all your stations |
| "…**when I leave** work" / "…**as I leave** work" / "…when I'm **leaving** work" | Notifies on leaving instead |
| Gemini's rewrites: "…**when leaving** home", "…**upon arriving at** work", "…**when at** the gym" | Same as above (Gemini often drops the "I") |
| "…when I get to **Tesco**" | Any zone with *Tesco* in its name. No zone yet? Nudge finds it for you (below) |
| "…**next time I'm at** Costco" | Same as "when I get to" |
| "…when I get to work **on weekdays**" / "…**at the weekend**" / "…**every Monday and Thursday**" / "…, **weekdays only**" | Only counts on those days: arriving on another day leaves it waiting. Also works first: "**On Mondays**, remind me to …" |
| "…when I get home **after 6 pm**" / "…**before 9**" / "…**between 6 and 8 pm**" / "…on weekdays **after 6 pm**" | Only counts in that window (below). Also works first: "**After 6 pm**, remind me to …" |
| "**Urgent**: …" / "…, **important**" / "…, **low priority**" | Sets the priority (below) |

Reminders without a place ("call mum at 6") are left to Google as usual. Words after the place like "tonight" or "this morning" are ignored, and so is the part of the day in "on Thursday nights" (it means Thursdays). Days need a word like "on", "every", "at the" or "only", so a place called "TGI Fridays" stays a place. A phone briefly losing GPS (home → unavailable → home) does not count as leaving or arriving.

**Times of day**
- **Home before the window opens?** If you're still there when it does, Nudge reminds you then: home at 4 with "…when I get home after 6 pm" goes off at 6. If you leave again first, it waits for your next arrival. "…when I **leave** work after 5" only counts if you leave after 5.
- "After 6 pm" runs until 4 AM, so getting in at half past midnight still counts (and still as Friday, for "on Fridays after 6 pm"). Arriving after "before 9" or "between 6 and 8" is over waits for another arrival.
- **No am or pm?** 1 to 6 means the afternoon or evening. 7 to 11 is the morning when leaving home or getting to work or the train, and the evening otherwise. The Nudge screen and Assist's answer show how it was read.
- A window that opens during quiet hours still reminds you, since you chose the time; the repeats wait for the morning.
- "Take pills **after 8 pm** when I get home" works too, but other times said before the "when" stay part of the task: "Call the bank before 5 pm when I get to work" reminds you when you arrive.

## Priorities
| Priority | Phone | Repeats until done |
|---|---|---|
| Low | Quiet notification | No |
| Normal (default) | One short buzz | Every 60 min |
| High | Double buzz | Every 15 min |
| Urgent | Rings like an alarm, even on silent; can't be swiped away | Every 5 min |

Every notification has **✅ Done** and **⏰ 15 min** buttons. They show on a Wear OS watch too. A tap on the notification itself opens that reminder on the Nudge screen. If Google doesn't answer when you tap Done, Nudge tries again, and tells you if the task is still open.

## Settings
Settings → Devices & services → Nudge → **Configure**:
- How often Normal, High and Urgent reminders repeat (0 = remind once; Low always reminds once).
- How often Google Tasks is fetched (default and minimum 30 seconds).
- How long the ⏰ snooze button waits.
- Quiet hours (default 10 PM–7 AM): repeats that come due then wait until the morning; urgent reminders still ring, and arriving somewhere always reminds you. Same start and end turns them off.
- **Quiet hours for urgent reminders too** (off by default): turn it on and urgent repeats wait for the morning like the rest instead of ringing through the night.
- **Also read these lists**: more to-do lists besides your main one (see Place to-do lists). Not set: every list named after a zone.
- If you are already there when you make the reminder (say "when I get home" at home): wait for the next arrival (default) or remind right away. With a time that is still to come ("when I get home after 6 pm", said at home at 4), Nudge tells you you're already home and reminds you at 6, either way.

Renaming a task in Google Tasks updates the reminder; removing the place from its title turns it back into a plain task.

## Place to-do lists
A task like **"Batteries at Costco"** or **"Fix the squeaky door at home"** (no "when") is an item on that zone's list. When you're there you get **one** notification with everything still open there:

> **📋 At Costco: 3 to-dos**  
> • Batteries · • Paper towels · • Tea  
> **✅ All done** · **⏰ 1 h** · **📋 Open**

- **When it shows** is set per zone on the Nudge screen (the ⏱ button on the zone's list): on arrival, or after 5 to 60 minutes there, and optionally at most once a day. Defaults: shops on arrival; Home after 20 minutes and once a day (coming and going doesn't repeat it); Work after 20 minutes. Leave before the time is up and nothing is sent; quiet hours hold a delayed list till morning. A restart in between doesn't lose it.
- **Set times while you're there**: also per zone (same ⏱ sheet), up to 6 times of day such as 10 AM and 2 PM. At each one, if you're at that place and something is on its list, the list shows again, so a long stay at home still brings your to-dos up. Not in quiet hours, not if the list is empty, and a time that passes before you arrive doesn't count (arriving shows the list the usual way). Missed by a restart, it still shows within 30 minutes.
- It doesn't nag: once per visit, plus any set times. It goes away when you leave, and comes back next time until everything is checked off.
- **⏰ 1 h** takes it away and shows it again in an hour if you're still there. **📋 Open**, or a tap on the notification, opens that list on the Nudge screen, to tick items off one by one.
- Tick items off anywhere and they drop off, even while the notification is up. **✅ All done** ticks off the whole list.
- A plain task gets a zone from the Nudge screen too (tap it, pick the zone): Nudge renames it "… at Home" in Google Tasks, so the task list stays the one place everything lives.
- **A list named after a zone is that zone's to-do list.** Nudge also reads your other Home Assistant to-do lists whose name matches a zone (Home, Work, Apartment, ...): everything on the "Home" list is a Home to-do, no "at home" needed, and it counts for exactly that zone. Pick other lists in Settings. Ticking off, Undo and renames happen in the list the item lives in; quick add and voice still go to your main list.
- Reminders ("…**when I get to** Costco") still nag until Done; both show when you arrive. A "when I…" task on a zone's list is still a reminder.
- Times aren't places: "Call mom at 6", "Dinner at noon" or "Look at the car" stay plain tasks.
- A place with no zone gets the same "📍 Where is …?" question as reminders.

## Projects and categories
End a task with a project's name and it lands in that project: **"Remind me to add a dark mode in garden planner"** (to Gemini or Assist). *In*, *to*, *for* and *on* all work, and so does "Garden planner: add a dark mode".

- **It doesn't have to be spelled right.** Spaces, dashes and capitals don't matter, and a close spelling counts ("garden planer"), since speech to text rarely gets a repo name right. Names under five letters must match exactly.
- **Also called:** on the Nudge screen's **Projects** tab, tap a project and add anything else you call it ("the plant app"). Tasks you already have follow straight away. Categories (Errands, Chores, ...) work the same way: "Return the drill in errands".
- The **Projects** tab shows everything open per project, reminders included, and is where you add or delete projects and categories. On the To-do tab, sort by project, or tap a task to pick its project by hand; that wins over the title.
- It goes with a place: "Print the logo **at home for garden planner**" is on Home's list and in the project. A place wins when it could be either ("when I get to ...", "take it to work").
- The title in Google Tasks isn't changed. Projects are kept in Home Assistant.
- **Add many at once**, e.g. your GitHub repos: call `nudge.save_label` for each (`kind: project`, `name`, and optionally `aliases`).

## Voice without Gemini: Home Assistant Assist
Gemini is unreliable with lists ("add X to my Costco list" goes to Google Keep, which Home Assistant can't read). Nudge teaches Home Assistant's own assistant these sentences. They're matched on your server, with no AI, so they're instant and exact:

| Say to Assist | Nudge adds to Google Tasks | Assist answers |
|---|---|---|
| "Add batteries to my Costco list" / "Put tea on the gym list" | Batteries at Costco | "Added batteries to your Costco list." |
| "Remind me to call Mike when I get to work" | Call Mike when I get to work | "OK, I'll remind you to call Mike when you get to Work." |
| "Remind me to email Dave when I get to work on weekdays" | Email Dave when I get to work on weekdays | "OK, I'll remind you to email Dave when you get to Work on weekdays." |
| "Remind me to call mum when I get home after 6 pm" | Call mum when I get home after 6 pm | "OK, I'll remind you to call mum when you get home after 6 PM." |
| "Remind me to get batteries at Costco" | Get batteries at Costco | "Added get batteries to your Costco list." |
| "Remind me to add a dark mode in garden planner" / "Add a dark mode to my garden planner list" | Add a dark mode in garden planner | "OK, in garden-planner: add a dark mode." |
| "What's on my Costco list?" / "… my garden planner list?" | (nothing) | "On your Costco list: batteries and paper towels." |

Use it from the Companion app (set it as your phone's default assistant), the Assist tile on a Wear OS watch, or a Home Assistant Voice speaker.

Measured on a real install (Home Assistant Cloud speech-to-text): every test sentence was heard word for word in about 0.7 s; reading a list back answers in about 35 ms, and adding one in under a second (that includes writing it to Google Tasks). A "remind me to …" with no place or project adds nothing and tells you how to say it. Everything lands in the same Google Tasks list, so the rest of Nudge works as usual. Setup: [docs/SETUP.md](docs/SETUP.md#8-voice-with-home-assistant-assist).

## Places without a zone

When a reminder names a place you have no zone for, Nudge searches **OpenStreetMap** (free) for it within 30 km of home and picks the closest match, preferring an exact name ("Costco" over "Costco Gasoline"). Your phone asks:

> **📍 Where is Costco?** Closest match: Costco, 1430 South Ashland Avenue, 2.1 mi from home. Save it as the "Costco" zone?  
> **✅ Use it** · **📍 I'm here now** · **🗺️ Pick on map**

- **Use it** creates a normal Home Assistant zone there (150 m, changeable).
- **🗺️ Pick on map** (or tap the notification itself) opens the Nudge screen in the app with a map: the closest match is already pinned, so you can check it, move the pin, or search for the right one, then Save. The question stays on your phone until a zone exists. Unanswered questions come back, silently, after a Home Assistant restart.
- **I'm here now** saves the zone where your phone is, and reminds you straight away since you're there. This is the way for places a map can't know, like "Mom's house".
- **Nothing found** (or the search is switched off or can't be reached): the notification offers **Pick on map** and **I'm here now**, or you can add a zone with that name yourself.
- **On the map**: search an address or shop, or just tap the map; drag the pin to fine-tune and Save. The same button is on the Nudge screen (see below).
- **Names work, categories don't:** OpenStreetMap's search is good at names ("Costco", "Jewel-Osco", "Union Station") but rarely finds a category like "gym" or "the store". For those, use I'm here now, or name the actual place in the reminder.
- One question per place: answering it fixes every task for that place. When another task for the same place arrives, the question is shown again listing all of them, so nothing arrives silently. If a zone with that name already exists elsewhere, the new one is called "Costco 2".
- The zones are ordinary ones: move, resize or delete them under Settings → Areas, labels & zones → Zones.
- Every search and every zone created goes in the Nudge log (diagnostics). Settings: turn the search off, change how far it looks, and the size of new zones.
- Privacy: the search sends the place name and a box around your home area to OpenStreetMap's Nominatim service; nothing else.

## Claude fallback (optional)
The built-in rules always go first: free, instant and offline. When they can't read a task, Nudge **logs it as a rule miss**. If you have put an Anthropic API key in the options, it then **asks Claude Haiku**, the lowest-cost Claude model, whether the task is a location reminder, what the place is and whether it names a time ("after 6 pm").
- Each wording is asked about **once**; the answer is remembered, and only a renamed task is asked again. Tasks with the same title (a repeating Google task leaves a copy each time) share one answer. A **daily cap** (default 100 calls) bounds the cost.
- Cost: about **$0.0001 per task** (Haiku: $0.10 per million input tokens, $0.50 per million output tokens). The first run over an existing list of ~45 tasks costs well under a cent.
- Everything is **logged**: each rule miss, Claude's answer with its token count and cost, and any error. The last 300 entries are kept across restarts and are in **Download diagnostics**. The last 10 are in the sensor's `recent_rule_misses` attribute, along with today's calls and cost. The Home Assistant log gets a **warning** whenever Claude finds a reminder the rules missed (so the rules can be improved) or a call fails.
- Privacy: only the titles of tasks the rules can't read are sent to Anthropic. The API key is stored in Home Assistant and left out of diagnostics.
- No key, or a cap of 0, means rules only. If the API is unreachable, Nudge logs it, keeps working on rules, and retries an hour later.

## When something goes wrong
Every error or warning goes three places, so nothing fails silently:
- **Home Assistant's log**, as a warning: at most once an hour per kind of problem, with a count of repeats, so it can't flood the log.
- **Nudge's log**: Download diagnostics has every problem and when it was resolved; the sensor's `problems` attribute shows the last 5.
- **Your phone**, for problems that change what you see: a zone that couldn't be created, the task list unreadable for 10 minutes, the Claude key rejected, voice sentences unavailable. Once per problem; the notification clears itself when the problem is resolved.

## The Nudge screen
Nudge adds a **Nudge** page to the Home Assistant sidebar (phone app too), no setup needed. Two tabs in its top bar keep things apart: **Reminders** (the ones that nag) and **To-do** (place lists and plain to-dos); it remembers the last one you used, and **📋 Open** on a list notification opens the To-do tab.

**Reminders tab**

- **Reminding now** at the top, with **Done** and **Snooze** buttons (they also clear the phone notification).
- **Needs a place**: reminders for places without a zone, with **Pick on map** (the OpenStreetMap guess is pre-pinned when there is one; the zone size from Nudge's settings is drawn around the pin).
- **Waiting**, grouped by place (Home first), showing arrive or leave. Tap a circle to tick one off.

**To-do tab** (**Sort by**: Due date, Place or Category; remembered on each device)

- **Place to-dos**: each zone's list (Home, Costco, ...), with a ⏱ button for when it shows on your phone. Tap an item to move it to another zone, or back to a plain to-do.
- **To-do**: everything else in your task list (tasks without a place), in **Overdue** (most recent first; 5 shown, then **Show all**), **Today**, **Upcoming** and **No date**. The same task added twice is one row (×2); ticking it off completes every copy. Tap a to-do to change its due date, put it on a zone's list, give it a **category** (Errands, Chores, Calls, Shopping, Work, or type a new one), or merge its copies. Categories show as a tag on the row; Nudge keeps them in Home Assistant (Google Tasks has no field for them), and a renamed task keeps its category.
- **Sort by Place** puts the to-dos without a place in one "No place" card under the zones' lists; **Sort by Category** gives one card per category (place to-dos show their zone), uncategorised last. **Clear … overdue more than 60 days** ticks off the stale ones after showing you the list, with Undo.

**Both tabs**

- **Swipe** a reminder or to-do left or right to tick it off. The Done message has **Undo** (it reopens the task).
- **The two counts at the top of each tab** (Reminding now and Waiting; Place lists and To-do) are filters: tap one to show only that group, tap it again for everything.
- **Quick add**: type it as you would say it ("Buy milk when I get home", "Batteries at Costco"); it goes into your task list, and Nudge reads it from there like any other task.

It uses the same services anyone can call from an automation: `nudge.done`, `nudge.snooze` and `nudge.set_place` (uid, plus latitude and longitude), with the uid from the sensor below; `nudge.move_to_place` (a task's uid and a zone name, empty for none), `nudge.set_category` (uid and a category, empty for none) and `nudge.set_place_options` (zone, `delay_minutes`, `once_a_day`, `times` as a list of 24-hour times such as `["10:00", "14:00"]`, empty to clear). The map is OpenFreeMap's "Liberty" style (free, no key; OpenStreetMap data, looks much like Google Maps) and search is OpenStreetMap's Nominatim, both straight from your browser; MapLibre GL (BSD-3) ships inside the integration.

## Dashboard
Each Nudge setup has a sensor, e.g. `sensor.nudge_superhome_reminders`: its state is the number of open location reminders, and its `reminders` attribute lists them (text, place, arrive/leave, days, time, priority, status: waiting / reminding / no zone). A Markdown card can show them:
```yaml
type: markdown
content: >
  {% for r in state_attr('sensor.nudge_superhome_reminders', 'reminders') or [] %}
  - **{{ r.text }}** · {{ r.when }} {{ r.place }} · {{ r.status }}
  {% endfor %}
```

## Install
**Full step-by-step guide, including the Google part and the snags to avoid: [docs/SETUP.md](docs/SETUP.md).** In short:

1. **Google Tasks in Home Assistant:** a free Google Cloud project with the Tasks API, a *published* sign-in screen and a web client, then the Google Tasks integration (do the sign-in in a browser, not the Companion app).
2. **Install Nudge:** HACS → ⋮ → Custom repositories → `https://github.com/heyimdownhere/nudge` (Integration), or copy `custom_components/nudge` into your config folder. Restart.
3. **Add it:** Settings → Devices & services → Add integration → **Nudge**. Pick the task list (usually *My Tasks*) and the person; Nudge suggests their phone.
4. **Optional:** zones (or let Nudge create them), settings, and an Anthropic API key for the Claude fallback.
5. **Try it:** *"Hey Google, remind me to test Nudge when I leave home"*, then leave.

Home Assistant only fetches Google Tasks every 30 minutes, so Nudge asks it to fetch the chosen list every 30 seconds (the minimum; changeable) and whenever you arrive or leave somewhere: about 2,880 Google API calls a day, inside the free 50,000.

## Development
```sh
pip install -r requirements_test.txt   # Python 3.14; pulls in a test Home Assistant
python -m pytest -q                    # parser, engine and setup/options tests (*_test.py need the harness;
                                       # test_parser.py also runs with plain unittest; CI runs both)
```

The test harness lags behind Home Assistant releases (it ran 2026.10 when Home Assistant 2026.12 moved its zone list, and that bug only showed on a real install). After each HA release, install that version and run `python scripts/ha_compat_check.py`: it checks every HA internal Nudge relies on (Assist sentence triggers, the zone list, storage, todo services, selectors, the brand folder).

When something goes wrong on a real install, read the logs first: Home Assistant's log (search "nudge") and Nudge's own log in Download diagnostics.

The README screenshots are made from the real `nudge-panel.js` with example data (`scripts/screenshots/demo.html`, `notifications.html`). After changing the Nudge screen or the notification wording, regenerate them with `node scripts/screenshots/shoot.js` (needs Playwright) and commit `docs/img/phone.png` and `docs/img/pc.png`.
