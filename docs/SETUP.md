# Setting up Nudge, step by step

About 30 minutes, most of it the Google part (done once). Everything here was done
for real on a Home Assistant 2026.12 install; the snags we hit are under
[Troubleshooting](#troubleshooting).

**You need:** Home Assistant reachable from outside your home (Nabu Casa, or your own
setup), the Home Assistant **Companion app** on your phone with location allowed
"all the time", and a **Google account** that Gemini / Google Assistant uses.

---

## 1. Let Home Assistant read your Google Tasks

Google requires your own small "app" for this. It's free: the Google Tasks API has no
paid tier and Nudge uses well under 10 % of the free daily limit.

### 1a. Create a Google Cloud project
1. Go to <https://console.cloud.google.com>, signed in with the Google account Gemini uses.
2. Project picker at the top → **New project** → name it `Home Assistant` → **Create**.
3. Make sure **Home Assistant** is the project shown at the top for the next steps.

> You may see a **Free Trial ($300 credit)** banner. Ignore it and never press
> **Upgrade**: a trial is never charged unless you upgrade, and the Tasks API is free
> anyway. Extra safety: ☰ → Billing → Account management → *Home Assistant* → ⋮ →
> **Disable billing**.

### 1b. Turn on the Google Tasks API
Search the top bar for **Google Tasks API** → **Enable**.

### 1c. Set up the sign-in screen (OAuth consent)
1. ☰ → **APIs & Services → OAuth consent screen** (also called **Google Auth Platform**) → **Get started**.
2. App name `Home Assistant`, support email = your address → **Next**.
3. Audience: **External** → **Next**. Contact email = your address → agree → **Create**.
4. **Branding** page: Google wants three links before it lets you publish. Use Home
   Assistant's own pages (the `home-assistant.io` domain is already authorized):
   - Application home page: `https://www.home-assistant.io`
   - Privacy policy: `https://www.home-assistant.io/privacy/`
   - Terms of service: `https://www.home-assistant.io/tos/`
   - **Don't upload a logo** (a logo makes Google require a full review). → **Save**.
5. **Audience** → **Publish app** → **Confirm**. It must say **In production**.
   Left in "Testing", Google blocks the sign-in (*Error 403: access_denied*) or
   disconnects Home Assistant every 7 days. Publishing doesn't make anything public.

### 1d. Create the sign-in client
1. **Clients** (or **Credentials**) → **Create client** → type **Web application**, name `Home Assistant`.
2. **Authorized redirect URIs** → **Add URI** → exactly `https://my.home-assistant.io/redirect/oauth`
3. **Create**. Keep the **Client ID** and **Client secret** open for the next step.

### 1e. Connect Google Tasks in Home Assistant
Do this in a **browser** (Chrome on the phone, or a PC on your home network), **not in
the Companion app**: the app can't finish Google's sign-in and leaves a blank screen.
1. Open Home Assistant in the browser and sign in.
2. **Settings → Devices & services → Add integration → Google Tasks**.
3. Paste the Client ID and secret when asked for application credentials.
4. Sign in with your Google account. *"Google hasn't verified this app"* is expected
   (it's your own app): **Advanced → Go to … (unsafe) → Continue**, allow Tasks.
5. If **my.home-assistant.io** asks for your Home Assistant address, give one that works
   on your phone, e.g. `http://192.168.1.20:8123`. **Not** `homeassistant.local`: Android
   often can't resolve `.local` names, which also gives a blank page.
6. Finish. You now have a to-do list per Google Tasks list, e.g. `todo.my_tasks`.

---

## 2. Install Nudge

**HACS:** HACS → ⋮ → **Custom repositories** → `https://github.com/heyimdownhere/nudge`,
type **Integration** → download **Nudge** → restart Home Assistant.

**Or by hand:** copy `custom_components/nudge` from the latest
[release](https://github.com/heyimdownhere/nudge/releases) into your config folder
(e.g. over the Samba share add-on) → restart Home Assistant.

## 3. Add the Nudge integration
1. **Settings → Devices & services → Add integration → Nudge**.
2. **Task list Gemini saves to:** usually **My Tasks** (`todo.my_tasks`).
3. **Who to track:** your person entity.
4. **Phone to notify:** Nudge pre-picks that person's phone (not their watch or tablet).
   The watch gets the notifications through the phone.

Nudge also creates a sensor, e.g. `sensor.nudge_<person>_reminders`, listing open
reminders, and a **Nudge** page in the sidebar showing them all (Done, Snooze, Pick on map, quick add).

## 4. Zones (optional)
Nudge matches the place you say against your zones' names: "work" finds a zone called
*Work*, "the station" finds every zone with *Train* or *Station* in its name. You don't
have to make zones up front: for a place without one, Nudge asks
**"📍 Where is …?"** and creates the zone for you (README, *Places without a zone*).

## 5. Settings
**Settings → Devices & services → Nudge → Configure** (gear or ⋮ menu):

| Setting | Default | What it does |
|---|---|---|
| Normal / High / Urgent: repeat every | 60 / 15 / 5 min | How often a reminder repeats until Done. 0 = once. |
| Snooze button | 15 min | What ⏰ waits. |
| Quiet hours | 22:00–07:00 | Repeats wait until morning; urgent still rings; arriving always reminds. Same start and end = off. |
| Quiet hours for urgent reminders too | off | On: urgent repeats wait for the morning too. |
| Already there when you make it | wait | "when I get home" said at home: wait for the next arrival, or remind now. With a time still to come ("after 6 pm"), both remind you at 6 if you're still there, and a notification says so right away. |
| Fetch Google Tasks every | 30 s | 30 s is the minimum (~2,880 Google API calls a day of the free 50,000). |
| Find unknown places on OpenStreetMap | on | Off: "Where is …?" only offers *I'm here now*. |
| Search this far from home / size of new zones | 30 km / 150 m | For auto zones. |
| Anthropic API key | empty | Optional Claude fallback (step 6). |
| Claude: max calls a day | 100 | 0 = never ask Claude. |

## 6. Claude fallback (optional, about $0.0001 a task)
For task wordings the built-in rules can't read.
1. Go to <https://platform.claude.com> (the Claude Console; separate from the claude.ai
   chat app) and sign in. **Settings → Billing** shows your credit; a few dollars lasts
   years here. Prepaid credit expires a year after purchase. If you expected credit and
   see none, check the organization switcher (top left).
2. **Settings → API keys → Create key**, name it `Nudge`, copy it (shown once).
3. Paste it into Nudge's settings → **Anthropic API key** → Submit. Nudge reloads by itself.

The first run asks Claude once about each existing task the rules can't read (about
$0.004 for 40 tasks); after that only new or renamed ones.

## 7. Try it
1. Say *"Hey Google, remind me to test Nudge when I leave home"*.
2. Within about 30 seconds it appears in `sensor.nudge_…_reminders` as *waiting*.
3. Leave home: **"📍 Leaving home · Test Nudge"**. Tap **✅ Done**: the notification goes
   and the task is ticked off in Google Tasks.

Gemini rewords what you say ("Test Nudge when leaving home", "Buy batteries when at
Costco"); Nudge is built for that. Its reply that Google Tasks "doesn't support
location-based alerts" can be ignored: that's the part Nudge does.


## 8. Voice with Home Assistant Assist
Gemini is fine for "remind me to … when I get to …", but its lists go to Google Keep,
which Home Assistant can't read. Nudge teaches Home Assistant's own assistant (Assist)
the sentences instead (README, *Voice without Gemini*). No setup in Nudge: it's on as
soon as Nudge is installed. To talk to Assist:

- **Phone:** Android Settings → Apps → **Default apps** → **Digital assistant app** →
  **Home Assistant**. Long-pressing the power or home button now opens Assist instead
  of Gemini. Tap the mic and say *"Add batteries to my Costco list"*.
- **Watch:** add the **Assist** tile from the Home Assistant Wear OS app.
- **Home Assistant Voice speakers:** just say the wake word, then the sentence.

Speech to text runs on your Assist pipeline (Settings → Voice assistants), e.g. Home
Assistant Cloud. Tested on a real install: the audio *"Add batteries to my Costco
list"* came back word for word, and the sentence is matched locally.

**Check it without a phone:** Settings → Voice assistants → ⋮ → *Try it* (or
Developer tools → Actions → `conversation.process`) with *what's on my Costco list*.

---

## Troubleshooting

| What you see | Why | Fix |
|---|---|---|
| *Access blocked: … has not completed the Google verification process* (403) | The Google app is still in Testing | 1c step 5: **Publish app** (fill in the Branding links first) |
| Blank page after signing in to Google | Sign-in done in the Companion app, or my.home-assistant.io set to `homeassistant.local` | Use Chrome; set the address to your HA's IP (1e step 5) |
| A spoken reminder doesn't show up | Not fetched yet | Wait 30 seconds; it's also fetched each time you arrive or leave |
| "Add X to my Costco list" ends up in Google Keep, or Gemini refuses | Gemini sends lists to Keep | Say it to Assist instead (step 8), or say "remind me to get X at Costco" to Gemini |
| Assist says "not aware of any device called …" | Nudge isn't loaded, or the sentence was worded differently | Check Nudge is loaded; use the sentences in the README table |
| Reminder shows "no zone" | No zone matches the place | Answer the "📍 Where is …?" notification, or add a zone with that word in its name |
| Gemini says it can't do location reminders | Gemini doesn't know about Nudge | Ignore it; check the task was saved |
| A plain task became a reminder, or the other way round | Unusual wording | Rename the task in Google Tasks; with a Claude key, check the log |
| A popup stays after ✅ Done | The phone missed the message that removes it | Tap Done again: since 0.10 Nudge takes it off again |
| A task isn't in its project | The name was heard as something else | Nudge screen → Projects → tap the project → add what it was heard as |
| "Use it" or "I'm here now" does nothing | Before 0.5.2: Home Assistant 2026.12 moved its zone list | Update Nudge; a failure now also shows as a ⚠️ Nudge notification and in the log |

**Logs:** problems also appear as warnings in Home Assistant's log (Settings → System → Logs, search "nudge"). Settings → Devices & services → Nudge → ⋮ → **Download diagnostics** has the
last 300 entries: tasks the rules couldn't read, Claude's answers with their cost,
place searches and zones created. The sensor's `recent_rule_misses` attribute shows the
latest 10, and Home Assistant's log gets a warning whenever Claude finds a reminder the
rules missed.
