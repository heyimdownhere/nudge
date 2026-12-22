// Nudge: the sidebar screen. A plain web component (no build step, no imports):
// Home Assistant sets `hass` on every state change, we redraw the list from the
// Nudge reminders sensor(s), and act through nudge.done / nudge.snooze / todo.add_item.
// The To-do section is the rest of the task list (tasks without a place), read with
// todo/item/list and ticked off with todo.update_item. The Projects tab groups every task
// by the project its title names ("... in moonbase"); nudge.save_label edits the names.

const ICON_HOME = "mdi:home-variant";
const ICON_PLACE = "mdi:map-marker";
const EXAMPLES = [
  "Buy milk when I get home",
  "Batteries at Costco",
  "Take the bins out when I leave work",
  "Urgent: call the vet when I get home",
];

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
// "jean's house" -> "Jean's House" (\b\w would also capitalise the s after the apostrophe)
const title = (place) =>
  place === "home" ? "Home" : String(place || "").replace(/(^|[\s\-/])(\w)/g, (m, sep, c) => sep + c.toUpperCase());

function minutesUntil(iso) {
  if (!iso) return null;
  const m = Math.round((new Date(iso) - Date.now()) / 60000);
  return Number.isFinite(m) ? m : null;
}

class NudgePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._busy = new Set(); // uids with a tap in flight: drawn faded, buttons off
    this._gone = new Set(); // uids ticked off here: hidden until the sensor drops them
    this._lastStates = null;
    this._todos = []; // open tasks in the list, from todo/item/list (plain to-dos are picked out in _data)
    this._todoOpen = false; // "Show all" pressed on the To-do section
    // Three tabs: "reminders" (nag until done), "todo" (place lists + plain to-dos) and
    // "projects" (tasks from both by project, and the names projects and categories go by).
    this._tab = TABS.includes(localStorage.getItem("nudge-tab")) ? localStorage.getItem("nudge-tab") : "reminders";
    this._focus = null; // what a tapped notification points at: { uid } or { zone }
    // To-do tab order: "due" (date groups), "place" (by zone), "category", "project"
    this._sort = ["place", "category", "project"].includes(localStorage.getItem("nudge-sort")) ? localStorage.getItem("nudge-sort") : "due";
  }

  set narrow(v) {
    this._narrow = v;
    if (this._menu) this._menu.narrow = v;
  }

  set panel(v) {
    this._panel = v;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built) this._build();
    if (this._menu) this._menu.hass = hass;
    // Redraw only when a Nudge sensor changed: hass is set on every state change anywhere
    // in HA, and redrawing then would cut a swipe or a tap short.
    const sensors = this._sensors();
    const sig = sensors.map((s) => `${s.entity_id}@${s.last_updated}`).join("|");
    if (sig !== this._lastSig) {
      this._lastSig = sig;
      this._render();
    }
    // A list's state is its open count: re-read the items when one of the lists changes.
    const lists = this._lists();
    const tsig = lists.map((l) => `${l}@${hass.states[l]?.last_updated}`).join("|");
    if (tsig !== this._todoSig) {
      this._todoSig = tsig;
      this._loadTodos();
    }
    if (!this._pickChecked) {
      this._pickChecked = true; // first data in: a pick link from the notification can be served now
      this._checkPickLink();
    }
  }

  // -- data ---------------------------------------------------------------

  _sensors() {
    const hass = this._hass;
    const ids = Object.keys(hass.states).filter((id) => {
      if (!id.startsWith("sensor.")) return false;
      const reg = hass.entities && hass.entities[id];
      if (reg) return reg.platform === "nudge";
      return Array.isArray(hass.states[id].attributes.reminders); // registry not loaded yet
    });
    return ids.map((id) => hass.states[id]);
  }

  // Every to-do list Nudge reads (main list first).
  _lists() {
    const sensors = this._sensors();
    const lists = sensors.flatMap((s) => s.attributes.todo_lists || [s.attributes.todo_entity]).filter(Boolean);
    return [...new Set(lists)];
  }

  _data() {
    const sensors = this._sensors();
    const merged = (attr) => Object.assign({}, ...sensors.map((s) => s.attributes[attr] || {}));
    const labels = merged("task_labels"); // uid -> { project, category, text without the label }
    const items = [];
    for (const s of sensors) {
      for (const r of s.attributes.reminders || []) {
        if (r.uid && this._gone.has(r.uid)) continue;
        items.push({ ...r, text: labels[r.uid]?.text || r.text, todo: r.list || s.attributes.todo_entity, snooze: s.attributes.snooze_minutes || 15 });
      }
    }
    const todo = sensors.map((s) => s.attributes.todo_entity).find(Boolean);
    // Plain to-dos: open tasks Nudge doesn't track (a task with a place is a reminder above).
    const tracked = new Set(sensors.flatMap((s) => (s.attributes.reminders || []).map((r) => r.uid)));
    const plain = mergeCopies(
      this._todos
        .filter((t) => !tracked.has(t.uid) && !this._gone.has(t.uid))
        .map((t) => ({ uid: t.uid, text: labels[t.uid]?.text || t.summary, summary: t.summary, due: t.due || null, todo: t.list, plain: true }))
    ).sort(byDue);
    return {
      found: sensors.length > 0,
      todo,
      plain,
      placeOptions: sensors.map((s) => s.attributes.place_options).find(Boolean) || {},
      categories: merged("categories"), // name -> what else it's called
      projects: merged("projects"),
      categoryOf: (uid) => labels[uid]?.category || null,
      projectOf: (uid) => labels[uid]?.project || null,
      reminding: items.filter((i) => i.status === "reminding"),
      noZone: items.filter((i) => i.status === "no zone"),
      waiting: items.filter((i) => i.status === "waiting"),
      lists: items.filter((i) => i.status === "on list"),
    };
  }

  // Open items of every list, each tagged with its list (ticking off goes back there).
  async _loadTodos() {
    const lists = this._lists();
    if (!lists.length || !this._hass.callWS) {
      this._todos = [];
      return;
    }
    const seq = (this._todoSeq = (this._todoSeq || 0) + 1);
    const todos = [];
    const failed = [];
    for (const list of lists) {
      try {
        const res = await this._hass.callWS({ type: "todo/item/list", entity_id: list });
        todos.push(...(res.items || []).filter((t) => t.status === "needs_action").map((t) => ({ ...t, list })));
      } catch (err) {
        failed.push(`${this._hass.states[list]?.attributes.friendly_name || list}: ${err.message || err}`);
        console.warn("Nudge: couldn't read the to-do list", list, err);
      }
    }
    if (seq !== this._todoSeq) return; // a newer read is on its way
    this._todos = todos;
    this._todoError = failed.length ? failed.join("; ") : null;
    this._render();
  }

  // -- actions ------------------------------------------------------------

  async _act(uid, service) {
    if (!uid || this._busy.has(uid)) return;
    if (service === "map") return this._openMap(uid);
    const item = this._item(uid);
    this._busy.add(uid);
    this._render();
    try {
      if (item && item.plain) {
        // A plain to-do: Nudge has nothing to do with it, so tick it off (every copy) in the list itself.
        await this._setStatus(item, "completed");
      } else {
        await this._hass.callService("nudge", service, { uid });
      }
      if (service === "done") {
        for (const u of item?.uids || [uid]) this._gone.add(u);
        if (item) this._undoToast(item);
      }
    } catch (err) {
      this._toast(`Couldn't ${service === "done" ? "tick that off" : "snooze that"}: ${err.message || err}`);
    } finally {
      this._busy.delete(uid);
      this._render();
    }
  }

  async _add() {
    const input = this._input;
    const text = input.value.trim();
    const todo = this._data().todo;
    if (!text || !todo) return;
    this._addBtn.disabled = true;
    try {
      await this._hass.callService("todo", "add_item", { item: text }, { entity_id: todo });
      input.value = "";
      this._hint(`Added. Nudge will pick it up in a few seconds.`, "ok");
    } catch (err) {
      this._hint(`Couldn't add it: ${err.message || err}`, "bad");
    } finally {
      this._addBtn.disabled = false;
    }
  }

  _hint(text, kind) {
    this._hintEl.textContent = text;
    this._hintEl.className = `hint ${kind || ""}`;
    clearTimeout(this._hintTimer);
    if (kind) this._hintTimer = setTimeout(() => this._hint(this._defaultHint), 6000);
  }

  // -- pick on map ----------------------------------------------------------
  // For a place Nudge couldn't find: tap (or search) to drop a pin, Save makes the zone
  // through nudge.set_place, the same code the phone's "Use it" button runs.

  async _openMap(uid) {
    const r = this._data().noZone.find((i) => i.uid === uid);
    if (!r) return;
    let ml;
    try {
      ml = await loadMapLibre();
      // Inside Home Assistant this panel sits several shadow roots deep, so the map's CSS
      // must be added to our own root (document-wide CSS can't reach in here).
      this._addMapCss();
    } catch (err) {
      this._toast(`Couldn't load the map: ${err.message || err}`);
      return;
    }
    const cfg = this._hass.config || {};
    const home = [cfg.longitude || 0, cfg.latitude || 0]; // MapLibre order: [lng, lat]
    const guess = r.suggestion && r.suggestion.latitude != null ? [r.suggestion.longitude, r.suggestion.latitude] : null;
    const radius = this._sensors()[0]?.attributes.zone_radius_m || 150;

    const sheet = document.createElement("div");
    sheet.className = "sheet";
    sheet.innerHTML = `
      <div class="sheet-box" role="dialog" aria-label="Pick ${esc(title(r.place))} on the map">
        <div class="sheet-head">
          <div><div class="sheet-title">Where is ${esc(title(r.place))}?</div>
            <div class="sheet-sub">Tap the map to drop the pin, drag it to fine-tune.</div></div>
          <button class="x" aria-label="Close"><ha-icon icon="mdi:close"></ha-icon></button>
        </div>
        <form class="search" autocomplete="off">
          <ha-icon icon="mdi:magnify"></ha-icon>
          <input type="search" enterkeyhint="search" placeholder="Search an address or shop" value="${esc(title(r.place))}">
        </form>
        <div class="results"></div>
        <div class="map"></div>
        <div class="sheet-foot">
          <div class="picked">No pin yet</div>
          <button class="save" disabled><ha-icon icon="mdi:map-marker-check"></ha-icon>Save place</button>
        </div>
      </div>`;
    this.shadowRoot.appendChild(sheet);
    const $ = (s) => sheet.querySelector(s);
    // OpenFreeMap "liberty": OpenStreetMap data in a clean, Google-like style. Free, no key.
    const map = new ml.Map({
      container: $(".map"),
      style: "https://tiles.openfreemap.org/styles/liberty",
      center: guess || home,
      zoom: guess ? 16 : 13,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    map.touchZoomRotate.disableRotation();
    map.on("load", () => {
      // Flat buildings read better on a phone than 3D ones. The style draws flat buildings
      // only up to zoom 14 and 3D above it, so: hide the 3D layer, keep the flat one at all zooms.
      if (map.getLayer("building-3d")) map.setLayoutProperty("building-3d", "visibility", "none");
      if (map.getLayer("building")) map.setLayerZoomRange("building", 13, 24);
    });
    // A few minor icons are missing from the style's sprite: draw nothing instead of logging.
    map.on("styleimagemissing", (e) => map.addImage(e.id, { width: 1, height: 1, data: new Uint8Array(4) }));
    map.addControl(new ml.NavigationControl({ showCompass: false }), "top-right");
    new ml.Marker({ element: homeDot() }).setLngLat(home).addTo(map);

    let pin = null;
    const save = $(".save");
    const ringReady = new Promise((ok) => map.on("load", ok));
    const drawRing = async (lngLat) => {
      await ringReady;
      const data = ringGeoJson(lngLat, radius);
      const src = map.getSource("zone");
      if (src) return src.setData(data);
      map.addSource("zone", { type: "geojson", data });
      map.addLayer({ id: "zone-fill", type: "fill", source: "zone", paint: { "fill-color": "#2fd36b", "fill-opacity": 0.15 } });
      map.addLayer({ id: "zone-line", type: "line", source: "zone", paint: { "line-color": "#1fa652", "line-width": 2 } });
    };
    const place = (lngLat, label) => {
      if (!pin) {
        pin = new ml.Marker({ element: pinElement(), anchor: "bottom", draggable: true }).setLngLat(lngLat).addTo(map);
        pin.on("drag", () => drawRing(pin.getLngLat()));
        pin.on("dragend", () => ($(".picked").textContent = coords(pin.getLngLat())));
      } else {
        pin.setLngLat(lngLat);
      }
      drawRing(pin.getLngLat());
      $(".picked").textContent = label || coords(pin.getLngLat());
      save.disabled = false;
    };
    if (guess) place(guess, `OpenStreetMap's guess: ${r.suggestion.label || ""}`);
    map.on("click", (e) => place(e.lngLat));
    setTimeout(() => map.resize(), 60); // sized after the sheet is on screen

    const close = () => {
      map.remove();
      sheet.remove();
    };
    $(".x").addEventListener("click", close);
    sheet.addEventListener("click", (e) => e.target === sheet && close());

    $(".search").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $(".search input").value.trim();
      if (!q) return;
      const box = $(".results");
      box.innerHTML = `<div class="res muted">Searching…</div>`;
      try {
        // OpenStreetMap search, nearest to home first (same source as Nudge's own lookup)
        const d = 0.6; // ~65 km box to prefer nearby results; not a hard limit
        const url =
          `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=6&q=${encodeURIComponent(q)}` +
          `&viewbox=${home[0] - d},${home[1] + d},${home[0] + d},${home[1] - d}`;
        const hits = await (await fetch(url, { headers: { Accept: "application/json" } })).json();
        if (!hits.length) {
          box.innerHTML = `<div class="res muted">Nothing found. Try the street address, or tap the map.</div>`;
          return;
        }
        box.innerHTML = hits
          .map((h, i) => `<button class="res" data-i="${i}"><ha-icon icon="mdi:map-marker-outline"></ha-icon><span>${esc(h.display_name)}</span></button>`)
          .join("");
        box.querySelectorAll("[data-i]").forEach((b) =>
          b.addEventListener("click", () => {
            const h = hits[+b.dataset.i];
            const ll = [+h.lon, +h.lat];
            map.jumpTo({ center: ll, zoom: 17 });
            place(ll, h.display_name);
            box.innerHTML = "";
          })
        );
      } catch (err) {
        box.innerHTML = `<div class="res muted">Search failed (${esc(err.message || err)}). Tap the map instead.</div>`;
      }
    });

    save.addEventListener("click", async () => {
      if (!pin) return;
      const { lat, lng } = pin.getLngLat();
      save.disabled = true;
      save.lastChild.textContent = "Saving…";
      try {
        await this._hass.callService("nudge", "set_place", { uid, latitude: +lat.toFixed(6), longitude: +lng.toFixed(6) });
        this._toast(`Saved the ${title(r.place)} zone. Its reminders will now fire there.`);
        close();
      } catch (err) {
        save.disabled = false;
        save.lastChild.textContent = "Save place";
        this._toast(`Couldn't save the place: ${err.message || err}`);
      }
    });
  }

  _addMapCss() {
    if (mapCss && !this.shadowRoot.querySelector("style.maplibre")) {
      const st = document.createElement("style");
      st.className = "maplibre";
      st.textContent = mapCss;
      this.shadowRoot.prepend(st);
    }
  }

  // Swipe a reminder left or right to tick it off (same as Done, with Undo). Pointer events
  // cover touch and mouse; touch-action: pan-y leaves vertical scrolling to the browser.
  _swipeSetup(content) {
    const end = (commit) => {
      const s = this._swipe;
      if (!s) return;
      this._swipe = null;
      if (s.horizontal) this._swallowClick = true;
      const front = s.front;
      front.style.transition = "transform .2s ease-out";
      if (commit) {
        front.style.transform = `translateX(${s.dx < 0 ? -110 : 110}%)`;
        setTimeout(() => this._act(s.uid, "done"), 180);
      } else {
        front.style.transform = "";
        s.el.classList.remove("armed", "left", "right");
      }
      if (this._renderAfterSwipe && !commit) {
        this._renderAfterSwipe = false;
        setTimeout(() => this._render(), 220);
      }
    };
    content.addEventListener("pointerdown", (e) => {
      const el = e.target.closest("[data-swipe]");
      if (!el || this._busy.has(el.dataset.swipe) || (e.pointerType === "mouse" && e.button !== 0)) return;
      this._swallowClick = false;
      this._swipe = { el, front: el.querySelector(".swipe-front"), uid: el.dataset.swipe, x0: e.clientX, y0: e.clientY, dx: 0, horizontal: null, id: e.pointerId };
    });
    content.addEventListener("pointermove", (e) => {
      const s = this._swipe;
      if (!s || e.pointerId !== s.id) return;
      const dx = e.clientX - s.x0;
      const dy = e.clientY - s.y0;
      if (s.horizontal === null) {
        if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
        s.horizontal = Math.abs(dx) > Math.abs(dy) * 1.2;
        if (!s.horizontal) return void (this._swipe = null); // a scroll: let it be
        s.el.setPointerCapture?.(e.pointerId);
        s.front.style.transition = "none";
      }
      s.dx = dx;
      s.front.style.transform = `translateX(${dx}px)`;
      s.el.classList.toggle("left", dx < 0);
      s.el.classList.toggle("right", dx > 0);
      s.el.classList.toggle("armed", Math.abs(dx) > s.el.offsetWidth * 0.35);
    });
    content.addEventListener("pointerup", () => {
      const s = this._swipe;
      end(!!(s && s.horizontal && s.el.classList.contains("armed")));
    });
    content.addEventListener("pointercancel", () => end(false));
  }

  _item(uid) {
    const d = this._data();
    return [...d.reminding, ...d.noZone, ...d.waiting, ...d.lists, ...d.plain].find((i) => i.uid === uid);
  }

  // "Done" with Undo: undo reopens the task in the list, and Nudge picks it up again
  // on its next read (a few seconds), as a waiting reminder.
  _undoToast(item) {
    this.dispatchEvent(
      new CustomEvent("hass-notification", {
        detail: {
          message: `Done: ${item.text}`,
          duration: 6000,
          action: {
            text: "Undo",
            action: async () => {
              try {
                await this._setStatus(item, "needs_action");
                for (const u of item.uids || [item.uid]) this._gone.delete(u);
                if (item.plain) this._loadTodos();
                this._render();
              } catch (err) {
                this._toast(`Couldn't undo: ${err.message || err}`);
              }
            },
          },
        },
        bubbles: true,
        composed: true,
      })
    );
  }

  // Every copy of a (merged) task, or just the one.
  async _setStatus(item, status) {
    for (const u of item.uids || [item.uid]) {
      await this._hass.callService("todo", "update_item", { item: u, status }, { entity_id: item.todo });
    }
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  // -- drawing --------------------------------------------------------------

  _build() {
    this._built = true;
    this._defaultHint = "Say it the way you'd tell Gemini. A place on its own makes a list item.";
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div class="toolbar">
        <span class="menu"></span>
        <div class="brand"><span class="logo"><ha-icon icon="mdi:map-marker-radius"></ha-icon></span><span class="brand-name">Nudge</span></div>
        <div class="tabs" role="tablist">
          <button role="tab" data-tab="reminders"><ha-icon icon="mdi:bell-outline"></ha-icon><span class="tab-l">Reminders</span><span class="tab-n"></span></button>
          <button role="tab" data-tab="todo"><ha-icon icon="mdi:format-list-checks"></ha-icon><span class="tab-l">To-do</span><span class="tab-n"></span></button>
          <button role="tab" data-tab="projects"><ha-icon icon="mdi:folder-outline"></ha-icon><span class="tab-l">Projects</span><span class="tab-n"></span></button>
        </div>
      </div>
      <main>
        <section class="stats"></section>
        <form class="add" autocomplete="off">
          <ha-icon icon="mdi:plus-circle-outline"></ha-icon>
          <input type="text" enterkeyhint="done" placeholder="" aria-label="New reminder">
          <button type="submit">Add</button>
        </form>
        <div class="hint"></div>
        <div class="content"></div>
      </main>`;
    const root = this.shadowRoot;
    // The sidebar button (only shown on phones), from Home Assistant's own frontend.
    if (customElements.get("ha-menu-button")) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.narrow = this._narrow;
      root.querySelector(".menu").appendChild(this._menu);
    }
    this._input = root.querySelector("input");
    this._example = EXAMPLES[Math.floor(Math.random() * EXAMPLES.length)];
    this._addBtn = root.querySelector(".add button");
    this._hintEl = root.querySelector(".hint");
    this._hint(this._defaultHint);
    root.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      this._add();
    });
    root.querySelector(".tabs").addEventListener("click", (e) => {
      const tab = e.target.closest("[data-tab]");
      if (tab) this._showTab(tab.dataset.tab);
    });
    root.querySelector(".stats").addEventListener("click", (e) => {
      const tile = e.target.closest("[data-filter]");
      if (!tile) return;
      this._filter = this._filter === tile.dataset.filter ? null : tile.dataset.filter;
      this._render();
    });
    this._swipeSetup(root.querySelector(".content"));
    root.querySelector(".content").addEventListener("click", (e) => {
      if (this._swallowClick) return void (this._swallowClick = false); // the end of a swipe, not a tap
      if (e.target.closest("[data-more]")) {
        this._todoOpen = !this._todoOpen;
        return void this._render();
      }
      const edit = e.target.closest("[data-edit]");
      if (edit) return void this._openTodo(edit.dataset.edit);
      const label = e.target.closest("[data-label]");
      if (label) return void this._openLabel(label.dataset.kind, label.dataset.label);
      const timing = e.target.closest("[data-timing]");
      if (timing) return void this._openTiming(timing.dataset.timing);
      if (e.target.closest("[data-clear-old]")) return void this._openClearOld();
      const sort = e.target.closest("[data-sort]");
      if (sort) {
        this._sort = sort.dataset.sort;
        localStorage.setItem("nudge-sort", this._sort);
        return void this._render();
      }
      const btn = e.target.closest("[data-uid]");
      if (btn) this._act(btn.dataset.uid, btn.dataset.act);
    });
  }

  _render() {
    if (!this._built || !this._hass) return;
    if (this._swipe) return void (this._renderAfterSwipe = true); // don't yank the row from under a finger
    const d = this._data();
    this._view = d; // what the rows read while drawing
    const root = this.shadowRoot;
    root.querySelector(".add").hidden = !d.todo;
    this._hintEl.hidden = !d.todo;

    const listCount = d.lists.length;
    const listPlaces = new Set(d.lists.map((i) => i.place)).size;
    const reminderCount = d.reminding.length + d.waiting.length + d.noZone.length;
    const todoCount = listCount + d.plain.length;
    const onTodo = this._tab === "todo";
    const onProjects = this._tab === "projects";
    const inProjects = [...d.reminding, ...d.noZone, ...d.waiting, ...d.lists, ...d.plain].filter((i) => d.projectOf(i.uid));
    for (const btn of root.querySelectorAll("[data-tab]")) {
      const on = btn.dataset.tab === this._tab;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-selected", on);
      const n = { todo: todoCount, projects: inProjects.length, reminders: reminderCount }[btn.dataset.tab];
      const tag = btn.querySelector(".tab-n");
      tag.textContent = n || "";
      tag.classList.toggle("hot", btn.dataset.tab === "reminders" && d.reminding.length > 0);
    }
    this._input.placeholder = onProjects ? `Fix the menu in ${Object.keys(d.projects)[0] || "my project"}` : onTodo ? "Fix the squeaky door at home" : this._example;
    root.querySelector(".stats").hidden = onProjects;
    root.querySelector(".stats").innerHTML = onTodo
      ? `${stat(listCount, listPlaces ? `On ${listPlaces} place list${listPlaces > 1 ? "s" : ""}` : "On place lists", "cool", "mdi:map-marker-check-outline", "lists", this._filter)}
         ${stat(d.plain.length, "To-do", "cool", "mdi:format-list-checks", "todo", this._filter)}`
      : `${stat(d.reminding.length, "Reminding now", "hot", "mdi:bell-ring", "hot", this._filter)}
         ${stat(d.waiting.length + d.noZone.length, "Waiting", "", "mdi:map-marker-outline", "waiting", this._filter)}`;

    const content = root.querySelector(".content");
    if (!d.found) {
      content.innerHTML = empty("mdi:map-marker-question", "Nudge isn't running", "Add the Nudge integration in Settings → Devices & services.");
      return;
    }
    if (onProjects) {
      content.innerHTML = this._projectsTab(inProjects, d);
      return void this._showFocus();
    }
    if (!(onTodo ? todoCount : reminderCount)) {
      content.innerHTML = onTodo
        ? empty("mdi:check-circle-outline", "Nothing to do", "Add one above. “… at Costco” puts it on Costco's list.")
        : empty("mdi:check-circle-outline", "All clear", "Nothing to nag you about. Add one above or ask Assist.");
      return;
    }

    // A tapped count tile shows only its group (tap it again for everything).
    const tabOf = { hot: "reminders", waiting: "reminders", lists: "todo", todo: "todo" };
    const show = (group) => tabOf[group] === this._tab && (!this._filter || this._filter === group);
    const shown = { hot: d.reminding.length, waiting: d.waiting.length + d.noZone.length, lists: d.lists.length, todo: d.plain.length };
    if (this._filter && !shown[this._filter]) {
      const what = { hot: "Nothing is reminding you right now.", waiting: "No reminders waiting.", lists: "Your place lists are empty.", todo: "Nothing left to do." };
      content.innerHTML = empty("mdi:filter-variant-remove", what[this._filter], "Tap the highlighted box again to see everything.");
      return;
    }
    let html = "";
    if (show("hot") && d.reminding.length) {
      html += `<h2><span class="pulse"></span>Reminding now</h2>`;
      html += d.reminding.map((r) => this._hotCard(r)).join("");
    }
    if (show("waiting") && d.noZone.length) {
      html += `<h2>Needs a place</h2>`;
      html += `<div class="card warn"><div class="note"><ha-icon icon="mdi:map-search-outline"></ha-icon>
        <span>Nudge doesn't know where these places are yet. Tap <b>Pick on map</b> to show it where, or answer “Where is…?” on your phone.</span></div>
        ${groupBy(d.noZone).map(([place, rs]) => this._placeBlock(place, rs, "no-zone")).join("")}</div>`;
    }
    if (show("waiting") && d.waiting.length) {
      html += `<h2>Waiting</h2>`;
      html += groupBy(d.waiting).map(([place, rs]) => `<div class="card">${this._placeBlock(place, rs, "waiting")}</div>`).join("");
    }
    if (onTodo) html += sortBar(this._sort);
    if (onTodo && (this._sort === "category" || this._sort === "project")) {
      html += this._labelBlocks(this._sort, [...(show("lists") ? d.lists : []), ...(show("todo") ? d.plain : [])], d);
    } else {
      if (show("lists") && d.lists.length) {
        html += `<h2>Place to-dos</h2>`;
        html += groupBy(d.lists).map(([place, rs]) => `<div class="card">${this._placeBlock(place, rs, "list")}</div>`).join("");
      }
      if (show("todo") && d.plain.length) {
        html += this._sort === "place" ? this._noPlaceBlock(d.plain) : this._todoBlock(d.plain);
      }
    }
    if (show("todo") && this._todoError) html += `<div class="hint bad">Couldn't read the to-do list: ${esc(this._todoError)}</div>`;
    content.innerHTML = html;
    this._showFocus();
  }

  // Point out what the tapped notification was about: scroll to it once, and outline it for a
  // few seconds (redraws in between keep the outline).
  _showFocus() {
    const f = this._focus;
    if (!f) return;
    const attr = f.uid ? "data-swipe" : "data-zone-card";
    const el = this.shadowRoot.querySelector(`[${attr}="${CSS.escape(f.uid || f.zone)}"]`);
    if (!el) return;
    el.classList.add("focus");
    if (f.shown) return;
    f.shown = true;
    requestAnimationFrame(() => el.scrollIntoView({ block: "center", behavior: "smooth" }));
    setTimeout(() => {
      if (this._focus === f) this._focus = null;
      this.shadowRoot.querySelectorAll(".focus").forEach((e) => e.classList.remove("focus"));
    }, FOCUS_MS);
  }

  _showTab(tab) {
    if (tab === this._tab) return;
    this._tab = tab;
    this._filter = null; // a count box belongs to one tab
    localStorage.setItem("nudge-tab", tab);
    this._render();
  }

  // "Pick on map" on the phone's "Where is X?" notification opens /nudge/pick/<uid> (0.6.1-0.6.6
  // used /nudge?pick=<uid>, still understood): open the map for it straight away, then go back
  // to plain /nudge so a reload doesn't reopen it. Already answered: just show the screen.
  _checkPickLink() {
    if (!this._hass || this.shadowRoot.querySelector(".sheet")) return;
    const loc = window.location;
    const at = loc.pathname.match(/\/(item|list)\/([^/?#]+)/);
    if (at) {
      history.replaceState(history.state, "", loc.pathname.replace(/\/(item|list)\/.*/, ""));
      return void this._openFrom(at[1], decodeURIComponent(at[2]));
    }
    if (/\/todo\/?$/.test(loc.pathname)) {
      // "Open" on a place list notification: the To-do tab
      history.replaceState(history.state, "", loc.pathname.replace(/\/todo\/?$/, ""));
      return void this._showTab("todo");
    }
    const m = loc.pathname.match(/\/pick\/([^/?#]+)/);
    const uid = m ? decodeURIComponent(m[1]) : new URLSearchParams(loc.search).get("pick");
    if (!uid) return;
    history.replaceState(history.state, "", loc.pathname.replace(/\/pick\/.*/, ""));
    this._showTab("reminders");
    if (this._data().noZone.some((r) => r.uid === uid)) this._openMap(uid);
  }

  // A tapped notification: /nudge/item/<uid> (a reminder) or /nudge/list/<zone> (a place's list).
  _openFrom(kind, id) {
    const item = kind === "item" ? this._item(id) : this._data().lists.find((r) => r.zone === id);
    if (!item) this._toast(kind === "item" ? "That one's already done." : `Nothing left on ${title(id)}'s list.`);
    this._focus = item ? (kind === "item" ? { uid: id } : { zone: id }) : null;
    this._filter = null;
    this._tab = kind === "list" || item?.kind === "list" ? "todo" : "reminders";
    if (kind === "list" && !["due", "place"].includes(this._sort)) this._sort = "place"; // the only orders with zone cards
    this._render();
  }

  connectedCallback() {
    this._onLocation = () => this._checkPickLink();
    window.addEventListener("location-changed", this._onLocation);
    window.addEventListener("popstate", this._onLocation);
    this._checkPickLink();
  }

  disconnectedCallback() {
    window.removeEventListener("location-changed", this._onLocation);
    window.removeEventListener("popstate", this._onLocation);
  }

  _hotCard(r) {
    const busy = this._busy.has(r.uid);
    const where = r.when === "leave" ? "Leaving" : "At";
    const next = minutesUntil(r.next_at);
    const bits = [
      `${where} ${esc(title(r.place))}`,
      r.times_reminded > 1 ? `reminded ${r.times_reminded}×` : r.times_reminded === 1 ? "reminded once" : "",
      next !== null && next > 0 ? `again in ${next} min` : "",
    ].filter(Boolean);
    return swipeable(r.uid, `
      <div class="card hot swipe-front ${busy ? "busy" : ""} ${esc(r.priority)}">
        <div class="hot-text">${prio(r.priority)}${esc(r.text)}${this._tags(r.uid)}</div>
        <div class="meta">${bits.join(" · ")}</div>
        <div class="actions">
          <button class="done" data-uid="${esc(r.uid)}" data-act="done" ${busy ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon>Done</button>
          <button class="ghost" data-uid="${esc(r.uid)}" data-act="snooze" ${busy ? "disabled" : ""}><ha-icon icon="mdi:alarm-snooze"></ha-icon>${esc(r.snooze)} min</button>
        </div>
      </div>`, "card-swipe");
  }

  // Tasks without a place, in groups by due date: Overdue (most recent first, the first
  // LATE_SHOWN unless opened), Today, Upcoming, No date. Copies of one task are one row.
  _todoBlock(items) {
    const groups = { late: [], today: [], soon: [], none: [] };
    for (const t of items) groups[dueGroup(t.due)].push(t);
    groups.late.reverse();
    const open = this._todoOpen || this._filter === "todo";
    const old = oldTodos(items);
    const row = (t) => this._todoRow(t, { hideToday: true });
    let html = "";
    for (const [key, label] of [["late", "Overdue"], ["today", "Today"], ["soon", "Upcoming"], ["none", "No date"]]) {
      const list = groups[key];
      if (!list.length) continue;
      const shown = key === "late" && !open ? list.slice(0, LATE_SHOWN) : list;
      html += `<div class="sub ${key}">${label}<span class="count">${list.length}</span></div>${shown.map(row).join("")}`;
      if (key === "late" && list.length > LATE_SHOWN && this._filter !== "todo") {
        html += `<button class="more" data-more>${open ? "Show fewer" : `Show all ${list.length} overdue`}</button>`;
      }
      if (key === "late" && old.length) {
        html += `<button class="more quiet" data-clear-old><ha-icon icon="mdi:broom"></ha-icon>Clear ${old.length} overdue more than ${OLD_DAYS} days</button>`;
      }
    }
    return `<h2>To-do</h2><div class="card todo">${html}</div>`;
  }

  // One to-do row: tick, text (×copies, category, place), due date. Tap the text for the sheet.
  _todoRow(t, { hideToday = false, showPlace = false, hide = null } = {}) {
    const busy = this._busy.has(t.uid);
    const due = dueLabel(t.due);
    const uids = t.uids || [t.uid];
    const copies = uids.length > 1 ? `<span class="copies" title="In your list ${uids.length} times">×${uids.length}</span>` : "";
    const place = showPlace && !t.plain ? `<span class="tag place"><ha-icon icon="${t.place === "home" ? ICON_HOME : ICON_PLACE}"></ha-icon>${esc(title(t.place))}</span>` : "";
    return swipeable(t.uid, `
      <div class="row swipe-front ${busy ? "busy" : ""}">
        <button class="tick" title="Done" aria-label="Mark ${esc(t.text)} done" data-uid="${esc(t.uid)}" data-act="done" ${busy ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon></button>
        <div class="row-text editable" data-edit="${esc(t.uid)}" title="Due date, zone, project, category">${esc(t.text)}${copies}${place}${this._tags(t.uid, hide)}</div>
        ${due && !(hideToday && dueGroup(t.due) === "today") ? `<span class="due ${due.kind}">${esc(due.text)}</span>` : ""}
      </div>`);
  }

  // Sort by place: the zones' lists stay as they are; the rest is "No place", by due date.
  _noPlaceBlock(items) {
    return `<h2>No place</h2><div class="card todo">${items.map((t) => this._todoRow(t)).join("")}</div>`;
  }

  // A task's project and category, except the kind the rows are grouped by already.
  _tags(uid, hide) {
    const project = hide !== "project" && this._view.projectOf(uid);
    const category = hide !== "category" && this._view.categoryOf(uid);
    return (project ? `<span class="tag project"><ha-icon icon="mdi:folder-outline"></ha-icon>${esc(project)}</span>` : "")
      + (category ? `<span class="tag">${esc(category)}</span>` : "");
  }

  // Tasks grouped by "project" or "category": [[name, tasks], ...] in the order offered, then [null, the rest].
  _byLabel(kind, items, d) {
    const of = kind === "project" ? d.projectOf : d.categoryOf;
    const groups = new Map(Object.keys(kind === "project" ? d.projects : d.categories).map((n) => [n, []]));
    const none = [];
    for (const t of [...items].sort(byDue)) (groups.get(of(t.uid)) || none).push(t);
    return [...groups, [null, none]];
  }

  // To-do tab sorted by project or category: one card each, unlabelled last.
  _labelBlocks(kind, items, d) {
    return this._byLabel(kind, items, d)
      .filter(([, list]) => list.length)
      .map(([name, list]) => `<h2>${name ? esc(name) : `No ${kind}`}<span class="count">${list.length}</span></h2>
        <div class="card todo">${list.map((t) => this._todoRow(t, { showPlace: true, hide: kind })).join("")}</div>`)
      .join("") || empty("mdi:check-circle-outline", "Nothing to do", "Add one above.");
  }

  // The Projects tab: every project with open tasks (reminders too), then all the names, to edit.
  _projectsTab(items, d) {
    const cards = this._byLabel("project", items, d)
      .filter(([name, list]) => name && list.length)
      .map(([name, list]) => `<div class="card"><div class="place">
          <div class="place-head"><span class="place-icon list"><ha-icon icon="mdi:folder-outline"></ha-icon></span>
            <span class="place-name">${esc(name)}</span>
            <button class="timing" data-kind="project" data-label="${esc(name)}" title="What else it's called"><ha-icon icon="mdi:microphone-outline"></ha-icon>Names</button>
            <span class="count">${list.length}</span></div>
          ${list.map((t) => this._todoRow(t, { showPlace: true, hide: "project" })).join("")}</div></div>`)
      .join("");
    const chips = (kind, labels) => `<div class="opts chips">${Object.entries(labels)
      .map(([n, also]) => `<button class="opt" data-kind="${kind}" data-label="${esc(n)}">${esc(n)}${also.length ? `<span class="also">+${also.length}</span>` : ""}</button>`)
      .join("")}<button class="opt ghosted" data-kind="${kind}" data-label=""><ha-icon icon="mdi:plus"></ha-icon>New</button></div>`;
    return `${cards ? `<h2>Open in projects</h2>${cards}` : ""}
      <h2>All projects</h2>
      <div class="sec-note names">Say “… in moonbase” and the task lands there; a close spelling is fine. Tap one to add other names you call it.</div>
      ${chips("project", d.projects)}
      <h2>Categories</h2>
      ${chips("category", d.categories)}`;
  }

  // -- sheets: a to-do's date and zone, a zone's timing, clearing old to-dos ----------

  _sheet(titleText, sub, body) {
    this.shadowRoot.querySelector(".sheet")?.remove();
    const sheet = document.createElement("div");
    sheet.className = "sheet small";
    sheet.innerHTML = `
      <div class="sheet-box" role="dialog" aria-label="${esc(titleText)}">
        <div class="sheet-head">
          <div><div class="sheet-title">${esc(titleText)}</div><div class="sheet-sub">${sub}</div></div>
          <button class="x" aria-label="Close"><ha-icon icon="mdi:close"></ha-icon></button>
        </div>
        <div class="sheet-body">${body}</div>
      </div>`;
    this.shadowRoot.appendChild(sheet);
    const close = () => sheet.remove();
    sheet.querySelector(".x").addEventListener("click", close);
    sheet.addEventListener("click", (e) => e.target === sheet && close());
    return { sheet, close };
  }

  // Zones by the name the person's state shows there ("home", "Costco"): Home first, then A to Z.
  _zoneNames() {
    return Object.values(this._hass.states)
      .filter((st) => st.entity_id.startsWith("zone."))
      .map((st) => (st.entity_id === "zone.home" ? "home" : st.attributes.friendly_name || st.entity_id.slice(5)))
      .sort((a, b) => (a === "home" ? -1 : b === "home" ? 1 : a.localeCompare(b)));
  }

  // Runs a change from a sheet: busy while it runs, toast after, the list re-read.
  async _change(close, work, okText) {
    try {
      await work();
      close();
      this._toast(okText);
    } catch (err) {
      this._toast(`Couldn't do that: ${err.message || err}`);
    }
    this._loadTodos();
  }

  _openTodo(uid) {
    const item = this._item(uid);
    if (!item) return;
    const d = this._data();
    const reminder = !item.plain && item.kind !== "list"; // its place is part of "when I get to ..."
    const zones = this._zoneNames();
    const here = item.plain ? null : item.zone;
    const due = item.plain ? dueLabel(item.due) : null;
    const extra = item.plain ? item.uids.slice(1) : [];
    const dueOpts = [["Today", 0], ["Tomorrow", 1], ["Next week", 7]]
      .map(([label, d]) => `<button class="opt" data-due="${dayIso(d)}">${label}</button>`)
      .join("");
    const body = `
      ${item.plain ? `
        <div class="sec">Due</div>
        <div class="opts">${dueOpts}
          <label class="opt date"><ha-icon icon="mdi:calendar"></ha-icon><input type="date" value="${esc(item.due || "")}" aria-label="Pick a date"></label>
          ${item.due ? `<button class="opt ghosted" data-due="">No date</button>` : ""}</div>` : ""}
      ${reminder ? "" : `<div class="sec">${item.plain ? "Put it on a zone's list" : "Move to another zone"}</div>
      <div class="sec-note">${item.plain
        ? "It then shows on your phone when you're there (renamed “… at Home” in your task list)."
        : item.on_zone_list ? `It's on the ${esc(title(item.place))} list, so it belongs there; another zone renames it “… at Costco”.`
        : "Or take it off, back to a plain to-do."}${extra.length ? " The extra copies are ticked off." : ""}</div>
      <div class="opts">${zones.map((z) => `<button class="opt ${z === here ? "on" : ""}" data-zone="${esc(z)}" ${z === here ? "disabled" : ""}><ha-icon icon="${z === "home" ? ICON_HOME : ICON_PLACE}"></ha-icon>${esc(title(z))}</button>`).join("")}
        ${item.plain || item.on_zone_list ? "" : `<button class="opt ghosted" data-zone="">No place</button>`}</div>`}
      ${pickLabel("project", d.projects, d.projectOf(item.uid))}
      ${pickLabel("category", d.categories, d.categoryOf(item.uid))}
      ${extra.length ? `
        <div class="sec">In your list ${item.uids.length} times</div>
        <div class="opts"><button class="opt" data-merge><ha-icon icon="mdi:merge"></ha-icon>Merge into one</button></div>` : ""}`;
    const sub = item.plain ? (due ? `Due: ${esc(due.text)}` : "No due date") : reminder ? `${item.when === "leave" ? "When you leave" : "When you get to"} ${esc([title(item.place), item.days && `on ${item.days}`, item.time].filter(Boolean).join(" "))}` : `On ${esc(title(item.place))}'s list`;
    const { sheet, close } = this._sheet(item.text, sub, body);
    const dropExtra = async () => {
      for (const u of extra) {
        await this._hass.callService("todo", "update_item", { item: u, status: "completed" }, { entity_id: item.todo });
        this._gone.add(u);
      }
    };
    const setDue = (value) =>
      this._change(close, async () => {
        for (const u of item.uids) {
          await this._hass.callService("todo", "update_item", { item: u, due_date: value || null }, { entity_id: item.todo });
        }
      }, value ? `Due: ${dueLabel(value).text}` : "Due date removed");
    sheet.querySelectorAll("[data-due]").forEach((b) => b.addEventListener("click", () => setDue(b.dataset.due)));
    sheet.querySelector('input[type="date"]')?.addEventListener("change", (e) => e.target.value && setDue(e.target.value));
    sheet.querySelectorAll("[data-zone]").forEach((b) =>
      b.addEventListener("click", () => {
        const zone = b.dataset.zone;
        this._change(close, async () => {
          await dropExtra();
          await this._hass.callService("nudge", "move_to_place", { uid: item.uid, zone });
        }, zone ? `On ${title(zone)}'s list now` : "Back to a plain to-do");
      })
    );
    sheet.querySelector("[data-merge]")?.addEventListener("click", () => this._change(close, dropExtra, "Merged into one"));
    const setLabel = (kind, name) =>
      this._change(close, async () => {
        for (const u of item.uids || [item.uid]) await this._hass.callService("nudge", `set_${kind}`, { uid: u, [kind]: name });
      }, name ? `${title(kind)}: ${name}` : `${title(kind)} removed`);
    sheet.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => setLabel(b.dataset.kind, b.dataset.pick)));
    sheet.querySelectorAll(".newcat").forEach((form) =>
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const name = form.querySelector("input").value.trim();
        if (name) setLabel(form.dataset.kind, name);
      })
    );
  }

  // A project's or category's other names (for saying it), or a new one (name = "").
  _openLabel(kind, name) {
    const d = this._data();
    let also = [...((kind === "project" ? d.projects : d.categories)[name] || [])];
    const example = name || "moonbase";
    const { sheet, close } = this._sheet(name || `New ${kind}`, kind === "project" ? "Project" : "Category", `
      ${name ? "" : `<div class="sec">Name</div><div class="opts"><input class="field name" type="text" maxlength="40" placeholder="${kind === "project" ? "moonbase" : "Garden"}" aria-label="Name"></div>`}
      <div class="sec">Also called</div>
      <div class="opts also-list"></div>
      <form class="opts add-also"><input class="field" type="text" maxlength="40" placeholder="${kind === "project" ? "moon crew" : "yard work"}" aria-label="Another name" enterkeyhint="done"><button class="opt" type="submit"><ha-icon icon="mdi:plus"></ha-icon>Add</button></form>
      <div class="sec-note">“Remind me to … in ${esc(example)}” works with any of these, and close spellings count. Spaces, dashes and capitals don't matter.</div>
      <div class="sheet-foot"><div class="picked">${name ? `<button class="opt ghosted" data-delete><ha-icon icon="mdi:delete-outline"></ha-icon>Delete</button>` : ""}</div><button class="save">Save</button></div>`);
    const input = sheet.querySelector(".add-also input");
    const draw = () => {
      sheet.querySelector(".also-list").innerHTML = also.map((a, i) => `<button class="opt on" data-i="${i}" title="Remove">${esc(a)} ✕</button>`).join("");
    };
    const addTyped = () => {
      const a = input.value.trim();
      if (a && !also.some((x) => x.toLowerCase() === a.toLowerCase())) also.push(a);
      input.value = "";
      draw();
    };
    draw();
    sheet.querySelector(".also-list").addEventListener("click", (e) => {
      const b = e.target.closest("[data-i]");
      if (b) also.splice(+b.dataset.i, 1);
      draw();
    });
    sheet.querySelector(".add-also").addEventListener("submit", (e) => {
      e.preventDefault();
      addTyped();
    });
    sheet.querySelector(".save").addEventListener("click", () => {
      addTyped(); // typed but not added yet: it was meant to be saved
      const label = name || sheet.querySelector(".name").value.trim();
      if (!label) return void this._toast(`Give the ${kind} a name first`);
      this._change(close, () => this._hass.callService("nudge", "save_label", { kind, name: label, aliases: also }), `Saved ${label}`);
    });
    const del = sheet.querySelector("[data-delete]");
    del?.addEventListener("click", () => {
      if (!del.classList.contains("sure")) {
        del.classList.add("sure");
        del.lastChild.textContent = "Tap again to delete";
        return;
      }
      this._change(close, () => this._hass.callService("nudge", "delete_label", { kind, name }), `Deleted ${name}; its tasks are still there`);
    });
  }

  _openTiming(zone) {
    const cur = this._data().placeOptions[zone] || { delay: 0, daily: false, times: [] };
    let delay = cur.delay;
    let times = [...(cur.times || [])];
    const body = `
      <div class="sec">Show the list on your phone</div>
      <div class="opts">${DELAYS.map((d) => `<button class="opt ${d === delay ? "on" : ""}" data-delay="${d}">${d ? `After ${d} min` : "On arrival"}</button>`).join("")}</div>
      <div class="sec-note">After some time there: nothing is sent if you leave sooner. Quiet hours hold it till morning.</div>
      <label class="check"><input type="checkbox" ${cur.daily ? "checked" : ""}> At most once a day</label>
      <div class="sec">While you're there, also at</div>
      <div class="opts times"></div>
      <div class="sec-note">The list shows again at these times if you're there and something is on it. Not in quiet hours.</div>
      <div class="sheet-foot"><div class="picked"></div><button class="save">Save</button></div>`;
    const { sheet, close } = this._sheet(`${title(zone)} to-dos`, "When they show up", body);
    const timesBox = sheet.querySelector(".times");
    const drawTimes = () => {
      timesBox.innerHTML =
        times.map((t) => `<button class="opt on" data-time="${t}" title="Remove">${esc(clock(t))} ✕</button>`).join("") +
        (times.length < MAX_TIMES
          ? `<span class="opt date"><input type="time" step="900" aria-label="Add a time"><button class="add-time" title="Add">+</button></span>`
          : "");
      timesBox.querySelectorAll("[data-time]").forEach((b) =>
        b.addEventListener("click", () => {
          times = times.filter((t) => t !== b.dataset.time);
          drawTimes();
        })
      );
      timesBox.querySelector(".add-time")?.addEventListener("click", () => {
        const t = timesBox.querySelector("input").value.slice(0, 5); // "HH:MM"
        if (t && !times.includes(t)) times = [...times, t].sort();
        drawTimes();
      });
    };
    drawTimes();
    sheet.querySelectorAll("[data-delay]").forEach((b) =>
      b.addEventListener("click", () => {
        delay = +b.dataset.delay;
        sheet.querySelectorAll("[data-delay]").forEach((o) => o.classList.toggle("on", o === b));
      })
    );
    sheet.querySelector(".save").addEventListener("click", () => {
      const daily = sheet.querySelector(".check input").checked;
      this._change(close, () => this._hass.callService("nudge", "set_place_options", { zone, delay_minutes: delay, once_a_day: daily, times }),
        `${title(zone)}: ${timingLabel({ delay, daily, times }).toLowerCase()}`);
    });
  }

  _openClearOld() {
    const d = this._data();
    const old = oldTodos(d.plain);
    if (!old.length) return;
    const body = `
      <div class="old-list">${old.map((t) => `<div class="old-row"><span>${esc(t.text)}</span><span class="due late">${esc(dueLabel(t.due).text)}</span></div>`).join("")}</div>
      <div class="sheet-foot"><div class="picked">They're ticked off in your task list. Undo brings them back.</div>
        <button class="save"><ha-icon icon="mdi:broom"></ha-icon>Tick off ${old.length}</button></div>`;
    const { sheet, close } = this._sheet(`Clear ${old.length} old to-dos?`, `Overdue more than ${OLD_DAYS} days`, body);
    sheet.querySelector(".save").addEventListener("click", async () => {
      sheet.querySelector(".save").disabled = true;
      const done = [];
      try {
        for (const t of old) {
          await this._setStatus(t, "completed");
          for (const u of t.uids) this._gone.add(u);
          done.push(t);
        }
      } catch (err) {
        this._toast(`Stopped after ${done.length}: ${err.message || err}`);
      }
      close();
      this._render();
      if (done.length) this._bulkUndo(done);
    });
  }

  _bulkUndo(items) {
    this.dispatchEvent(
      new CustomEvent("hass-notification", {
        detail: {
          message: `Cleared ${items.length} old to-dos`,
          duration: 8000,
          action: {
            text: "Undo",
            action: async () => {
              for (const t of items) {
                await this._setStatus(t, "needs_action");
                for (const u of t.uids) this._gone.delete(u);
              }
              this._loadTodos();
            },
          },
        },
        bubbles: true,
        composed: true,
      })
    );
  }

  _placeBlock(place, rs, kind) {
    const icon = place === "home" ? ICON_HOME : kind === "list" ? "mdi:cart-outline" : ICON_PLACE;
    const rows = rs
      .map((r) => {
        const busy = this._busy.has(r.uid);
        const trigger =
          kind !== "waiting" ? "" : `<span class="when ${r.when}"><ha-icon icon="${r.when === "leave" ? "mdi:logout" : "mdi:login"}"></ha-icon>${esc(triggerLabel(r))}</span>`;
        return swipeable(r.uid, `
          <div class="row swipe-front ${busy ? "busy" : ""}">
            <button class="tick" title="Done" aria-label="Mark ${esc(r.text)} done" data-uid="${esc(r.uid)}" data-act="done" ${busy ? "disabled" : ""}><ha-icon icon="mdi:check"></ha-icon></button>
            <div class="row-text ${kind === "list" ? "editable" : ""}" ${kind === "list" ? `data-edit="${esc(r.uid)}" title="Zone, project, category"` : ""}>${prio(r.priority)}${esc(r.text)}${this._tags(r.uid)}</div>
            ${trigger}
          </div>`);
      })
      .join("");
    return `
      <div class="place" ${kind === "list" && rs[0].zone ? `data-zone-card="${esc(rs[0].zone)}"` : ""}>
        <div class="place-head"><span class="place-icon ${kind}"><ha-icon icon="${icon}"></ha-icon></span>
          <span class="place-name">${esc(title(place))}</span>
          ${kind === "no-zone"
            ? `<button class="pick" data-uid="${esc(rs[0].uid)}" data-act="map"><ha-icon icon="mdi:map-marker-plus-outline"></ha-icon>Pick on map</button>`
            : kind === "list" && rs[0].zone
            ? `<button class="timing" data-timing="${esc(rs[0].zone)}" title="When this list shows on your phone"><ha-icon icon="mdi:timer-outline"></ha-icon>${esc(timingLabel(this._data().placeOptions[rs[0].zone]))}</button>`
            : `<span class="count">${rs.length}</span>`}</div>
        ${rows}
      </div>`;
  }
}

const TABS = ["reminders", "todo", "projects"];
const FOCUS_MS = 4000; // how long the thing a notification points at stays outlined
const LATE_SHOWN = 5; // overdue to-dos shown before "Show all"
const OLD_DAYS = 60; // "Clear old" offers to-dos overdue longer than this
const DELAYS = [0, 5, 10, 20, 30, 60]; // minutes there before a zone's list shows
const MAX_TIMES = 6; // set times per zone (place_options.MAX_TIMES)

// "on arrival, weekdays after 6 PM"; there already, waiting for its time: "after 6 PM, you're here".
function triggerLabel(r) {
  if (r.opens_at && r.time) return `${r.time}, you’re here`;
  const limits = [r.days, r.time].filter(Boolean).join(" ");
  return `${r.when === "leave" ? "on leaving" : "on arrival"}${limits ? `, ${limits}` : ""}`;
}

// Google Tasks due dates are days ("2026-12-12"): compare them as local calendar days.
function parseDay(due) {
  const [y, m, d] = due.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
}

function dueLabel(due) {
  if (!due || !/^\d{4}-\d\d-\d\d/.test(due)) return null;
  const day = parseDay(due);
  const now = new Date();
  const n = daysFromToday(due);
  const date = day.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    ...(day.getFullYear() !== now.getFullYear() ? { year: "numeric" } : {}),
  });
  if (n < 0) return { kind: "late", text: n === -1 ? "Yesterday" : date };
  if (n === 0) return { kind: "today", text: "Today" };
  return { kind: "", text: n === 1 ? "Tomorrow" : date };
}

function dayIso(offset) {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function daysFromToday(due) {
  const now = new Date();
  return Math.round((parseDay(due) - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
}

function dueGroup(due) {
  if (!due) return "none";
  const n = daysFromToday(due);
  return n < 0 ? "late" : n === 0 ? "today" : "soon";
}

function oldTodos(items) {
  return items.filter((t) => t.due && daysFromToday(t.due) < -OLD_DAYS);
}

// The same task added more than once ("take my vitamins" twice) is one row; ticking it
// off completes every copy. The row keeps the latest due date.
function mergeCopies(items) {
  const byText = new Map();
  for (const t of items) {
    const k = `${t.todo}|${t.summary.toLowerCase().replace(/[.!\s]+$/, "").replace(/\s+/g, " ").trim()}`;
    const seen = byText.get(k);
    if (!seen) byText.set(k, { ...t, uids: [t.uid] });
    else {
      seen.uids.push(t.uid);
      if (t.due && (!seen.due || t.due > seen.due)) seen.due = t.due;
    }
  }
  return [...byText.values()];
}

function sortBar(current) {
  const opt = (key, label, icon) =>
    `<button class="${key === current ? "on" : ""}" data-sort="${key}" aria-pressed="${key === current}"><ha-icon icon="${icon}"></ha-icon>${label}</button>`;
  return `<div class="sortbar"><span>Sort by</span>${opt("due", "Due date", "mdi:calendar")}${opt("place", "Place", "mdi:map-marker-outline")}${opt("category", "Category", "mdi:tag-outline")}${opt("project", "Project", "mdi:folder-outline")}</div>`;
}

// The choices for a task's project or category in its sheet, with a box for a new one.
function pickLabel(kind, labels, current) {
  const choices = Object.keys(labels)
    .map((n) => `<button class="opt ${n === current ? "on" : ""}" data-kind="${kind}" data-pick="${esc(n)}" ${n === current ? "disabled" : ""}>${esc(n)}</button>`)
    .join("");
  return `<div class="sec">${title(kind)}</div>
    <div class="opts">${choices}
      <form class="opt newcat" data-kind="${kind}"><input type="text" maxlength="40" placeholder="New…" aria-label="New ${kind}" enterkeyhint="done"></form>
      ${current ? `<button class="opt ghosted" data-kind="${kind}" data-pick="">None</button>` : ""}</div>`;
}

function timingLabel(o) {
  if (!o) return "On arrival";
  const times = (o.times || []).map(clock).join(", ");
  return (o.delay ? `After ${o.delay} min` : "On arrival") + (o.daily ? " · once a day" : "") + (times ? ` · ${times}` : "");
}

// "14:00" -> "2 PM", "10:30" -> "10:30 AM"
function clock(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  return `${h % 12 || 12}${m ? `:${String(m).padStart(2, "0")}` : ""} ${h < 12 ? "AM" : "PM"}`;
}

function byDue(a, b) {
  if (!a.due !== !b.due) return a.due ? -1 : 1; // undated last
  return (a.due || "").localeCompare(b.due || "") || a.text.localeCompare(b.text);
}

const coords = (ll) => `Pin at ${ll.lat.toFixed(5)}, ${ll.lng.toFixed(5)}`;

// MapLibre GL ships inside the integration (frontend/maplibre, BSD-3): no CDN needed.
// Its CSS has to live inside our shadow root, so it is fetched once as text.
let mapPromise = null;
let mapCss = "";
function loadMapLibre() {
  if (!mapPromise) {
    const base = new URL("maplibre/", import.meta.url);
    mapPromise = (async () => {
      mapCss = await (await fetch(new URL("maplibre-gl.css", base))).text();
      if (!window.maplibregl) {
        await new Promise((ok, fail) => {
          const s = document.createElement("script");
          s.src = new URL("maplibre-gl.js", base).href;
          s.onload = ok;
          s.onerror = () => fail(new Error("maplibre-gl.js didn't load"));
          document.head.appendChild(s);
        });
      }
      return window.maplibregl;
    })().catch((err) => {
      mapPromise = null; // try again next time
      throw err;
    });
  }
  return mapPromise;
}

function pinElement() {
  const el = document.createElement("div");
  el.className = "nudge-pin";
  el.innerHTML = `<svg viewBox="0 0 32 44" width="32" height="44"><path d="M16 1C7.7 1 1 7.6 1 15.9 1 27 16 43 16 43s15-16 15-27.1C31 7.6 24.3 1 16 1z" fill="#2fd36b" stroke="#04220f" stroke-width="2"/><circle cx="16" cy="16" r="5.5" fill="#04220f"/></svg>`;
  return el;
}

function homeDot() {
  const el = document.createElement("div");
  el.className = "home-dot";
  el.title = "Home";
  return el;
}

// The zone as a 64-point polygon, `meters` around the pin (what HA's zone will cover).
function ringGeoJson(lngLat, meters) {
  const { lng, lat } = lngLat.lng !== undefined ? lngLat : { lng: lngLat[0], lat: lngLat[1] };
  const dLat = meters / 111320;
  const dLng = meters / (111320 * Math.cos((lat * Math.PI) / 180));
  const ring = [];
  for (let i = 0; i <= 64; i++) {
    const a = (i / 64) * 2 * Math.PI;
    ring.push([lng + dLng * Math.cos(a), lat + dLat * Math.sin(a)]);
  }
  return { type: "Feature", geometry: { type: "Polygon", coordinates: [ring] } };
}

// A reminder that can be swiped away: a coloured "Done" layer under the sliding front.
function swipeable(uid, front, extra = "") {
  return `<div class="swipe ${extra}" data-swipe="${esc(uid)}">
    <div class="swipe-bg"><span class="sb-l"><ha-icon icon="mdi:check-circle"></ha-icon>Done</span><span class="sb-r">Done<ha-icon icon="mdi:check-circle"></ha-icon></span></div>
    ${front}</div>`;
}

function groupBy(items) {
  const m = new Map();
  for (const i of items) m.set(i.place, [...(m.get(i.place) || []), i]);
  // Home first, then A to Z
  return [...m.entries()].sort(([a], [b]) => (a === "home" ? -1 : b === "home" ? 1 : a.localeCompare(b)));
}

function prio(p) {
  if (p === "urgent") return `<span class="chip urgent">Urgent</span>`;
  if (p === "high") return `<span class="chip high">High</span>`;
  if (p === "low") return `<span class="chip low">Low</span>`;
  return "";
}

function stat(n, label, kind, icon, group, active) {
  const on = active === group;
  return `<button class="stat ${kind} ${n ? "" : "zero"} ${on ? "on" : ""}" data-filter="${group}" aria-pressed="${on}" title="${on ? "Show everything" : `Show only: ${esc(label)}`}"><ha-icon icon="${icon}"></ha-icon><div class="n">${n}</div><div class="l">${esc(label)}</div></button>`;
}

function empty(icon, head, text) {
  return `<div class="empty"><ha-icon icon="${icon}"></ha-icon><div class="eh">${esc(head)}</div><div class="et">${esc(text)}</div></div>`;
}

const STYLE = `
:host {
  --nudge-green: #2fd36b;
  --nudge-red: #ff4d4d;
  --nudge-amber: #ffb020;
  --bg: var(--primary-background-color, #111);
  --card: var(--ha-card-background, var(--card-background-color, #1c1c1c));
  --text: var(--primary-text-color, #e8e8e8);
  --muted: var(--secondary-text-color, #9a9a9a);
  --line: var(--divider-color, rgba(255,255,255,.08));
  --radius: var(--ha-card-border-radius, 16px);
  display: block; min-height: 100vh; background: var(--bg); color: var(--text);
  font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
  -webkit-font-smoothing: antialiased;
}
* { box-sizing: border-box; }
ha-icon { --mdc-icon-size: 20px; display: inline-flex; }
.toolbar {
  position: sticky; top: 0; z-index: 2; height: var(--header-height, 56px);
  display: flex; align-items: center; gap: 4px; padding: 0 12px;
  background: var(--app-header-background-color, var(--bg)); color: var(--app-header-text-color, var(--text));
  border-bottom: 1px solid var(--app-header-border-bottom, var(--line));
}
.brand { display: flex; align-items: center; gap: 10px; font-size: 20px; font-weight: 500; }
.tabs { margin-left: auto; display: flex; gap: 4px; padding: 3px; border-radius: 999px; background: rgba(127,127,127,.14); }
.tabs button {
  display: inline-flex; align-items: center; gap: 6px; border: 0; border-radius: 999px; padding: 7px 12px; cursor: pointer;
  background: none; color: var(--muted); font: inherit; font-size: 14px; font-weight: 600; white-space: nowrap;
}
.tabs button ha-icon { --mdc-icon-size: 17px; }
.tabs button.on { background: var(--card); color: var(--text); box-shadow: 0 1px 3px rgba(0,0,0,.35); }
.tabs button.on ha-icon { color: var(--nudge-green); }
.tab-n { font-size: 12px; color: var(--muted); }
.tab-n:empty { display: none; }
.tab-n.hot { color: #fff; background: var(--nudge-red); border-radius: 999px; padding: 0 6px; }
@media (max-width: 560px) { .brand-name { display: none; } .tabs button { padding: 7px 9px; font-size: 13px; gap: 4px; } }
@media (max-width: 430px) { .tabs button ha-icon { display: none; } }
@media (max-width: 360px) { .logo { display: none; } .tabs button { padding: 7px 7px; } }
.logo {
  width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center;
  background: radial-gradient(circle at 50% 40%, rgba(47,211,107,.28), rgba(47,211,107,.06)); color: var(--nudge-green);
}
.logo ha-icon { --mdc-icon-size: 20px; }
main { max-width: 680px; margin: 0 auto; padding: 16px 16px 48px; }

.stats[hidden] { display: none; }
.stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
.stat {
  font: inherit; color: inherit; text-align: left; cursor: pointer; width: 100%;
  transition: border-color .15s, box-shadow .15s, transform .1s;
  background: var(--card); border-radius: var(--radius); padding: 14px 12px 12px;
  border: 1px solid var(--line); position: relative; overflow: hidden;
}
.stat ha-icon { position: absolute; top: 12px; right: 12px; color: var(--muted); --mdc-icon-size: 18px; }
.stat .n { font-size: 30px; font-weight: 600; line-height: 1; letter-spacing: -.5px; }
.stat .l { font-size: 12px; color: var(--muted); margin-top: 6px; line-height: 1.25; }
.stat.hot:not(.zero) { background: linear-gradient(135deg, rgba(255,77,77,.22), rgba(255,176,32,.12)), var(--card); border-color: rgba(255,120,60,.35); }
.stat.hot:not(.zero) .n, .stat.hot:not(.zero) ha-icon { color: #ff8a4c; }
.stat.cool:not(.zero) .n { color: var(--nudge-green); }
.stat.zero .n { color: var(--muted); }
.stat:active { transform: scale(.97); }
.stat.on { border-color: var(--nudge-green); box-shadow: 0 0 0 2px rgba(47,211,107,.35); }

.add {
  margin-top: 16px; display: flex; align-items: center; gap: 8px;
  background: var(--card); border: 1px solid var(--line); border-radius: 999px; padding: 6px 6px 6px 14px;
  transition: border-color .15s, box-shadow .15s;
}
.add:focus-within { border-color: rgba(47,211,107,.6); box-shadow: 0 0 0 3px rgba(47,211,107,.15); }
.add > ha-icon { color: var(--nudge-green); }
.add input {
  flex: 1; min-width: 0; background: none; border: 0; outline: 0; color: var(--text);
  font: inherit; font-size: 16px; padding: 8px 0;
}
.add input::placeholder { color: var(--muted); opacity: .8; }
.add button {
  border: 0; border-radius: 999px; padding: 10px 18px; font: inherit; font-weight: 600; font-size: 14px;
  background: var(--nudge-green); color: #04220f; cursor: pointer;
}
.add button:disabled { opacity: .5; }
.hint { font-size: 12px; color: var(--muted); margin: 8px 16px 0; min-height: 16px; }
.hint.ok { color: var(--nudge-green); }
.hint.bad { color: var(--nudge-red); }

h2 {
  font-size: 13px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted);
  margin: 26px 4px 10px; display: flex; align-items: center; gap: 8px;
}
.pulse { width: 8px; height: 8px; border-radius: 50%; background: var(--nudge-red); box-shadow: 0 0 0 0 rgba(255,77,77,.7); animation: pulse 1.8s infinite; }
@keyframes pulse { 70% { box-shadow: 0 0 0 9px rgba(255,77,77,0); } 100% { box-shadow: 0 0 0 0 rgba(255,77,77,0); } }

.card {
  background: var(--card); border-radius: var(--radius); border: 1px solid var(--line);
  margin-bottom: 10px; overflow: hidden; transition: opacity .2s;
}
.card.hot {
  padding: 16px 16px 14px; position: relative;
  background: linear-gradient(120deg, rgba(255,77,77,.16), rgba(255,176,32,.06) 60%, transparent), var(--card);
  border-color: rgba(255,110,60,.35);
}
.card.hot::before {
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px;
  background: linear-gradient(var(--nudge-red), var(--nudge-amber));
}
.hot-text { font-size: 18px; font-weight: 500; line-height: 1.3; }
.meta { font-size: 13px; color: var(--muted); margin-top: 4px; }
.actions { display: flex; gap: 8px; margin-top: 14px; }
.actions button {
  display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 9px 16px;
  font: inherit; font-size: 14px; font-weight: 600; cursor: pointer; border: 1px solid transparent;
}
.actions ha-icon { --mdc-icon-size: 18px; }
.done { background: var(--nudge-green); color: #04220f; }
.ghost { background: transparent; color: var(--text); border-color: var(--line) !important; }
.busy { opacity: .45; pointer-events: none; }

.swipe { position: relative; overflow: hidden; }
.swipe-front { position: relative; touch-action: pan-y; will-change: transform; }
.row.swipe-front { background: var(--card); }
.card-swipe { border-radius: var(--radius); margin-bottom: 10px; }
.card-swipe > .card { margin-bottom: 0; }
.swipe-bg {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: space-between; padding: 0 20px;
  background: rgba(47,211,107,.35); color: #04220f; font-weight: 700; font-size: 14px; transition: background .15s;
}
.swipe-bg span { display: inline-flex; align-items: center; gap: 6px; opacity: 0; transition: opacity .15s; }
.swipe.right .sb-l, .swipe.left .sb-r { opacity: .7; }
.swipe.armed .swipe-bg { background: var(--nudge-green); }
.swipe.armed span { opacity: 1; }

.place { padding: 4px 0; }
.place + .place { border-top: 1px solid var(--line); }
.place-head { display: flex; align-items: center; gap: 10px; padding: 10px 14px 6px; }
.place-icon {
  width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center;
  background: rgba(47,211,107,.12); color: var(--nudge-green);
}
.place-icon.list { background: rgba(80,160,255,.13); color: #6cb0ff; }
.place-icon.no-zone { background: rgba(255,176,32,.14); color: var(--nudge-amber); }
.place-icon ha-icon { --mdc-icon-size: 17px; }
.place-name { font-weight: 600; font-size: 15px; flex: 1; }
.count { font-size: 12px; color: var(--muted); background: rgba(127,127,127,.14); border-radius: 999px; padding: 2px 9px; }
.row { display: flex; align-items: center; gap: 12px; padding: 8px 14px; min-height: 48px; transition: opacity .2s; }
.tick {
  flex: none; width: 26px; height: 26px; border-radius: 50%; border: 2px solid var(--muted); background: none;
  color: transparent; display: grid; place-items: center; cursor: pointer; padding: 0; transition: all .15s;
}
.tick ha-icon { --mdc-icon-size: 16px; }
.tick:hover, .tick:active { border-color: var(--nudge-green); color: var(--nudge-green); }
.row.busy .tick { background: var(--nudge-green); border-color: var(--nudge-green); color: #04220f; }
.row.busy .row-text { text-decoration: line-through; }
.row-text { flex: 1; font-size: 15px; line-height: 1.35; }
.when { flex: none; display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); }
.when ha-icon { --mdc-icon-size: 15px; }
.chip {
  display: inline-block; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
  border-radius: 6px; padding: 2px 6px; margin-right: 8px; vertical-align: 2px;
}
.chip.urgent { background: var(--nudge-red); color: #fff; }
.chip.high { background: rgba(255,176,32,.18); color: var(--nudge-amber); }
.chip.low { background: rgba(127,127,127,.18); color: var(--muted); }
.card.warn { border-color: rgba(255,176,32,.3); }
.card.todo { padding: 4px 0; }
.sub {
  display: flex; align-items: center; gap: 8px; padding: 12px 14px 4px; font-size: 12px; font-weight: 600;
  letter-spacing: .06em; text-transform: uppercase; color: var(--muted);
}
.sub + .swipe, .card.todo > .swipe + .sub { margin-top: 0; }
.card.todo > .more + .sub, .card.todo > .swipe + .sub { border-top: 1px solid var(--line); margin-top: 6px; }
.sub.late { color: var(--nudge-red); }
.sub.today { color: var(--nudge-amber); }
.editable { cursor: pointer; }
/* Tags sit on the text's middle: an inline-flex box would line up on the icon's bottom edge instead. */
.tag, .copies {
  display: inline-flex; align-items: center; gap: 3px; margin-left: 8px; height: 20px; padding: 0 8px;
  font-size: 12px; line-height: 1; border-radius: 999px; vertical-align: middle; white-space: nowrap;
}
.tag { color: #9cc8ff; background: rgba(80,160,255,.13); }
.tag.project { color: #d3b3ff; background: rgba(170,110,255,.15); }
.tag.place { color: var(--nudge-green); background: rgba(47,211,107,.12); }
.tag ha-icon { --mdc-icon-size: 13px; display: inline-flex; width: 13px; height: 13px; }
.sortbar { display: flex; align-items: center; gap: 6px; margin: 18px 0 -10px; font-size: 13px; color: var(--muted); flex-wrap: wrap; }
.sortbar span { margin-right: 2px; }
.sortbar button {
  display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 6px 11px; cursor: pointer;
  border: 1px solid var(--line); background: none; color: var(--muted); font: inherit; font-size: 13px;
}
.sortbar button ha-icon { --mdc-icon-size: 15px; }
.sortbar button.on { border-color: var(--nudge-green); color: var(--text); background: rgba(47,211,107,.12); }
h2 .count { margin-left: 2px; letter-spacing: 0; }
.opt.newcat { padding: 0 6px 0 12px; }
.opt.newcat input { width: 90px; background: none; border: 0; outline: 0; color: var(--text); font: inherit; font-size: 14px; padding: 8px 0; }
.copies { color: var(--muted); background: rgba(127,127,127,.14); padding: 0 7px; }
.more.quiet { color: var(--muted); font-weight: 500; display: flex; align-items: center; justify-content: center; gap: 6px; }
.more.quiet ha-icon { --mdc-icon-size: 17px; }
.timing {
  flex: none; display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 4px 10px;
  border: 1px solid var(--line); background: rgba(127,127,127,.1); color: var(--muted); font: inherit; font-size: 12px; cursor: pointer;
}
.timing ha-icon { --mdc-icon-size: 15px; }
.focus { position: relative; }
.focus::after { content: ""; position: absolute; inset: 0; z-index: 1; border: 2px solid var(--nudge-green); border-radius: var(--radius); pointer-events: none; }
.also { font-size: 12px; color: var(--muted); }
.opts.chips { padding: 0 4px 6px; }
.sec-note.names { margin: -2px 4px 10px; }
.field {
  flex: 1; min-width: 0; background: var(--bg); border: 1px solid var(--line); border-radius: 999px; outline: 0;
  color: var(--text); font: inherit; font-size: 16px; padding: 9px 14px;
}
.field:focus { border-color: var(--nudge-green); }
.also-list:empty { display: none; }
.opt.sure { color: var(--nudge-red); border-color: var(--nudge-red); }
.sheet.small .sheet-box { height: auto; max-height: 88vh; }
.sheet-body { overflow: auto; padding-bottom: env(safe-area-inset-bottom); }
.sec { font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); margin: 14px 16px 6px; }
.sec-note { font-size: 13px; color: var(--muted); margin: -2px 16px 8px; line-height: 1.35; }
.opts { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 16px 6px; }
.opt {
  display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 8px 14px; cursor: pointer;
  border: 1px solid var(--line); background: rgba(127,127,127,.1); color: var(--text); font: inherit; font-size: 14px;
}
.opt ha-icon { --mdc-icon-size: 17px; color: var(--nudge-green); }
.opt.on { border-color: var(--nudge-green); background: rgba(47,211,107,.15); }
.opt.ghosted { background: none; color: var(--muted); }
.opt.date { padding: 4px 6px 4px 12px; }
.opt.date input { background: none; border: 0; color: var(--text); font: inherit; font-size: 14px; color-scheme: dark; }
.opt.date .add-time { background: none; border: 0; color: var(--nudge-green); font: inherit; font-size: 18px; padding: 0 2px 0 6px; cursor: pointer; }
.check { display: flex; align-items: center; gap: 10px; margin: 10px 16px 14px; font-size: 15px; }
.check input { width: 20px; height: 20px; accent-color: var(--nudge-green); }
.old-list { max-height: 50vh; overflow: auto; margin: 4px 16px 8px; }
.old-row { display: flex; gap: 12px; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.due { flex: none; font-size: 12px; color: var(--muted); white-space: nowrap; }
.due.today { color: var(--nudge-amber); font-weight: 600; }
.due.late { color: var(--nudge-red); }
.more {
  display: block; width: 100%; border: 0; border-top: 1px solid var(--line); background: none; color: var(--nudge-green);
  font: inherit; font-size: 14px; font-weight: 600; padding: 12px; cursor: pointer;
}
.note { display: flex; gap: 10px; align-items: flex-start; font-size: 13px; color: var(--muted); padding: 12px 14px 4px; line-height: 1.4; }
.note ha-icon { color: var(--nudge-amber); flex: none; }

.empty { text-align: center; padding: 56px 20px; color: var(--muted); }
.empty ha-icon { --mdc-icon-size: 56px; color: var(--nudge-green); opacity: .85; }
.empty .eh { font-size: 20px; color: var(--text); margin-top: 12px; font-weight: 500; }
.empty .et { font-size: 14px; margin-top: 6px; }

.pick {
  flex: none; display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 6px 12px;
  border: 1px solid rgba(255,176,32,.45); background: rgba(255,176,32,.1); color: var(--nudge-amber);
  font: inherit; font-size: 13px; font-weight: 600; cursor: pointer;
}
.pick ha-icon { --mdc-icon-size: 16px; }

.sheet {
  position: fixed; inset: 0; z-index: 10; background: rgba(0,0,0,.6); display: flex;
  align-items: flex-end; justify-content: center; animation: fade .15s;
}
@keyframes fade { from { opacity: 0; } }
.sheet-box {
  width: 100%; max-width: 680px; height: min(92vh, 760px); background: var(--card); color: var(--text);
  border-radius: 20px 20px 0 0; display: flex; flex-direction: column; overflow: hidden;
  border: 1px solid var(--line); animation: up .2s ease-out;
}
@keyframes up { from { transform: translateY(30px); } }
@media (min-width: 700px) { .sheet { align-items: center; } .sheet-box { border-radius: 20px; } }
.sheet-head { display: flex; align-items: flex-start; gap: 12px; padding: 16px 16px 8px; }
.sheet-head > div { flex: 1; }
.sheet-title { font-size: 19px; font-weight: 600; }
.sheet-sub { font-size: 13px; color: var(--muted); margin-top: 3px; }
.x { border: 0; background: rgba(127,127,127,.15); color: var(--text); width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; cursor: pointer; }
.search {
  margin: 4px 16px 8px; display: flex; align-items: center; gap: 8px; padding: 0 14px;
  border-radius: 999px; background: var(--bg); border: 1px solid var(--line);
}
.search ha-icon { color: var(--muted); }
.search input { flex: 1; min-width: 0; background: none; border: 0; outline: 0; color: var(--text); font: inherit; font-size: 16px; padding: 11px 0; }
.results { margin: 0 16px; max-height: 32%; overflow: auto; }
.res {
  width: 100%; display: flex; gap: 8px; align-items: flex-start; text-align: left; padding: 9px 4px; border: 0;
  border-bottom: 1px solid var(--line); background: none; color: var(--text); font: inherit; font-size: 13px; line-height: 1.35; cursor: pointer;
}
.res ha-icon { color: var(--nudge-green); --mdc-icon-size: 18px; flex: none; }
.res.muted { color: var(--muted); cursor: default; }
.map { flex: 1; min-height: 220px; margin-top: 8px; background: #222; }
.nudge-pin { cursor: grab; filter: drop-shadow(0 3px 4px rgba(0,0,0,.5)); }
.home-dot { width: 14px; height: 14px; border-radius: 50%; background: #2fd36b; border: 2px solid #fff; box-shadow: 0 0 0 4px rgba(47,211,107,.25); }
.maplibregl-ctrl-attrib { font-size: 11px; }
.sheet-foot { display: flex; align-items: center; gap: 12px; padding: 12px 16px calc(12px + env(safe-area-inset-bottom)); border-top: 1px solid var(--line); }
.picked { flex: 1; font-size: 12px; color: var(--muted); line-height: 1.35; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.save {
  flex: none; display: inline-flex; align-items: center; gap: 6px; border: 0; border-radius: 999px; padding: 11px 18px;
  background: var(--nudge-green); color: #04220f; font: inherit; font-weight: 700; font-size: 14px; cursor: pointer;
}
.save:disabled { opacity: .4; cursor: default; }
.save ha-icon { --mdc-icon-size: 18px; }

@media (max-width: 420px) {
  .stat .n { font-size: 26px; }
  .stats { gap: 8px; }
  main { padding: 12px 12px 40px; }
}
`;

// An open app reloading the page after an update can load this file twice: define once.
if (!customElements.get("nudge-panel")) customElements.define("nudge-panel", NudgePanel);
