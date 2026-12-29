# Setting up Nudge

This takes about half an hour, most of it the Google part, which you only do once.

You need Home Assistant reachable from outside your home (Nabu Casa or your own setup), the Home Assistant Companion app on your phone with location allowed "all the time", and the Google account that Gemini or Google Assistant uses.

## 1. Let Home Assistant read your Google Tasks

Google wants you to create your own small "app" for this. The Tasks API is free, and Nudge uses about 2,900 of the 50,000 calls you get a day.

### 1a. Create a Google Cloud project

1. Go to <https://console.cloud.google.com>, signed in with the account Gemini uses.
2. Project picker at the top → **New project** → name it `Home Assistant` → **Create**.
3. Check that **Home Assistant** is the project shown at the top from here on.

Ignore the Free Trial ($300 credit) banner and never press **Upgrade**; a trial is only charged if you upgrade. To be extra safe: ☰ → Billing → Account management → *Home Assistant* → ⋮ → **Disable billing**.

### 1b. Turn on the Google Tasks API

Search the top bar for **Google Tasks API** → **Enable**.

### 1c. Set up the sign-in screen

1. ☰ → **APIs & Services → OAuth consent screen** (also called **Google Auth Platform**) → **Get started**.
2. App name `Home Assistant`, support email = your address → **Next**.
3. Audience: **External** → **Next**. Contact email = your address → agree → **Create**.
4. On the **Branding** page Google wants three links before you can publish. Use Home Assistant's own pages (`home-assistant.io` is already authorized), then **Save**:
   - Application home page: `https://www.home-assistant.io`
   - Privacy policy: `https://www.home-assistant.io/privacy/`
   - Terms of service: `https://www.home-assistant.io/tos/`

   Don't upload a logo, or Google requires a full review.
5. **Audience** → **Publish app** → **Confirm**. It must say **In production**. Left in "Testing", Google blocks the sign-in (*Error 403: access_denied*) or disconnects Home Assistant every 7 days. Publishing doesn't make anything public.

### 1d. Create the sign-in client

1. **Clients** (or **Credentials**) → **Create client** → type **Web application**, name `Home Assistant`.
2. **Authorized redirect URIs** → **Add URI** → exactly `https://my.home-assistant.io/redirect/oauth`
3. **Create**. Keep the **Client ID** and **Client secret** open for the next step.

### 1e. Connect Google Tasks in Home Assistant

Do this in a browser (Chrome on the phone, or a computer), not in the Companion app. The app can't finish Google's sign-in and leaves a blank screen.

1. Open Home Assistant in the browser and sign in.
2. **Settings → Devices & services → Add integration → Google Tasks**.
3. Paste the Client ID and secret when asked for application credentials.
4. Sign in with your Google account. *"Google hasn't verified this app"* is expected, since it's your own app: **Advanced → Go to … (unsafe) → Continue**, and allow Tasks.
5. If my.home-assistant.io asks for your Home Assistant address, give its IP address, like `http://<IP address>:8123`. Android often can't open `homeassistant.local`, which also gives a blank page.

You now have a to-do list per Google Tasks list, e.g. `todo.my_tasks`.

## 2. Install Nudge

With HACS: ⋮ → **Custom repositories** → `https://github.com/heyimdownhere/nudge`, type **Integration** → download **Nudge** → restart Home Assistant.

By hand: copy `custom_components/nudge` from the latest [release](https://github.com/heyimdownhere/nudge/releases) into your config folder and restart.

## 3. Add the integration

**Settings → Devices & services → Add integration → Nudge**. Pick the task list Gemini saves to (usually My Tasks) and the person to track. Nudge suggests that person's phone; their watch gets the notifications through it.

You don't have to make zones first. If you name a place without one, Nudge asks you where it is.

## 4. Settings

**Settings → Devices & services → Nudge → Configure**:

| Setting | Default | |
|---|---|---|
| Normal / High / Urgent: repeat every | 60 / 15 / 5 min | 0 = remind once |
| Snooze button | 15 min | |
| Quiet hours | 22:00–07:00 | Repeats wait until they end. Same start and end = off |
| Quiet hours for urgent reminders too | off | |
| If you're already there when you make the reminder | wait | "When I get home" said at home: wait for the next arrival, or remind now |
| Fetch Google Tasks every | 30 s | The minimum. Home Assistant itself only fetches every 30 minutes. Nudge also fetches when you arrive or leave |
| Also read these lists | lists named after a zone | |
| Find unknown places on OpenStreetMap | on | Off: you only get *I'm here now* and *Pick on map* |
| Search this far from home | 30 km | |
| Size of new zones | 150 m | |
| Anthropic API key | empty | See step 6 |
| Claude: max calls a day | 100 | 0 = never ask |

## 5. Try it

1. Say *"Hey Google, remind me to test Nudge when I leave home"*. If Gemini replies that Google Tasks doesn't support location-based alerts, ignore it; that's the part Nudge does.
2. Within about 30 seconds it's on the Nudge screen under Waiting.
3. Leave home. You get "📍 Leaving home" with your task. Tap **✅ Done** and it's ticked off in Google Tasks too.

To add tasks from a dashboard: edit it → **Add card** → **Nudge quick add** ([README](../README.md#quick-add-card)).

## 6. Claude (optional)

For wordings the built-in rules can't read, at about $0.0001 a task.

1. Sign in at <https://platform.claude.com> (the Claude Console, which is separate from the claude.ai app). **Settings → Billing** shows your credit. A few dollars lasts years here, but prepaid credit expires after one. If credit you expected isn't there, check the organization switcher at the top left.
2. **Settings → API keys → Create key**, name it `Nudge`, and copy it (it's shown once).
3. Paste it into Nudge's settings → **Anthropic API key** → Submit.

The first run asks once about each existing task the rules can't read, about $0.004 for 40 tasks. After that only new or renamed ones.

## 7. Zones for stations and other groups

A place matches every zone with that word in its name. Call your stations "Train - Central" and "Train - Westfield", and "when I get to the train" works at all of them.

## 8. Voice with Home Assistant Assist

The sentences work as soon as Nudge is installed (the [README](../README.md#voice-without-gemini) lists them). To talk to Assist:

- Phone: Android Settings → Apps → **Default apps** → **Digital assistant app** → **Home Assistant**. A long press on the power or home button now opens Assist instead of Gemini.
- Watch: add the **Assist** tile from the Home Assistant Wear OS app.
- Home Assistant Voice speaker: say the wake word, then the sentence.

To check it without a phone: Settings → Voice assistants → ⋮ → *Try it*, and type *what's on my Costco list*.

## Troubleshooting

| What you see | What to do |
|---|---|
| *Access blocked: … has not completed the Google verification process* (403) | The Google app is still in Testing: fill in the Branding links and publish it (1c) |
| Blank page after signing in to Google | Sign in from a browser instead of the Companion app, and give my.home-assistant.io your IP address instead of `homeassistant.local` (1e) |
| A spoken reminder doesn't show up | Wait 30 seconds, then check that Gemini saved it to Google Tasks |
| "Add X to my Costco list" ends up in Google Keep, or Gemini refuses | Say it to Assist (step 8), or tell Gemini "remind me to get X at Costco" |
| Assist says it's "not aware of any device called …" | Check that Nudge is loaded, and use one of the sentences in the README |
| A reminder needs a place | Answer the "📍 Where is …?" notification, use Pick on map, or add a zone with that word in its name |
| A plain task became a reminder, or the other way round | Rename it in Google Tasks |
| A notification stays after ✅ Done | The phone missed the message that removes it. Tap Done again |
| A task isn't in its project | On the Nudge screen → Projects, tap the project and add the name it was heard as |
| The dashboard doesn't know the Nudge quick add card | Restart Home Assistant after installing or updating Nudge, then reload the page (in the app: close it and open it again) |
| Anything else | Look for "nudge" in Settings → System → Logs, or download the diagnostics from Nudge's ⋮ menu. They hold the last 300 entries: tasks the rules couldn't read, Claude's answers and cost, place searches and problems |
