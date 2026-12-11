/*
 * Household Management card: jobs (grouped by room, or the older Due now /
 * Coming up / Later view), sessions (named lists of jobs to do in one go), and
 * rooms (the room project, every room's task list, and past rooms).
 * `show: regular`, `show: session` or `show: rooms` shows one part; the default
 * shows all three (sessions only while one is open). `owner: person.x` shows that
 * person's jobs only (`include_unowned: true` adds jobs nobody owns).
 * Jobs are recurring (due every N days), ad hoc (raised when needed, idle once
 * done) or once-off (needed until done, then gone a week later).
 *
 * Plain web component, no build step and no external imports. It subscribes to
 * `household_management/subscribe` for a live snapshot and changes things only
 * through the integration's actions, so every rule lives in Python.
 *
 * Layout: #top (title, + Job) · #body (re-rendered on every update) ·
 * #sheet (dialogs) · #toast.
 */

const VERSION = "0.6.0";
const DOMAIN = "household_management";
const SOON_DAYS = 7; // "Coming up" shows jobs due within a week
const ONCE_KEEP_DAYS = 7; // a done once-off job goes this many days later (BR-ONCE-03)
const TIME_PRESETS = [[null, "No limit"], [30, "30 min"], [60, "1 h"], [90, "1½ h"], [120, "2 h"], [180, "3 h"]];
const VIEW_KEY = "household-management-card:view"; // "rooms" (default) or "due", per browser

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmtDay = (iso) =>
  iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" }) : "";
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const dueText = (d) =>
  d < -1 ? `${-d} days overdue` : d === -1 ? "1 day overdue" : d === 0 ? "Due today" : d === 1 ? "Due tomorrow" : `In ${d} days`;
const ago = (days) =>
  days === null || days === undefined ? "" : days <= 0 ? "today" : days === 1 ? "yesterday" : days < 14 ? `${days} days ago`
    : days < 60 ? `${Math.round(days / 7)} weeks ago` : days < 730 ? `${Math.round(days / 30)} months ago` : `${Math.round(days / 365)} years ago`;
const daysSince = (iso) => (iso ? Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)) : null);
const lastDone = (t) => (t.last_done ? `Last done ${ago(t.days_since_done ?? daysSince(t.last_done))}` : "Never done");
// A note shown under a name: first line only, the full note is in the edit sheet.
const noteLine = (n) => (n ? `<div class="note">📝 ${esc(String(n).split("\n")[0])}</div>` : "");
// BR-ADHOC-04: how long ago an ad hoc job was raised, always in days.
const raisedText = (d) => (d === null || d === undefined ? "Needed" : d <= 0 ? "Raised today" : d === 1 ? "Raised yesterday" : `Raised ${d} days ago`);
// BR-ONCE-02: a once-off job reads from when it was added.
const addedText = (d) => (d === null || d === undefined ? "Needed" : d <= 0 ? "Added today" : d === 1 ? "Added yesterday" : `Added ${d} days ago`);
const KIND_LABEL = { recurring: "Recurring", adhoc: "Ad hoc", once: "Once-off" };
// BR-TIME-01: an estimate, e.g. ~20 min, ~1 h 30 min.
const durText = (m) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`);
const estText = (m) => (!m ? "" : `~${durText(m)}`);
const everyText = (n) => (n === 1 ? "Daily" : n === 7 ? "Weekly" : n === 14 ? "Fortnightly" : n % 7 === 0 ? `Every ${n / 7} weeks` : `Every ${n} days`);

const STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  * { box-sizing: border-box; }
  button { font: inherit; color: inherit; cursor: pointer; border: none; background: none; }
  input, select, textarea {
    font: inherit; color: var(--primary-text-color); background: var(--secondary-background-color, #f5f5f5);
    border: 1px solid var(--divider-color); border-radius: 10px; padding: 10px 12px; min-height: 44px; width: 100%;
  }
  .top { display: flex; align-items: center; gap: 8px; padding: 12px 16px 4px; }
  .title { font-size: 1.25em; font-weight: 600; flex: 1; min-width: 0; }
  .btn { min-height: 44px; padding: 0 16px; border-radius: 10px; background: var(--secondary-background-color); font-weight: 500; white-space: nowrap; }
  .btn.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .btn.danger { color: var(--error-color, #db4437); }
  .btn.small { min-height: 36px; padding: 0 12px; font-size: .9em; }
  .body { padding: 0 8px 12px; }
  .ghead { display: flex; align-items: center; gap: 8px; padding: 12px 8px 6px; font-weight: 600; color: var(--secondary-text-color); font-size: .85em; text-transform: uppercase; letter-spacing: .03em; }
  .ghead .count { margin-left: auto; font-weight: 400; text-transform: none; }
  .ghead.click { cursor: pointer; user-select: none; }
  .row { display: flex; align-items: center; gap: 10px; padding: 6px 8px; border-radius: 12px; min-height: 52px; }
  .row:hover { background: var(--secondary-background-color); }
  .row .main { flex: 1; min-width: 0; cursor: pointer; }
  .row .name { font-weight: 500; overflow-wrap: anywhere; }
  .row .sub { font-size: .82em; color: var(--secondary-text-color); }
  .row .sub.late { color: var(--error-color, #db4437); font-weight: 500; }
  .tick { width: 44px; height: 44px; border-radius: 50%; border: 2px solid var(--divider-color); display: grid; place-items: center; font-size: 1.2em; flex: none; }
  .tick:hover { border-color: var(--success-color, #43a047); color: var(--success-color, #43a047); }
  .tick.on { background: var(--success-color, #43a047); border-color: var(--success-color, #43a047); color: #fff; }
  .dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .dot.due { background: var(--error-color, #db4437); }
  .dot.soon { background: var(--warning-color, #f59e0b); }
  .dot.done { background: var(--success-color, #43a047); }
  .dot.needed { background: var(--primary-color); }
  .dot.idle { background: var(--divider-color); border: 1px solid var(--secondary-text-color); }
  .raise { min-height: 44px; padding: 0 12px; border-radius: 22px; border: 2px solid var(--primary-color); color: var(--primary-color); font-weight: 500; font-size: .9em; flex: none; }
  .raise:hover { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .seg { display: flex; gap: 4px; padding: 4px; margin: 8px 8px 0; border-radius: 12px; background: var(--secondary-background-color); }
  .seg button { flex: 1; min-height: 40px; border-radius: 9px; font-weight: 500; color: var(--secondary-text-color); }
  .seg button.on { background: var(--card-background-color, #fff); color: var(--primary-text-color); box-shadow: 0 1px 2px rgba(0,0,0,.15); }
  .dlg .seg { margin: 0; }
  .dlg label.check { display: flex; align-items: center; gap: 10px; color: var(--primary-text-color); font-size: 1em; min-height: 44px; }
  .check input { width: 22px; height: 22px; min-height: 0; flex: none; margin: 0; }
  .who { display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--primary-color); color: var(--text-primary-color, #fff); font-size: .7em; font-weight: 600; margin-left: 4px; vertical-align: middle; }
  .empty { padding: 10px 8px; color: var(--secondary-text-color); font-size: .92em; }
  .room { margin: 8px 8px 0; padding: 12px; border-radius: 14px; background: var(--secondary-background-color); }
  .room h3 { margin: 0; font-size: 1.05em; display: flex; align-items: center; gap: 8px; }
  .room h3 .chip { margin-left: auto; }
  .room .meta { font-size: .85em; color: var(--secondary-text-color); margin: 2px 0 8px; }
  .room .row:hover { background: rgba(0,0,0,.04); }
  .room .actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  .room .btn:not(.primary), .room select { background: var(--card-background-color, #fff); }
  .room .actions select { flex: 1; min-width: 160px; width: auto; }
  .add { display: flex; gap: 8px; margin-top: 6px; }
  .add input { flex: 1; }
  .room .add input { background: var(--card-background-color, #fff); }
  .chip { font-size: .75em; padding: 3px 10px; border-radius: 999px; background: var(--card-background-color, #fff); color: var(--secondary-text-color); white-space: nowrap; font-weight: 500; }
  .chip.active { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .bar { height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; margin: 6px 0 4px; }
  .bar span { display: block; height: 100%; background: var(--success-color, #43a047); }
  .x { width: 36px; height: 36px; border-radius: 8px; opacity: .6; flex: none; }
  .x:hover { opacity: 1; background: rgba(0,0,0,.06); }
  .sheet { position: fixed; inset: 0; z-index: 10; background: rgba(0,0,0,.45); display: flex; align-items: flex-end; justify-content: center; }
  .sheet[hidden] { display: none; }
  .dlg { background: var(--card-background-color, #fff); color: var(--primary-text-color); width: 100%; max-width: 560px; max-height: 88vh; overflow: auto; border-radius: 18px 18px 0 0; padding: 16px 16px calc(16px + env(safe-area-inset-bottom)); }
  .dlg h2 { margin: 0 0 4px; font-size: 1.15em; }
  .dlg .sub { color: var(--secondary-text-color); margin-bottom: 8px; font-size: .9em; }
  .dlg label { display: block; font-size: .85em; color: var(--secondary-text-color); margin: 10px 0 4px; }
  .dlg .row2 { display: flex; gap: 8px; margin-top: 16px; }
  .dlg .row2 .btn { flex: 1; }
  .dlg .pair { display: flex; gap: 8px; }
  .dlg .pair > * { flex: 1; }
  .dlg .li { padding: 6px 2px; border-bottom: 1px solid var(--divider-color); }
  .dlg .li.nd { color: var(--secondary-text-color); }
  .dlg .li.click { cursor: pointer; display: flex; gap: 8px; align-items: baseline; }
  .dlg .li .when { margin-left: auto; font-size: .8em; color: var(--secondary-text-color); white-space: nowrap; }
  textarea { min-height: 72px; resize: vertical; line-height: 1.35; }
  .note { font-size: .8em; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 1px; }
  .err { color: var(--error-color, #db4437); font-size: .88em; margin-top: 8px; }
  .box { width: 32px; height: 32px; border-radius: 8px; border: 2px solid var(--divider-color); display: grid; place-items: center; flex: none; background: var(--card-background-color, #fff); }
  .box.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
  .chev { font-size: 1.4em; color: var(--secondary-text-color); padding: 0 6px; }
  .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: #323232; color: #fff; padding: 12px 16px; border-radius: 8px; z-index: 20; max-width: 90vw; }
  .toast[hidden] { display: none; }
  .box[disabled] { opacity: .35; cursor: default; }
  .fits { color: var(--success-color, #43a047); }
  .over { color: var(--error-color, #db4437); }
  .tag { font-size: .75em; padding: 1px 8px; border-radius: 999px; background: var(--secondary-background-color); color: var(--secondary-text-color); margin-left: 6px; vertical-align: middle; white-space: nowrap; font-weight: 500; }
  .row .main .done-name { text-decoration: line-through; opacity: .6; }
  [hidden] { display: none !important; }
`;

class HouseholdManagementCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._showAll = false;
    try {
      this._view = localStorage.getItem(VIEW_KEY) === "due" ? "due" : "rooms";
    } catch (_e) {
      this._view = "rooms";
    }
  }

  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config || {};
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._init();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    if (this._hass && !this._unsub) this._subscribe();
  }

  disconnectedCallback() {
    if (this._unsub) {
      const unsub = this._unsub;
      this._unsub = null;
      Promise.resolve(unsub).then((fn) => fn && fn()).catch(() => {});
    }
  }

  _init() {
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <div class="top"><div class="title" id="title">Jobs</div>
          <button class="btn small" id="new-session" data-action="new-session" hidden>＋ Session</button>
          <button class="btn small" id="new-job" data-action="new-job">＋ Job</button></div>
        <div class="body" id="body"><div class="empty">Loading…</div></div>
      </ha-card>
      <div class="sheet" id="sheet" hidden><div class="dlg" id="dlg"></div></div>
      <div class="toast" id="toast" hidden></div>`;
    const root = this.shadowRoot;
    root.addEventListener("click", (e) => this._onClick(e));
    root.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.dataset.enter) {
        e.preventDefault();
        this._action(e.target.dataset.enter, e.target);
      }
    });
    root.addEventListener("change", (e) => {
      if (e.target.dataset.change) this._action(e.target.dataset.change, e.target);
    });
    root.getElementById("sheet").addEventListener("click", (e) => {
      if (e.target.id === "sheet") this._closeSheet();
    });
    this._subscribe();
  }

  async _subscribe() {
    if (this._unsub || !this._hass) return;
    try {
      this._unsub = await this._hass.connection.subscribeMessage((data) => this._update(data), {
        type: `${DOMAIN}/subscribe`,
      });
    } catch (err) {
      this.shadowRoot.getElementById("body").innerHTML = `<div class="empty">${esc(err?.message || err)}</div>`;
    }
  }

  _update(data) {
    this._data = data;
    this._render();
    // The session picker follows live changes (another phone ticking, adding...).
    if (this._picker && !this.shadowRoot.getElementById("sheet").hidden) this._pickerSheet(this._picker);
  }

  async _call(service, data = {}) {
    try {
      const r = await this._hass.callService(DOMAIN, service, data, undefined, true, true);
      return r?.response ?? {};
    } catch (err) {
      this._toast(err?.message || String(err));
      return null;
    }
  }

  _toast(message) {
    const el = this.shadowRoot.getElementById("toast");
    el.textContent = message;
    el.hidden = false;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (el.hidden = true), 3500);
  }

  _person(id) {
    return this._data?.people.find((p) => p.entity_id === id);
  }

  _initials(id) {
    const p = this._person(id);
    return p ? `<span class="who" title="${esc(p.name)}">${esc(p.name.slice(0, 1).toUpperCase())}</span>` : "";
  }

  // ------------------------------------------------------------- render

  _owner() {
    return this._config?.owner || null;
  }

  _mine(j) {
    // The per-person filter: `owner` and, with include_unowned, jobs nobody owns.
    const owner = this._owner();
    return !owner || j.owner === owner || (!!this._config?.include_unowned && !j.owner);
  }

  _jobs() {
    return this._data.jobs.filter((j) => this._mine(j));
  }

  _title(show) {
    if (this._config?.title) return this._config.title;
    const owner = this._owner();
    if (owner) return `${this._person(owner)?.name || owner.replace(/^person\./, "")}'s jobs`;
    return show === "rooms" ? "Rooms" : show === "session" ? "Sessions" : "Jobs";
  }

  _render() {
    const d = this._data;
    if (!d) return;
    const show = this._config?.show || "all";
    const regular = show === "all" || show === "regular";
    const rooms = show === "all" || show === "rooms";
    const sessions = show === "session" || (show === "all" && (d.sessions || []).length > 0);
    this.shadowRoot.getElementById("title").textContent = this._title(show);
    this.shadowRoot.getElementById("new-job").hidden = !regular;
    this.shadowRoot.getElementById("new-session").hidden = show !== "session";
    let html = "";
    if (sessions) html += this._sessionsBlock(show === "session");
    const jobs = regular ? this._jobs() : [];
    if (!regular) {
      // rooms or sessions only
    } else if (!jobs.length) {
      const who = this._owner() ? this._person(this._owner())?.name : null;
      html += `<div class="empty">${who ? `No jobs for ${esc(who)} yet.` : "No jobs yet."} Tap <b>＋ Job</b> to add ${who ? "one" : "the first one"}.</div>`;
    } else {
      const on = (v) => (this._view === v ? "on" : "");
      html += `<div class="seg" role="group" aria-label="Group jobs">
          <button class="${on("rooms")}" data-action="view" data-view="rooms" aria-pressed="${this._view === "rooms"}">By room</button>
          <button class="${on("due")}" data-action="view" data-view="due" aria-pressed="${this._view === "due"}">By due date</button></div>`;
      html += this._view === "due" ? this._dueView() : this._roomView();
    }
    if (rooms) {
      if (regular) html += `<div class="ghead">Room project</div>`;
      html += this._roomBlock() + this._roomsList() + this._pastRooms();
    }
    const body = this.shadowRoot.getElementById("body");
    const typing = body.querySelector("#task-name");
    const draft = typing?.value || "";
    const focused = this.shadowRoot.activeElement?.id === "task-name";
    body.innerHTML = html;
    const fresh = body.querySelector("#task-name");
    if (fresh && draft) fresh.value = draft;
    if (fresh && focused) fresh.focus();
  }

  _roomView() {
    // BR-JOB-05: by room (area name order), "No room" last. The order inside each room
    // comes from the integration: due, needed, soon, the rest, then idle ad hoc jobs.
    const d = this._data;
    const byId = new Map(this._jobs().map((j) => [j.id, j]));
    const groups = d.job_groups || [{ area_id: null, room: null, job_ids: d.jobs.map((j) => j.id) }];
    return groups.map((g) => {
      const jobs = g.job_ids.map((id) => byId.get(id)).filter(Boolean);
      if (!jobs.length) return "";
      const todo = jobs.filter((j) => j.status === "due" || j.status === "needed").length;
      return `<div class="ghead">${esc(g.room || "No room")}<span class="count">${todo ? `${todo} to do · ` : ""}${jobs.length}</span></div>`
        + jobs.map((j) => this._jobRow(j, false)).join("");
    }).join("");
  }

  _dueView() {
    // The 0.4.0 view. Needed ad hoc and once-off jobs count as due now; idle and
    // done ones sit under Later.
    const jobs = this._jobs(); // already in order: due, needed, soon, the rest, idle, done once-off
    const adhoc = (j) => j.kind !== "recurring";
    const due = jobs.filter((j) => (adhoc(j) ? j.status === "needed" : j.days_until_due <= 0));
    const soon = jobs.filter((j) => !adhoc(j) && j.days_until_due > 0 && j.days_until_due <= SOON_DAYS);
    const later = jobs.filter((j) => (adhoc(j) ? j.status !== "needed" : j.days_until_due > SOON_DAYS));
    let html = `<div class="ghead">Due now<span class="count">${due.length}</span></div>`;
    html += due.length ? due.map((j) => this._jobRow(j)).join("") : `<div class="empty">Nothing due. Nice.</div>`;
    if (soon.length) html += `<div class="ghead">Coming up<span class="count">${soon.length}</span></div>${soon.map((j) => this._jobRow(j)).join("")}`;
    if (later.length) {
      html += `<div class="ghead click" data-action="toggle-all">${this._showAll ? "▾" : "▸"} Later<span class="count">${later.length}</span></div>`;
      if (this._showAll) html += later.map((j) => this._jobRow(j)).join("");
    }
    return html;
  }

  _jobRow(j, showRoom = true) {
    const adhoc = j.kind === "adhoc";
    const once = j.kind === "once";
    const idle = adhoc && j.status !== "needed";
    const gone = once && j.status === "done"; // done once-off: shown for a week, then removed
    let when;
    let late = false;
    if (once) {
      if (gone) {
        const left = ONCE_KEEP_DAYS - (daysSince(j.last_done) ?? 0);
        when = `Done ${ago(daysSince(j.last_done))} · ${left <= 1 ? "goes tonight" : `goes in ${left} days`}`;
      } else when = addedText(j.raised_days);
    } else if (adhoc) {
      when = idle ? (j.last_done ? `Not needed · done ${ago(daysSince(j.last_done))}` : "Not needed") : raisedText(j.raised_days);
    } else {
      late = j.days_until_due < 0;
      when = j.days_until_due <= SOON_DAYS ? dueText(j.days_until_due) : `Next ${fmtDay(j.next_due)}`;
    }
    const bits = [when, showRoom && j.room, once || adhoc ? KIND_LABEL[j.kind] : everyText(j.every_days), estText(j.estimate_minutes)]
      .filter(Boolean).map(esc).join(" · ");
    return `<div class="row">
      <span class="dot ${esc(j.status)}"></span>
      <div class="main" data-action="edit-job" data-id="${esc(j.id)}">
        <div class="name ${gone ? "done-name" : ""}">${esc(j.name)}${this._initials(j.owner)}${j.session ? `<span class="tag">${esc(j.session)}</span>` : ""}</div>
        <div class="sub ${late ? "late" : ""}">${bits}</div>${noteLine(j.note)}
      </div>
      ${idle ? `<button class="raise" data-action="raise" data-id="${esc(j.id)}" aria-label="Raise ${esc(j.name)}: it needs doing">Raise</button>` : ""}
      ${gone ? `<span class="tick on" title="Done">✓</span>`
        : `<button class="tick" data-action="done" data-id="${esc(j.id)}" title="Done" aria-label="Mark ${esc(j.name)} done">✓</button>`}
    </div>`;
  }

  // ------------------------------------------------------------- sessions (BR-SES)

  _session(id) {
    return (this._data.sessions || []).find((s) => s.id === id);
  }

  _timeLine(s) {
    // Planned against the time available; jobs with no estimate count as "?".
    const unknown = s.unknown_count ? ` + ${s.unknown_count} ?` : "";
    const planned = `${s.planned_minutes ? estText(s.planned_minutes) : s.unknown_count ? "" : "0 min"}${unknown}`.replace(/^ \+ /, "");
    if (s.available_minutes === null || s.available_minutes === undefined) return `Planned ${planned} · no time limit`;
    const left = s.remaining_minutes;
    const tail = left >= 0 ? `<span class="fits">${esc(durText(left))} spare</span>` : `<span class="over">${esc(durText(-left))} over</span>`;
    return `${esc(`Planned ${planned} of ${durText(s.available_minutes)}`)} · ${tail}`;
  }

  _sessionsBlock(only) {
    const list = this._data.sessions || [];
    if (!list.length) {
      return `<div class="empty">No sessions open. A session is a list of jobs to get through in one go, like "Saturday morning".</div>
        <div style="padding:0 8px"><button class="btn primary" data-action="new-session">＋ Start a session</button></div>`;
    }
    let html = only ? "" : `<div class="ghead">Sessions<span class="count">${list.length}</span></div>`;
    for (const s of list) {
      const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
      html += `<div class="room session" data-session="${esc(s.id)}">
        <h3>📋 ${esc(s.name)}<span class="chip ${s.done && s.done === s.total ? "active" : ""}">${s.done}/${s.total}</span></h3>
        <div class="bar"><span style="width:${pct}%"></span></div>
        <div class="meta">Started ${esc(ago(daysSince(s.started)))}${s.started_by && this._person(s.started_by) ? ` by ${esc(this._person(s.started_by).name)}` : ""} · ${this._timeLine(s)}</div>
        ${s.jobs.length ? s.jobs.map((j) => `<div class="row">
            <button class="tick ${j.done ? "on" : ""}" data-action="session-tick" data-id="${esc(j.id)}" data-done="${j.done ? 1 : 0}" aria-label="${j.done ? "Untick" : "Tick off"} ${esc(j.name)}">✓</button>
            <div class="main" data-action="edit-job" data-id="${esc(j.id)}">
              <div class="name ${j.done ? "done-name" : ""}">${esc(j.name)}${j.done ? this._initials(j.done_by) : this._initials(j.owner)}</div>
              <div class="sub">${[j.room, j.estimate_minutes ? estText(j.estimate_minutes) : "?", j.done && j.done_minutes ? `took ${durText(j.done_minutes)}` : ""].filter(Boolean).map(esc).join(" · ")}</div>
            </div>
            <button class="x" data-action="session-remove" data-id="${esc(j.id)}" title="Take out of this session" aria-label="Take ${esc(j.name)} out of ${esc(s.name)}">✕</button>
          </div>`).join("") : `<div class="empty">Nothing in it yet. Add some jobs.</div>`}
        <div class="actions">
          <button class="btn" data-action="session-pick" data-id="${esc(s.id)}">＋ Add jobs</button>
          <button class="btn" data-action="session-edit" data-id="${esc(s.id)}">Rename</button>
          <button class="btn ${s.total && s.done === s.total ? "primary" : ""}" data-action="session-end" data-id="${esc(s.id)}">End session</button>
        </div></div>`;
    }
    return html;
  }

  _timeField(value) {
    const preset = TIME_PRESETS.some(([m]) => m === value);
    return `<label>Time available</label>
      <div class="seg" id="s-time" role="group" aria-label="Time available">
        ${TIME_PRESETS.map(([m, l]) => `<button type="button" data-min="${m ?? ""}" class="${preset && m === value ? "on" : ""}" aria-pressed="${preset && m === value}">${l}</button>`).join("")}</div>
      <label for="s-min">Or minutes (15 to 720)</label>
      <input id="s-min" type="number" min="15" max="720" inputmode="numeric" placeholder="e.g. 45" value="${preset ? "" : esc(value ?? "")}">`;
  }

  _wireTime() {
    const box = this.shadowRoot.getElementById("s-time");
    const input = this.shadowRoot.getElementById("s-min");
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-min]");
      if (!b) return;
      for (const x of box.querySelectorAll("[data-min]")) {
        x.classList.toggle("on", x === b);
        x.setAttribute("aria-pressed", String(x === b));
      }
      input.value = "";
    });
    input.addEventListener("input", () => {
      for (const x of box.querySelectorAll("[data-min]")) {
        x.classList.remove("on");
        x.setAttribute("aria-pressed", "false");
      }
    });
  }

  _readTime() {
    // undefined: invalid (toast shown); null: no limit.
    const raw = this.shadowRoot.getElementById("s-min").value.trim();
    if (raw) {
      const n = Number(raw);
      if (!(Number.isInteger(n) && n >= 15 && n <= 720)) {
        this._toast("The time available must be 15 to 720 minutes");
        return undefined;
      }
      return n;
    }
    const on = this.shadowRoot.querySelector("#s-time .on");
    return on && on.dataset.min ? Number(on.dataset.min) : null;
  }

  _sessionSheet(s) {
    // New session (s null) or rename / change the time of an open one.
    this._picker = null;
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${s ? "Change session" : "New session"}</h2>
      <div class="sub">${s ? "" : "Name it, say how long you've got, then pick the jobs."}</div>
      <label for="s-name">Name</label>
      <input id="s-name" maxlength="60" value="${esc(s?.name || "")}" placeholder="e.g. Saturday morning (or leave blank for today's date)" data-enter="session-save" data-id="${esc(s?.id || "")}">
      ${this._timeField(s ? s.available_minutes : null)}
      <div class="row2"><button class="btn" data-action="close">Cancel</button>
        <button class="btn primary" data-action="session-save" data-id="${esc(s?.id || "")}">${s ? "Save" : "Start and pick jobs"}</button></div>`;
    this._wireTime();
    this.shadowRoot.getElementById("sheet").hidden = false;
    this.shadowRoot.getElementById("s-name").focus();
  }

  _pickerSheet(sessionId) {
    // BR-SES-02: pick jobs by room, in the order: due, needed, soon, idle, the rest.
    const s = this._session(sessionId);
    if (!s) return this._closeSheet();
    this._picker = sessionId;
    const d = this._data;
    const byId = new Map(d.jobs.map((j) => [j.id, j]));
    const inThis = new Set(s.jobs.map((j) => j.id));
    const left = s.remaining_minutes;
    const groups = (d.pick_groups || d.job_groups || []).map((g) => {
      const jobs = g.job_ids.map((id) => byId.get(id)).filter((j) => j && (this._mine(j) || inThis.has(j.id)));
      if (!jobs.length) return "";
      return `<div class="ghead">${esc(g.room || "No room")}</div>` + jobs.map((j) => {
        const on = inThis.has(j.id);
        const elsewhere = !on && j.session_id;
        const status = j.kind === "recurring" ? (j.status === "done" ? `Next ${fmtDay(j.next_due)}` : dueText(j.days_until_due))
          : j.kind === "once" ? addedText(j.raised_days) : j.status === "needed" ? raisedText(j.raised_days) : "Not needed";
        let fit = "";
        if (!on && !elsewhere && left !== null && left !== undefined && j.estimate_minutes) {
          fit = j.estimate_minutes <= left ? `<span class="fits">fits</span>` : `<span class="over">too long</span>`;
        }
        const bits = [esc(status), esc(j.estimate_minutes ? estText(j.estimate_minutes) : "?"), elsewhere ? esc(`in ${j.session}`) : "", fit]
          .filter(Boolean).join(" · ");
        return `<div class="row">
          <button class="box ${on ? "on" : ""}" data-action="session-toggle" data-id="${esc(j.id)}" data-on="${on ? 1 : 0}" ${elsewhere ? "disabled" : ""}
            aria-label="${on ? "Take out" : "Add"} ${esc(j.name)}">${on ? "✓" : ""}</button>
          <div class="main"><div class="name"><span class="dot ${esc(j.status)}" style="display:inline-block;margin-right:6px"></span>${esc(j.name)}${this._initials(j.owner)}</div>
            <div class="sub">${bits}</div></div></div>`;
      }).join("");
    }).join("");
    const dlg = this.shadowRoot.getElementById("dlg");
    const scroll = dlg.scrollTop;
    dlg.innerHTML = `
      <h2>Add to ${esc(s.name)}</h2>
      <div class="sub">${s.total} picked · ${this._timeLine(s)}</div>
      ${groups || `<div class="empty">No jobs to pick.</div>`}
      <div class="row2"><button class="btn primary" data-action="close">Done</button></div>`;
    dlg.scrollTop = scroll;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  // ------------------------------------------------------------- rooms

  _roomName(areaId) {
    return this._data.areas.find((a) => a.area_id === areaId)?.name || "Room";
  }

  _roomTasks(areaId) {
    return this._data.rooms.find((r) => r.area_id === areaId)?.tasks || [];
  }

  _addBox(placeholder, room) {
    return `<div class="add"><input id="task-name" placeholder="${esc(placeholder)}" autocomplete="off" enterkeyhint="done" data-enter="add-task" data-room="${esc(room)}">
      <button class="btn" data-action="add-task" data-room="${esc(room)}">Add</button></div>`;
  }

  _roomBlock() {
    const d = this._data;
    const p = d.project;
    const roomOptions = (selected) =>
      d.areas.map((a) => `<option value="${esc(a.area_id)}" ${a.area_id === selected ? "selected" : ""}>${esc(a.name)}</option>`).join("");
    if (!d.areas.length) {
      return `<div class="empty">Add some rooms (areas) in Home Assistant to start a room project.</div>`;
    }
    if (!p) {
      const next = d.next_room;
      return `<div class="room"><h3>🧹 No room project</h3>
          <div class="meta">Pick a room, then choose which of its tasks to do this time.</div>
          <div class="actions">
            ${next ? `<button class="btn primary" data-action="set-room" data-room="${esc(next.area_id)}">Plan the ${esc(next.room)}</button>` : ""}
            <select data-change="pick-room" aria-label="Choose another room"><option value="">Or choose a room…</option>${roomOptions(null)}</select>
          </div></div>`;
    }
    const room = p.room || this._roomName(p.area_id);
    if (p.state === "planning") {
      const picked = new Set(p.tasks.map((t) => t.id));
      const all = this._roomTasks(p.area_id);
      const err = this._startErr && !p.total;
      return `<div class="room"><h3>🧹 ${esc(room)}<span class="chip">Planning${p.total ? ` · ${p.total} picked` : ""}</span></h3>
          <div class="meta">Pick what to do this time. The ones done longest ago are at the top. Once you start, the project can't change.</div>
          ${all.length ? all.map((t) => `<div class="row">
              <button class="box ${picked.has(t.id) ? "on" : ""}" data-action="pick" data-id="${esc(t.id)}" data-on="${picked.has(t.id) ? 1 : 0}" aria-label="${picked.has(t.id) ? "Unpick" : "Pick"} ${esc(t.name)}">${picked.has(t.id) ? "✓" : ""}</button>
              <div class="main" data-action="edit-task" data-id="${esc(t.id)}"><div class="name">${esc(t.name)}</div>
                <div class="sub">${esc(lastDone(t))}</div>${noteLine(t.note)}</div></div>`).join("") : `<div class="empty">The ${esc(room)} has no tasks yet. Add some below.</div>`}
          ${this._addBox(`Add a task to the ${room}…`, p.area_id)}
          <div class="actions">
            <button class="btn primary" data-action="start">Start</button>
            <select data-change="pick-room" aria-label="Plan another room">${roomOptions(p.area_id)}</select>
          </div>
          ${err ? `<div class="err" role="alert">No tasks selected. Tick at least one task above.</div>` : ""}</div>`;
    }
    const pct = p.total ? Math.round((p.done_count / p.total) * 100) : 0;
    return `<div class="room"><h3>🧹 ${esc(room)}<span class="chip active">${p.done_count}/${p.total}</span></h3>
        <div class="bar"><span style="width:${pct}%"></span></div>
        <div class="meta">Started ${esc(ago(p.days_since_start))}</div>
        ${p.tasks.map((t) => `<div class="row"><div class="main" data-action="edit-task" data-id="${esc(t.id)}">
            <div class="name" style="${t.done ? "text-decoration:line-through;opacity:.6" : ""}">${esc(t.name)}${t.done ? this._initials(t.done_by) : ""}</div>
            <div class="sub">${esc(lastDone(t))}</div>${noteLine(t.note)}</div>
          <button class="tick ${t.done ? "on" : ""}" data-action="task" data-id="${esc(t.id)}" data-done="${t.done ? 1 : 0}" aria-label="${t.done ? "Untick" : "Tick"} ${esc(t.name)}">✓</button></div>`).join("")}
        ${this._addBox(`Add a task for the ${room}'s next turn…`, p.area_id)}
        <div class="actions"><button class="btn ${p.total && p.done_count === p.total ? "primary" : ""}" data-action="finish">${p.done_count < p.total ? "Finish room early…" : "Finish room…"}</button></div>
      </div>`;
  }

  _roomsList() {
    // Every room with its list: add to any of them at any time (BR-ROOM-02).
    const d = this._data;
    const current = d.project?.area_id;
    const rooms = d.rooms.filter((r) => r.area_id !== current);
    if (!rooms.length) return "";
    return `<div class="ghead">Other rooms<span class="count">${rooms.length}</span></div>` + rooms.map((r) => {
      const last = r.last_project ? `last done ${ago(daysSince(r.last_project))}` : "never done";
      return `<div class="row"><div class="main" data-action="room-sheet" data-room="${esc(r.area_id)}">
          <div class="name">${esc(r.name)}</div>
          <div class="sub">${esc(plural(r.tasks.length, "task"))} · ${esc(last)}</div></div>
        <span class="chev">›</span></div>`;
    }).join("");
  }

  _roomSheet(areaId) {
    const d = this._data;
    const r = d.rooms.find((x) => x.area_id === areaId);
    if (!r) return;
    const canPlan = !d.project || d.project.state === "planning";
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>🧹 ${esc(r.name)}</h2>
      <div class="sub">${r.last_project ? `Last room project ${esc(ago(daysSince(r.last_project)))}` : "Never had a room project"} · tap a task to edit it</div>
      ${r.tasks.map((t) => `<div class="li click" data-action="edit-task" data-id="${esc(t.id)}"><span style="min-width:0">${esc(t.name)}${noteLine(t.note)}</span><span class="when">${esc(lastDone(t))}</span></div>`).join("") || `<div class="sub">No tasks yet.</div>`}
      <label for="task-name">Add a task</label>
      ${this._addBox(`Add a task to the ${r.name}…`, r.area_id)}
      <div class="row2"><button class="btn" data-action="close">Close</button>
        ${canPlan ? `<button class="btn primary" data-action="set-room" data-room="${esc(r.area_id)}">Plan this room</button>` : ""}</div>`;
    this._sheetRoom = areaId;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _pastRooms() {
    // BR-ROOM-06: finished rooms, newest first, with what was and wasn't done.
    const log = this._data.room_log || [];
    if (!log.length) return "";
    let html = `<div class="ghead click" data-action="toggle-past">${this._showPast ? "▾" : "▸"} Past rooms<span class="count">${log.length}</span></div>`;
    if (!this._showPast) return html;
    return html + log.map((r) => {
      const nd = r.not_done.length;
      return `<div class="row"><span class="dot ${nd ? "soon" : "done"}"></span>
        <div class="main" data-action="past-room" data-id="${esc(r.id)}">
          <div class="name">${esc(r.room || "Room")}</div>
          <div class="sub">${esc(fmtDay((r.finished || "").slice(0, 10)))} · ${r.done.length} done${nd ? ` · ${nd} not done` : ""}</div>
        </div></div>`;
    }).join("");
  }

  _finishSheet() {
    const p = this._data.project;
    if (!p) return;
    const room = p.room || this._roomName(p.area_id);
    const done = p.tasks.filter((t) => t.done);
    const notDone = p.tasks.filter((t) => !t.done);
    const nxt = this._data.next_room;
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>Finish the ${esc(room)}?</h2>
      <div class="sub">${nxt ? `Next up: the ${esc(nxt.room)}.` : ""}</div>
      ${done.length ? `<label>Done: their clocks restart today</label>${done.map((t) => `<div class="li">✓ ${esc(t.name)}${this._initials(t.done_by)}</div>`).join("")}` : ""}
      ${notDone.length ? `<label>Not done</label>${notDone.map((t) => `<div class="li nd">✗ ${esc(t.name)}</div>`).join("")}
        <div class="sub" style="margin-top:8px">These will be marked not done and shown under Past rooms. They stay on the ${esc(room)}'s list, still showing when they were last done.</div>` : ""}
      <div class="row2"><button class="btn" data-action="close">Not yet</button>
        <button class="btn primary" data-action="finish-confirm">Finish and move on</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _findRoomTask(id) {
    for (const r of this._data.rooms) {
      const t = r.tasks.find((x) => x.id === id);
      if (t) return { ...t, room: r.name };
    }
    return null;
  }

  _taskSheet(t) {
    if (!t) return;
    const p = this._data.project;
    const locked = p && p.state === "active" && p.tasks.some((x) => x.id === t.id);
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>Edit task</h2>
      <div class="sub">${esc(t.room || "")} · ${esc(lastDone(t))}${t.times_done ? ` · done ${plural(t.times_done, "time")}` : ""}${locked ? " · part of the project under way, so it can't be removed until that's finished" : ""}</div>
      <label for="t-name">Task</label>
      <input id="t-name" value="${esc(t.name)}" data-enter="save-task" data-id="${esc(t.id)}">
      <label for="t-note">Notes</label>
      <textarea id="t-note" maxlength="500" placeholder="e.g. which product to use, where things go">${esc(t.note || "")}</textarea>
      <div class="row2">${locked ? `<button class="btn" data-action="close">Cancel</button>` : `<button class="btn danger" data-action="delete-task" data-id="${esc(t.id)}">Delete</button>`}
        <button class="btn primary" data-action="save-task" data-id="${esc(t.id)}">Save</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
    this.shadowRoot.getElementById("t-name").focus();
  }

  _pastSheet(r) {
    if (!r) return;
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${esc(r.room || "Room")} · ${esc(fmtDay((r.finished || "").slice(0, 10)))}</h2>
      <div class="sub">${r.started ? `Started ${esc(fmtDay(r.started.slice(0, 10)))}` : ""}</div>
      ${r.done.length ? `<label>Done</label>${r.done.map((d) => `<div class="li">✓ ${esc(d.name)}${this._initials(d.by)}</div>`).join("")}` : ""}
      ${r.not_done.length ? `<label>Not done</label>${r.not_done.map((n) => `<div class="li nd">✗ ${esc(n)}</div>`).join("")}` : ""}
      <div class="row2"><button class="btn" data-action="close">Close</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  // ------------------------------------------------------------- actions

  _onClick(e) {
    const el = e.target.closest("[data-action]");
    if (el) this._action(el.dataset.action, el);
  }

  async _action(action, el) {
    const id = el.dataset.id;
    const v = (sel) => this.shadowRoot.querySelector(sel)?.value?.trim() ?? "";
    switch (action) {
      case "toggle-all":
        this._showAll = !this._showAll;
        return this._render();
      case "view":
        this._view = el.dataset.view === "due" ? "due" : "rooms";
        try {
          localStorage.setItem(VIEW_KEY, this._view);
        } catch (_e) {
          // private mode or storage blocked: the choice just isn't remembered
        }
        return this._render();
      case "done": {
        const job = this._data.jobs.find((j) => j.id === id);
        const r = await this._call("complete_job", { job: id });
        if (r) this._toast(r.next_due ? `✓ ${job?.name || "Done"} · next ${fmtDay(r.next_due)}` : `✓ ${job?.name || "Done"}`);
        return;
      }
      case "raise": {
        const job = this._data.jobs.find((j) => j.id === id);
        if (await this._call("raise_job", { job: id })) this._toast(`${job?.name || "Job"} raised: it needs doing`);
        return;
      }
      case "new-job":
        return this._jobSheet(null);
      case "edit-job":
        return this._jobSheet(this._data.jobs.find((j) => j.id === id));
      case "save-job":
        return this._saveJob(id);
      case "delete-job": {
        const job = this._data.jobs.find((j) => j.id === id);
        if (!el.dataset.sure) {
          el.dataset.sure = "1";
          el.textContent = "Tap again to delete";
          return;
        }
        this._closeSheet();
        if (await this._call("remove_job", { job: id })) this._toast(`Deleted ${job?.name || "job"}`);
        return;
      }
      case "close":
        return this._closeSheet();
      case "new-session":
        return this._sessionSheet(null);
      case "session-edit":
        return this._sessionSheet(this._session(id));
      case "session-save": {
        const name = v("#s-name");
        const minutes = this._readTime();
        if (minutes === undefined) return;
        if (id) {
          if (!name) return this._toast("Give the session a name");
          if (await this._call("rename_session", { session: id, name, available_minutes: minutes })) this._closeSheet();
          return;
        }
        const r = await this._call("start_session", { ...(name ? { name } : {}), ...(minutes ? { available_minutes: minutes } : {}) });
        if (r) {
          if (this._session(r.id)) this._pickerSheet(r.id);
          else this._picker = r.id; // the live update hasn't arrived yet: open it then
        }
        return;
      }
      case "session-pick":
        return this._pickerSheet(id);
      case "session-toggle": {
        if (el.disabled) return;
        const sid = this._picker;
        if (el.dataset.on === "1") await this._call("remove_from_session", { job: id });
        else await this._call("add_to_session", { job: [id], session: sid });
        return;
      }
      case "session-tick":
        await this._call("set_session_job", { job: id, done: el.dataset.done !== "1" });
        return;
      case "session-remove":
        await this._call("remove_from_session", { job: id });
        return;
      case "session-end": {
        // No confirmation: nothing is lost, unticked jobs just go back to the list (BR-SES-07).
        const r = await this._call("end_session", { session: id });
        if (r) this._toast(`${r.name} ended · ${r.done.length} done${r.not_done.length ? ` · ${r.not_done.length} back on the list` : ""}`);
        return;
      }
      case "set-room":
        this._closeSheet();
        return this._call("set_room", { room: el.dataset.room });
      case "pick-room":
        if (el.value) await this._call("set_room", { room: el.value });
        return;
      case "pick":
        return this._call("select_room_task", { task: id, selected: el.dataset.on !== "1" });
      case "add-task": {
        const input = el.id === "task-name" ? el : el.parentElement?.querySelector("#task-name");
        const name = input?.value?.trim();
        if (!name) return;
        const room = el.dataset.room;
        const inSheet = !!input.closest("#dlg");
        input.value = ""; // clear first: the live update redraws the box while we wait
        const r = await this._call("add_room_task", { name, room });
        if (!r) {
          const box = inSheet ? this.shadowRoot.querySelector("#dlg #task-name") : this.shadowRoot.querySelector("#body #task-name");
          if (box && !box.value) box.value = name; // failed: give the text back
        }
        if (r) {
          const p = this._data.project;
          if (p && p.state === "active" && p.area_id === room) this._toast(`Saved for the ${r.room}'s next turn`);
          else if (!r.in_project) this._toast(`Added to the ${r.room}`);
          if (inSheet && this._sheetRoom === room && !this.shadowRoot.getElementById("sheet").hidden) this._roomSheet(room);
          this.shadowRoot.querySelector(inSheet ? "#dlg #task-name" : "#body #task-name")?.focus();
        }
        return;
      }
      case "start":
        if (!this._data.project?.total) {
          this._startErr = true; // shown under the button until something's picked
          return this._render();
        }
        this._startErr = false;
        if (await this._call("start_room_project")) this._toast("Started. The project's set now: tick things off as you go");
        return;
      case "task":
        await this._call("set_room_task", { task: id, done: el.dataset.done !== "1" });
        return;
      case "finish":
        return this._finishSheet();
      case "finish-confirm": {
        this._closeSheet();
        const r = await this._call("finish_room_project", { next: true });
        if (r) this._toast(`🎉 ${r.finished?.room || "Room"} finished${r.project ? ` · next up: the ${r.project.room}` : ""}`);
        return;
      }
      case "room-sheet":
        return this._roomSheet(el.dataset.room);
      case "edit-task":
        return this._taskSheet(this._findRoomTask(id));
      case "save-task": {
        const name = v("#t-name");
        if (!name) return this._toast("Give the task a name");
        const note = this.shadowRoot.getElementById("t-note")?.value ?? "";
        if (await this._call("rename_room_task", { task: id, name, note })) this._closeSheet();
        return;
      }
      case "delete-task": {
        if (!el.dataset.sure) {
          el.dataset.sure = "1";
          el.textContent = "Tap again to delete";
          return;
        }
        this._closeSheet();
        if (await this._call("remove_room_task", { task: id })) this._toast("Deleted");
        return;
      }
      case "toggle-past":
        this._showPast = !this._showPast;
        return this._render();
      case "past-room":
        return this._pastSheet((this._data.room_log || []).find((r) => r.id === id));
      default:
        return;
    }
  }

  _jobSheet(job) {
    const d = this._data;
    const areas = d.areas.map((a) => `<option value="${esc(a.area_id)}" ${job?.area_id === a.area_id ? "selected" : ""}>${esc(a.name)}</option>`).join("");
    const people = d.people.map((p) => `<option value="${esc(p.entity_id)}" ${(job ? job.owner : this._owner()) === p.entity_id ? "selected" : ""}>${esc(p.name)}</option>`).join("");
    const presets = [[1, "Daily"], [7, "Weekly"], [14, "Fortnightly"], [30, "Monthly"], [90, "Quarterly"], [365, "Yearly"]];
    const every = job?.every_days ?? 7;
    const kind = job?.kind || "recurring";
    const help = {
      recurring: "It's due straight away, then again that many days after each time it's done.",
      adhoc: "No schedule: raise it when it needs doing, and it goes quiet again once it's done.",
      once: "Just this once: it's needed from now, and a week after it's done it disappears.",
    };
    const status = !job ? "" : job.kind === "adhoc"
      ? (job.status === "needed" ? raisedText(job.raised_days) : "Not needed right now")
      : job.kind === "once" ? (job.status === "done" ? "Done · goes a week after" : addedText(job.raised_days))
      : dueText(job.days_until_due);
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${job ? "Edit job" : "New job"}</h2>
      ${job ? `<div class="sub">${esc(status)}${job.last_done ? ` · last done ${esc(fmtDay(job.last_done.slice(0, 10)))}${job.last_done_by && this._person(job.last_done_by) ? ` by ${esc(this._person(job.last_done_by).name)}` : ""}` : " · never done"}</div>` : `<div class="sub" id="f-help">${help[kind]}</div>`}
      <label for="f-name">Job</label>
      <input id="f-name" value="${esc(job?.name || "")}" placeholder="e.g. Change the sheets" data-enter="save-job" data-id="${esc(job?.id || "")}">
      <label>Kind</label>
      <div class="seg" id="f-kind" role="group" aria-label="Kind">
        <button type="button" data-kind="recurring" class="${kind === "recurring" ? "on" : ""}" aria-pressed="${kind === "recurring"}">Recurring</button>
        <button type="button" data-kind="adhoc" class="${kind === "adhoc" ? "on" : ""}" aria-pressed="${kind === "adhoc"}">Ad hoc</button>
        <button type="button" data-kind="once" class="${kind === "once" ? "on" : ""}" aria-pressed="${kind === "once"}">Once-off</button></div>
      <div class="pair" id="f-often"${kind !== "recurring" ? " hidden" : ""}>
        <div><label for="f-every">How often</label>
          <select id="f-every">${presets.map(([n, l]) => `<option value="${n}" ${n === every ? "selected" : ""}>${l}</option>`).join("")}
            ${presets.some(([n]) => n === every) ? "" : `<option value="${every}" selected>${esc(everyText(every))}</option>`}
            <option value="custom">Other…</option></select></div>
        <div><label for="f-days">Days</label><input id="f-days" type="number" min="1" max="3650" value="${every}" inputmode="numeric"></div>
      </div>
      ${job ? "" : `<label class="check" id="f-raised-wrap"${kind === "adhoc" ? "" : " hidden"}><input type="checkbox" id="f-raised" checked> Needs doing now</label>`}
      <label for="f-est">Estimate (minutes)</label>
      <input id="f-est" type="number" min="1" max="1440" inputmode="numeric" placeholder="Optional, e.g. 20" value="${esc(job?.estimate_minutes ?? "")}">
      <label for="f-room">Room</label>
      <select id="f-room"><option value="">No particular room</option>${areas}</select>
      <label for="f-owner">Usually done by</label>
      <select id="f-owner"><option value="">Anyone</option>${people}</select>
      <label for="f-note">Notes</label>
      <textarea id="f-note" maxlength="500" placeholder="e.g. which product to use, where things go">${esc(job?.note || "")}</textarea>
      <div class="row2">
        ${job ? `<button class="btn danger" data-action="delete-job" data-id="${esc(job.id)}">Delete</button>` : `<button class="btn" data-action="close">Cancel</button>`}
        <button class="btn primary" data-action="save-job" data-id="${esc(job?.id || "")}">${job ? "Save" : "Add job"}</button>
      </div>`;
    const sel = this.shadowRoot.getElementById("f-every");
    const days = this.shadowRoot.getElementById("f-days");
    sel.addEventListener("change", () => {
      if (sel.value === "custom") days.focus();
      else days.value = sel.value;
    });
    const kindBox = this.shadowRoot.getElementById("f-kind");
    kindBox.addEventListener("click", (e) => {
      const b = e.target.closest("[data-kind]");
      if (!b) return;
      for (const x of kindBox.querySelectorAll("[data-kind]")) {
        x.classList.toggle("on", x === b);
        x.setAttribute("aria-pressed", String(x === b));
      }
      const adhoc = b.dataset.kind === "adhoc";
      this.shadowRoot.getElementById("f-often").hidden = b.dataset.kind !== "recurring";
      const raised = this.shadowRoot.getElementById("f-raised-wrap");
      if (raised) raised.hidden = !adhoc;
      const helpEl = this.shadowRoot.getElementById("f-help");
      if (helpEl) helpEl.textContent = help[b.dataset.kind];
    });
    this.shadowRoot.getElementById("sheet").hidden = false;
    if (!job) this.shadowRoot.getElementById("f-name").focus();
  }

  async _saveJob(id) {
    const $ = (x) => this.shadowRoot.getElementById(x);
    const name = $("f-name").value.trim();
    const kind = this.shadowRoot.querySelector("#f-kind .on")?.dataset.kind || "recurring";
    const every = parseInt($("f-days").value, 10);
    const estRaw = $("f-est").value.trim();
    const est = estRaw ? Number(estRaw) : null;
    if (!name) return this._toast("Give the job a name");
    if (kind === "recurring" && !(every >= 1)) return this._toast("How often must be at least 1 day");
    if (est !== null && !(Number.isInteger(est) && est >= 1 && est <= 1440)) return this._toast("The estimate must be 1 to 1440 minutes");
    const room = $("f-room").value;
    const owner = $("f-owner").value;
    const note = $("f-note").value;
    const often = kind === "recurring" ? { every_days: every } : {};
    const r = id
      ? await this._call("update_job", { job: id, name, kind, ...often, estimate_minutes: est, room: room || null, owner: owner || null, note })
      : await this._call("add_job", {
          name, kind, ...often, ...(kind === "adhoc" ? { raised: $("f-raised").checked } : {}),
          ...(est !== null ? { estimate_minutes: est } : {}), ...(room ? { room } : {}), ...(owner ? { owner } : {}), ...(note.trim() ? { note } : {}),
        });
    if (r) {
      this._closeSheet();
      this._toast(id ? "Saved" : `Added ${name}`);
    }
  }

  _closeSheet() {
    this._picker = null;
    this.shadowRoot.getElementById("sheet").hidden = true;
    this.shadowRoot.getElementById("dlg").innerHTML = "";
  }
}

if (!customElements.get("household-management-card")) {
  customElements.define("household-management-card", HouseholdManagementCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "household-management-card",
    name: "Household Management",
    description: "Household jobs by room (recurring, ad hoc and once-off), sessions, and the room-by-room project.",
  });
  console.info(`%c HOUSEHOLD-MANAGEMENT-CARD %c ${VERSION} `, "background:#0a7;color:#fff", "background:#333;color:#fff");
}
