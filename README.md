<img src="docs/icon.png" alt="Nudge icon" width="96" align="right">

# Nudge

Location reminders for Home Assistant that keep nagging until you tap Done. You say "remind me to buy milk when I get home" to Google, Gemini saves it to Google Tasks, and Nudge reminds you when you walk in.

It also keeps a to-do list per place ("batteries at Costco" shows up every time you arrive at Costco) and sorts tasks into projects ("add a dark mode in garden planner"). Your tasks stay in Google Tasks. Tick one off there, on the notification or on the Nudge screen, and it's gone everywhere.

![Two phones. Left: the notification shade with three Nudge notifications: "At Home, reminder 2: Take the bins out" with Done and 15 min buttons; "At Costco: 3 to-dos" with All done, 1 h and Open; "Where is Maple Street Library?" with Use it, I am here now and Pick on map. Right: the Nudge screen in the Home Assistant app with Reminders and To-do tabs, counts for reminding now and waiting, a quick-add box, and two reminders with Done and snooze buttons.](docs/img/phone.png)

![The Nudge screen in Home Assistant in a desktop browser, with the sidebar on the left: counts, quick add, reminders that are going off now, a place that needs a zone with a Pick on map button, waiting reminders grouped by Home, Gym and Work and the Costco and Hardware Store lists.](docs/img/pc.png)

<sub>Example data.</sub>

![Say "Hey Google, remind me to buy batteries when I get to Costco". Gemini saves it to Google Tasks. When you arrive at Costco, Nudge notifies you until you tap Done.](docs/img/how-it-works.svg)

## Install

You need Home Assistant 2024.12 or newer, reachable from outside your home, and its Companion app on your phone with location allowed all the time.

1. Connect Google Tasks to Home Assistant. Google makes you create your own (free) sign-in app for this, which takes most of the half hour. [docs/SETUP.md](docs/SETUP.md) goes through it click by click.
2. In HACS: ⋮ → Custom repositories → `https://github.com/heyimdownhere/nudge`, type Integration. Download Nudge and restart. Or copy `custom_components/nudge` into your config folder yourself.
3. Settings → Devices & services → Add integration → **Nudge**. Pick the task list Gemini saves to (usually My Tasks), the person to track and their phone.
4. Say "Hey Google, remind me to test Nudge when I leave home", and leave.

## What you can say

| Say | What happens |
|---|---|
| "… when I get home", "… when I get back" | Reminds you when you arrive home |
| "… when I get to work", "… next time I'm at Costco" | Any zone with that name. "The office" is work, and "the train" or "the station" is every zone with *train* or *station* in its name |
| "… when I leave work" | Reminds you when you leave |
| "… when I get to work on weekdays", "… every Monday and Thursday" | Only counts on those days |
| "… when I get home after 6 pm", "… before 9", "… between 6 and 8 pm" | Only counts at those times |
| "Urgent: …", "…, important", "…, low priority" | Sets the priority |
| "Batteries at Costco" (no "when") | Goes on Costco's list |
| "Add a dark mode in garden planner" | Goes in that project |

Gemini rewords what you say ("Test Nudge when leaving home"), and Nudge reads those forms too. A task without a place, like "call mum at 6", is left to Google.

Days and times also work at the start: "On Mondays after 6 pm, remind me to …". Words like "tonight" after the place are ignored.

### How times work

If you get home at 4 and the reminder says "after 6 pm", it goes off at 6 if you're still there. Leave first and it waits for your next arrival. Make it while you're already home and a notification tells you it'll come at 6. "When I leave work after 5" only counts if you leave after 5.

"After 6 pm" runs until 4 AM and still belongs to the day it began, so half past midnight counts as Friday for "on Fridays after 6 pm".

Without am or pm, 1 to 6 means the afternoon. 7 to 11 means the morning when you're leaving home or getting to work or the train, and the evening otherwise. The Nudge screen shows how it was read.

A time said before the "when" usually stays part of the task ("Call the bank before 5 pm when I get to work"). "Take pills after 8 pm when I get home" is read as a time.

## Priorities

| Priority | On the phone | Repeats until done |
|---|---|---|
| Low | Quiet | No |
| Normal | One short buzz | Every 60 min |
| High | Double buzz | Every 15 min |
| Urgent | Rings like an alarm, even on silent | Every 5 min |

Every reminder has **Done** and **15 min** (snooze) buttons, on a paired Wear OS watch too. Repeats wait out quiet hours, 10 PM to 7 AM unless you change them. Urgent ones ring through them, which you can turn off. Arriving somewhere always reminds you, whatever the hour, and so does a time you asked for.

## Place lists

When you arrive you get one notification with everything still open there. **All done** ticks off the lot, **1 h** brings it back in an hour if you're still there, and **Open** shows the list on the Nudge screen. It doesn't nag; it goes away when you leave and comes back next time.

Shops show their list on arrival. Work's shows after 20 minutes, and home's after 20 minutes at most once a day. Change that per place with the timer button on the Nudge screen, where you can also add up to six times of day when the list shows again while you're there. In quiet hours a delayed list waits for the morning, and the set times are skipped.

Nudge also reads any other Home Assistant to-do list named after a zone. Everything on a list called "Home" is a Home to-do, without saying "at home". You can pick different lists in the settings. New tasks always go to your main list.

## Places without a zone

If you name a place Nudge doesn't know, it looks for it on OpenStreetMap within 30 km of home and asks on your phone where it is:

![No zone for Costco yet: Nudge finds it on OpenStreetMap and asks "Where is Costco?" with Use it or I'm here now. Either button creates a normal zone.](docs/img/where-is.svg)

**Use it** takes the match, **Pick on map** lets you check or move the pin, and **I'm here now** saves where you're standing, which is the way to do "Mom's house". You get a normal Home Assistant zone that you can move or delete later.

The search is good with names ("Costco", "Union Station") and poor with kinds of places ("the store", "a gym").

## Projects and categories

End a task with a project's name, or start with it ("Garden planner: add a dark mode"). A close spelling is enough, because speech to text rarely gets project names right. Names under five letters have to match exactly. If it keeps hearing something else, tap the project on the Projects tab and add that as another name. Tasks you already have follow along.

Categories (Errands, Chores and so on) work the same way. You can also pick a project or category by hand on the Nudge screen, and that wins over the title. Both are kept in Home Assistant, since Google Tasks has no field for them.

To add many projects at once, call `nudge.save_label` for each with `kind: project`, a `name` and optional `aliases`.

## Voice without Gemini

Gemini puts "add batteries to my Costco list" in Google Keep, which Home Assistant can't read. So Nudge teaches these to Home Assistant's own assistant, Assist:

![Say to Home Assistant Assist "Add batteries to my Costco list". Nudge adds Batteries at Costco to Google Tasks. Every time you arrive at Costco, one notification lists what is still open, until it is all ticked off.](docs/img/lists-voice.svg)

- "Add batteries to my Costco list", "Put tea on the gym list"
- "Remind me to call Mike when I get to work", or any other reminder above
- "Add a dark mode to my garden planner list"
- "What's on my Costco list?"

They are matched on your own server without AI. The tasks still go into Google Tasks. To talk to Assist from your phone or watch, see [step 8 of the setup guide](docs/SETUP.md#8-voice-with-home-assistant-assist).

## The Nudge screen

Nudge adds a page to the Home Assistant sidebar with three tabs: Reminders, To-do (place lists and tasks without a place) and Projects. Swipe a task to tick it off; there's an Undo. Tap a to-do to change its due date, place, project or category. The two boxes at the top of a tab filter it.

The same task added twice shows as one row, and ticking it off completes both. To-dos more than 60 days overdue can be cleared in one go.

## Quick add card

A small card for any dashboard: type "buy milk when I get home" or "add batteries to my Costco list" and press Enter. It tells you how Nudge read it, and keeps your text if adding it failed. The buttons under the box write a place after your task.

To add it, edit a dashboard → **Add card** → search for **Nudge quick add**. It comes with Nudge, so there's no resource to add. Everything is optional:

```yaml
type: custom:nudge-quick-add-card
title: Add a reminder
places: [zone.home, zone.costco]   # which zones get a button; left out: home and up to 7 others
hide_places: false
entity: sensor.nudge_alex_reminders   # only with more than one Nudge setup
```

Automations can use the same thing: `nudge.add` takes a `text` and can answer how it was read.

## Claude (optional)

When Nudge's own rules can't read a task, it can ask Claude Haiku whether it's a location reminder. That needs an Anthropic API key and costs about $0.0001 a task, with a daily limit of 100 calls. Each wording is asked once. Without a key, Nudge just notes the task in its log.

## Privacy

- The place search sends the place name and a box around your home area to OpenStreetMap's Nominatim. You can turn it off in the settings. Searching on the map does the same from your browser, and the map itself comes from OpenFreeMap.
- With a Claude key, only the titles the rules can't read go to Anthropic.
- The diagnostics download leaves out the API key, but it does contain your tasks, your zones' names and where new zones were made. Read it before you share it.

## Automations and dashboards

Each setup has a sensor like `sensor.nudge_alex_reminders`. Its state is the number of open reminders and its `reminders` attribute lists them:

```yaml
type: markdown
content: >
  {% for r in state_attr('sensor.nudge_alex_reminders', 'reminders') or [] %}
  - **{{ r.text }}** · {{ r.when }} {{ r.place }} · {{ r.status }}
  {% endfor %}
```

The `uid` in that list is what `nudge.done`, `nudge.snooze`, `nudge.set_place`, `nudge.move_to_place`, `nudge.set_category` and `nudge.set_project` take. `nudge.set_place_options` sets when a place's list shows, and `nudge.save_label` and `nudge.delete_label` manage projects and categories. Developer tools → Actions describes their fields.

## When something goes wrong

Problems go to Home Assistant's log (search "nudge") and to Nudge's own log, which you get with Settings → Devices & services → Nudge → ⋮ → Download diagnostics. If it affects you, like a task list that can't be read, your phone gets a notification too. When Google doesn't answer as you tap Done, Nudge tries twice more and then tells you the task is still open. Common snags are in [docs/SETUP.md](docs/SETUP.md#troubleshooting).

## Development

```sh
pip install -r requirements_test.txt   # Python 3.14; brings a test Home Assistant
python -m pytest -q
python -m unittest discover tests      # only the parser, no Home Assistant needed
```

The test Home Assistant lags behind real releases. When 2026.12 moved its zone list, only a real install showed it. So after each Home Assistant release, install it and run `python scripts/ha_compat_check.py`, which checks every internal Nudge relies on.

The screenshots above are the real panel with made-up data. After changing the panel or a notification's wording, run `node scripts/screenshots/shoot.js` (needs Playwright) and commit `docs/img/phone.png` and `docs/img/pc.png`.

Still to do: teach the rules what Claude had to be asked about, reminders triggered by Bluetooth or Wi-Fi (getting in the car), and a watch tile.

Two things I looked at and left out. A standalone app would have to rebuild the zones, arrival detection, notification buttons and watch support that Home Assistant already has. Google Keep has no API for personal accounts, and the only add-on needs a token to your whole Google account.

## Licence

GPL-3.0 (see [LICENSE](LICENSE); versions up to 2027-01-01 were MIT). The map uses [MapLibre GL](custom_components/nudge/frontend/maplibre/LICENSE.txt) (BSD-3, included), OpenFreeMap and OpenStreetMap data.
