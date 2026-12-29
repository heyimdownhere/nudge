// Nudge: the quick-add dashboard card. One box for a reminder or to-do in plain words. nudge.add
// reads the sentence on the server and answers how it was read; nothing is parsed here.
// Loaded on every Home Assistant page (panel.py), so it stays small and doesn't import the panel.

const HINT = "Name a place to be reminded there. Without one it's a plain to-do.";
const NOT_RUNNING = "Nudge isn't running. Check it in Settings → Devices & services.";
const RESULT_MS = 20000; // how long "added" stays before the hint is back
const MAX_PLACES = 8; // place buttons when the card doesn't choose its own
// Names the rules can read after "at" (parser.py: no digits or odd punctuation).
const SPEAKABLE = /^[\p{L}_][\p{L}_\s’'&.-]*$/u;

class NudgeQuickAddCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  // Home Assistant builds the visual editor from this.
  static getConfigForm() {
    const labels = { title: "Title", entity: "Nudge setup", hide_places: "Hide the place buttons", places: "Places" };
    const helpers = {
      entity: "Only needed if you have more than one.",
      places: `Which zones get a button. Empty: home and up to ${MAX_PLACES - 1} others.`,
    };
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "hide_places", selector: { boolean: {} } },
        { name: "places", selector: { entity: { domain: "zone", multiple: true } } },
        { name: "entity", selector: { entity: { filter: { integration: "nudge", domain: "sensor" } } } },
      ],
      computeLabel: ({ name }) => labels[name],
      computeHelper: ({ name }) => helpers[name],
    };
  }

  setConfig(config) {
    if (config.places !== undefined && !Array.isArray(config.places)) throw new Error("places must be a list of zones, like zone.home");
    this._config = config;
    this._sensorId = null;
    this._seen = undefined; // look at the zones again
    if (!this._root) this._build();
    this._titleEl.textContent = config.title || "";
    this._titleEl.hidden = !config.title;
    if (this._hass) this.hass = this._hass;
  }

  getCardSize() {
    return this._config?.title ? 4 : 3;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) return;
    // hass is set on every state change anywhere: only look further when the Nudge sensor changed.
    const sensor = this._sensor();
    if (sensor === this._seen) return;
    this._seen = sensor;
    const running = !!sensor?.attributes.todo_entity;
    if (running !== this._running) {
      this._running = running;
      this._form.classList.toggle("off", !running);
      this._button.setAttribute("aria-disabled", !running);
      this._idle();
    }
    this._drawPlaces();
  }

  // The Nudge sensor this card adds through; undefined (or without attributes) when Nudge isn't loaded.
  _sensor() {
    const { states, entities } = this._hass;
    const id = this._config.entity || this._sensorId;
    if (id && states[id]) return states[id];
    if (this._config.entity) return undefined;
    const sensor = Object.values(states).find((s) => {
      if (!s.entity_id.startsWith("sensor.")) return false;
      const reg = entities?.[s.entity_id];
      return reg ? reg.platform === "nudge" : Array.isArray(s.attributes.reminders) && !!s.attributes.todo_entity;
    });
    this._sensorId = sensor?.entity_id;
    return sensor;
  }

  // -- adding ---------------------------------------------------------------

  async _add() {
    const text = this._input.value.trim();
    if (this._busy) return;
    if (!this._running) return this._show("bad", "Not added", NOT_RUNNING);
    if (!text) return this._input.focus();
    this._setBusy(true);
    try {
      const { response } = await this._hass.callWS({
        type: "call_service",
        domain: "nudge",
        service: "add",
        service_data: { text, list: this._seen.attributes.todo_entity },
        return_response: true,
      });
      this._input.value = "";
      this._markPlaces();
      this._places.scrollLeft = 0;
      const priority = response.priority === "normal" ? "" : `. ${response.priority[0].toUpperCase()}${response.priority.slice(1)} priority`;
      this._show("ok", response.text, response.understood + priority, response);
    } catch (err) {
      this._input.setAttribute("aria-invalid", "true");
      this._show("bad", "Not added", err?.message || "Home Assistant didn't answer. Try again.");
    } finally {
      this._setBusy(false);
    }
  }

  _setBusy(busy) {
    this._busy = busy;
    this._input.readOnly = busy;
    this._form.classList.toggle("busy", busy);
    this._button.setAttribute("aria-disabled", busy || !this._running);
  }

  // The line under the box. The box above never moves: this area keeps its height.
  _show(kind, head, text, added = null) {
    clearTimeout(this._timer);
    this._added = added;
    this._status.className = `status ${kind}`;
    this._icon.setAttribute("icon", { ok: "mdi:check-circle", bad: "mdi:alert-circle" }[kind] || "mdi:map-marker-radius");
    this._head.textContent = head;
    this._head.title = head;
    this._text.textContent = text;
    this._open.hidden = !added;
    this._open.textContent = added?.needs_place ? "Set place" : "Open";
    if (kind === "ok") this._timer = setTimeout(() => this._idle(), RESULT_MS);
  }

  _idle() {
    this._input.removeAttribute("aria-invalid");
    this._show("", "", this._running ? HINT : NOT_RUNNING);
  }

  // The Nudge screen, at what was just added (once the sensor has it); its map for a place without a zone.
  _openNudge() {
    const { kind, text, place, needs_place } = this._added;
    const item = (this._seen?.attributes.reminders || []).findLast((r) => r.text === text && r.place === place);
    let path = "/nudge";
    if (item) path += `/${needs_place && item.status === "no zone" ? "pick" : "item"}/${encodeURIComponent(item.uid)}`;
    else if (kind === "todo" || kind === "label") path += "/todo";
    history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  // -- place buttons ----------------------------------------------------------
  // Each one writes its words after the task, so you see (and can change) what will be read.

  _phrases() {
    const { places, hide_places } = this._config;
    if (hide_places) return [];
    const { states } = this._hass;
    const nameOf = (id) => states[id]?.attributes.friendly_name || "";
    let zones = (places || []).filter((id) => states[id]);
    if (!places?.length) {
      zones = Object.keys(states)
        .filter((id) => id.startsWith("zone.") && id !== "zone.home" && !states[id].attributes.passive)
        .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
      if (states["zone.home"]) zones.unshift("zone.home");
      zones = zones.filter((id) => id === "zone.home" || SPEAKABLE.test(nameOf(id))).slice(0, MAX_PLACES);
    }
    return zones.flatMap((id) => {
      if (id === "zone.home") return [["home-import-outline", "when I get home"], ["home-export-outline", "when I leave home"]];
      return SPEAKABLE.test(nameOf(id)) ? [["map-marker-outline", `at ${nameOf(id)}`]] : [];
    });
  }

  _drawPlaces() {
    const phrases = this._running ? this._phrases() : [];
    const key = JSON.stringify(phrases);
    if (key === this._placesKey) return;
    this._placesKey = key;
    this._places.hidden = !phrases.length;
    this._places.replaceChildren(
      ...phrases.map(([name, phrase]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.phrase = phrase;
        const icon = document.createElement("ha-icon");
        icon.setAttribute("icon", `mdi:${name}`);
        button.append(icon, phrase);
        return button;
      })
    );
    this._markPlaces();
  }

  // The button whose words end the text now, if any.
  _picked() {
    const text = this._input.value.trimEnd().toLowerCase();
    return [...this._places.children].find((b) => {
      const phrase = b.dataset.phrase.toLowerCase();
      return text === phrase || text.endsWith(` ${phrase}`);
    });
  }

  _markPlaces() {
    const picked = this._picked();
    for (const b of this._places.children) b.setAttribute("aria-pressed", b === picked);
  }

  _pickPlace(button) {
    if (this._busy) return;
    const input = this._input;
    const picked = this._picked();
    let task = input.value.trimEnd();
    if (picked) task = task.slice(0, -picked.dataset.phrase.length).trimEnd();
    input.value = button === picked ? task : `${task} ${button.dataset.phrase}`;
    if (!task) {
      input.focus(); // the task still has to be typed, in front of the place
      input.setSelectionRange(0, 0);
    }
    this._typed();
  }

  _typed() {
    this._markPlaces();
    if (this._status.className !== "status ") this._idle();
  }

  // -- drawing ------------------------------------------------------------------

  _build() {
    this._root = this.attachShadow({ mode: "open" });
    this._root.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <h2 hidden></h2>
        <form autocomplete="off">
          <input type="text" enterkeyhint="done" autocapitalize="sentences" placeholder="Buy milk when I get home"
            aria-label="New reminder or to-do" aria-describedby="text">
          <button type="submit" aria-label="Add"><ha-icon icon="mdi:plus"></ha-icon></button>
        </form>
        <div class="places" role="group" aria-label="Add a place" hidden></div>
        <div class="status">
          <ha-icon aria-hidden="true"></ha-icon>
          <div class="said" role="status"><div class="head"></div><div class="text" id="text"></div></div>
          <button type="button" class="open" hidden></button>
        </div>
      </ha-card>`;
    const $ = (s) => this._root.querySelector(s);
    this._titleEl = $("h2");
    this._form = $("form");
    this._input = $("input");
    this._button = $("form button");
    this._places = $(".places");
    this._status = $(".status");
    this._icon = $(".status ha-icon");
    this._head = $(".head");
    this._text = $(".text");
    this._open = $(".open");
    this._form.addEventListener("submit", (e) => {
      e.preventDefault();
      this._add();
    });
    this._input.addEventListener("input", () => this._typed());
    // Keeps the box focused, so the phone's keyboard doesn't close and move everything.
    this._places.addEventListener("mousedown", (e) => e.preventDefault());
    this._places.addEventListener("click", (e) => {
      const button = e.target.closest("button");
      if (button) this._pickPlace(button);
    });
    this._open.addEventListener("click", () => this._openNudge());
  }

  disconnectedCallback() {
    if (this._added) this._idle(); // back on the dashboard later: start clean
  }
}

const STYLE = `
:host { display: block; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
ha-card { display: block; padding: 12px 12px 8px; color: var(--primary-text-color); overflow: hidden; }
h2 { margin: 0 4px 10px; font-size: 16px; font-weight: 500; line-height: 24px; }
button, input { font: inherit; color: inherit; }
button { cursor: pointer; -webkit-tap-highlight-color: transparent; }
button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
form {
  display: flex; align-items: center; height: 56px; padding: 0 6px 0 16px; border-radius: 28px;
  background: var(--secondary-background-color); border: 2px solid transparent; transition: border-color .15s;
}
form:focus-within { border-color: var(--primary-color); }
input {
  flex: 1; min-width: 0; height: 100%; padding: 0; border: 0; outline: 0; background: none;
  font-size: 16px; text-overflow: ellipsis;
}
input::placeholder { color: var(--secondary-text-color); opacity: 1; }
form button {
  flex: none; width: 44px; height: 44px; margin-left: 8px; padding: 0; border: 0; border-radius: 50%;
  display: grid; place-items: center; background: var(--primary-color); color: var(--text-primary-color, #fff);
}
form.off button { opacity: .4; cursor: default; }
form.busy button { animation: nudge-wait 1s ease-in-out infinite alternate; cursor: default; }
@keyframes nudge-wait { to { opacity: .35; } }
.places {
  display: flex; gap: 6px; margin: 6px -12px 0; padding: 4px 12px; overflow-x: auto; scrollbar-width: none;
  scroll-padding: 0 12px;
}
.places::-webkit-scrollbar { display: none; }
.places button {
  flex: none; display: inline-flex; align-items: center; gap: 4px; height: 44px; padding: 0 11px 0 8px;
  border: 1px solid var(--divider-color); border-radius: 22px; background: none; font-size: 13px; white-space: nowrap;
}
.places ha-icon { --mdc-icon-size: 18px; color: var(--secondary-text-color); }
.places button[aria-pressed="true"] { border-color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
.places button[aria-pressed="true"] ha-icon { color: var(--primary-color); }
.status { display: flex; align-items: center; gap: 10px; min-height: 64px; padding: 0 4px; }
.status > ha-icon { flex: none; --mdc-icon-size: 24px; color: var(--secondary-text-color); }
.status.ok > ha-icon { color: var(--success-color, #43a047); }
.status.bad > ha-icon { color: var(--error-color, #db4437); }
.said { flex: 1; min-width: 0; }
.head { font-size: 14px; font-weight: 500; line-height: 20px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.head:empty { display: none; }
.text {
  font-size: 13px; line-height: 18px; color: var(--secondary-text-color); overflow: hidden; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2;
}
.bad .text { color: var(--primary-text-color); -webkit-line-clamp: 4; }
.open {
  flex: none; height: 44px; padding: 0 12px; margin-right: -4px; border: 0; border-radius: 22px; background: none;
  color: var(--primary-color); font-size: 14px; font-weight: 500;
}
@media (prefers-reduced-motion: reduce) { form.busy button { animation: none; opacity: .4; } }
`;

// After an update an open app can load this file twice: define once.
if (!customElements.get("nudge-quick-add-card")) {
  customElements.define("nudge-quick-add-card", NudgeQuickAddCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "nudge-quick-add-card",
    name: "Nudge quick add",
    description: "Add a reminder or to-do in plain words.",
    preview: true,
    documentationURL: "https://github.com/heyimdownhere/nudge#quick-add-card",
  });
}
