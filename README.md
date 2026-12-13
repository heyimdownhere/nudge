# Nudge

**Location reminders for Home Assistant that you set by voice and that nag you until they're done.**

Say *"Hey Google, remind me to buy milk when I get home"*. Gemini saves it to Google Tasks. Nudge sees it, waits until you get home, then notifies your phone and watch, and keeps reminding you until you tap **Done**. Tapping Done ticks the task off in Google Tasks too.

Plan and design notes: [docs/PLAN.md](docs/PLAN.md) · Site: https://heyimdownhere.github.io/nudge/

> **Status: 0.2, untested on a real Home Assistant.** The parser and trigger logic have unit tests; the engine is a first cut.

## What you can say
| You say | Nudge does |
|---|---|
| "Remind me to buy milk **when I get home**" | Notifies on arriving at `zone.home` |
| "…**when I get to work**" / "…to the office" | Any zone named *work* or *office* |
| "…**when I get to the gym**" | Any zone named *gym* |
| "…**when I get to the train**" / "…the station" | **Every** zone named *train* or *station*, so one reminder covers all your stations |
| "…**when I leave** work" | Notifies on leaving instead |
| "…when I get to **Tesco**" | Any zone with *Tesco* in its name (you get a notice if there isn't one) |
| "**Urgent**: …" / "…, **important**" / "…, **low priority**" | Sets the priority (below) |

Reminders without a place ("call mum at 6") are left to Google as usual.

**Already there?** Say "remind me to feed the cat when I get home" while you're at home and Nudge reminds you straight away, since you're already where you need to be. Prefer it to wait until you next arrive? Change it in the settings below. "When I leave…" reminders always wait for you to leave.

## Priorities
| Priority | Phone | Repeats until done (default) |
|---|---|---|
| Low | Quiet notification | No |
| Normal (default) | One short buzz | Every 60 min |
| High | Double buzz | Every 15 min |
| Urgent | Rings like an alarm, even on silent; can't be swiped away | Every 5 min |

Every notification has **✅ Done** and **⏰ 15 min** (snooze) buttons. They show on a Wear OS watch too.

## Settings
Settings → Devices & services → Nudge → **Configure**:
- **Phone to notify**
- **If you're already there when you add a reminder**: remind me straight away (default) or wait until I next arrive
- **Repeat times** for each priority, in minutes (0 = remind once)
- **Snooze button length** (default 15 min)

Changes apply straight away, no restart. The task list and person are fixed; add Nudge again for another list or person.

## Install
1. Needs: Home Assistant reachable from outside your home, the Companion app on your phone with location on, and the **Google Tasks** integration set up for the list Gemini uses (usually *My Tasks*).
2. Make zones for your places (Settings → Areas, labels & zones → Zones). Name them so they contain the word you'll say: `Work`, `Gym`, `Train - Central`, `Train - Westfield`.
3. Install Nudge: HACS → ⋮ → Custom repositories → `https://github.com/heyimdownhere/nudge` (Integration), or copy `custom_components/nudge` into your config folder. Restart.
4. Settings → Devices & services → Add integration → **Nudge**. Pick the task list, the person and the phone.

## Development
```sh
python3 -m unittest discover tests   # parser, trigger and strings tests, no Home Assistant needed
```
