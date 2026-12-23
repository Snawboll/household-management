/*
 * Household Management card: jobs (grouped by room, or the older Due now /
 * Coming up / Later view, with a filter bar) and sessions (named lists of jobs to
 * do in one go; a sticky session belongs to a room and stays open until ended).
 * `show: regular`, `show: session` or `show: rooms` (sticky sessions) shows one
 * part; `show: suggest` shows the next job to do in one row; the default shows jobs and any open sessions. `owner: person.x` shows
 * that person's jobs only (`include_unowned: true` adds jobs nobody owns).
 * Jobs are recurring (due every N days), ad hoc (raised when needed, idle once
 * done) or once-off (needed until done, then gone a week later), and may have
 * ordered stages: the tick does the current stage, the last one completes the job;
 * tapping the stage opens its checklist, to tick ahead or step back. A stage can
 * wait on the one before ("Oil +1d"), and a started job shows as in progress.
 *
 * Display first (BR-UI-06): a tap on the tick or a stage ticks it; a tap on a job opens
 * its details, read-only, with an Edit button that turns the sheet into the editor.
 * The details also hold the job's actions: done (or the next stage), the timer, and
 * Skip and Snooze for recurring jobs.
 *
 * Plain web component, no build step and no external imports. It subscribes to
 * `household_management/subscribe` for a live snapshot and changes things only
 * through the integration's actions, so every rule lives in Python.
 *
 * Layout: #top (title, + Job) · #body (re-rendered on every update) ·
 * #sheet (dialogs) · #toast.
 */

const VERSION = "0.28.0";
const DOMAIN = "household_management";
const SOON_DAYS = 7; // "Coming up" shows jobs due within a week
const ONCE_KEEP_DAYS = 7; // a done once-off job goes this many days later (BR-ONCE-03)
const TIME_PRESETS = [[null, "No limit"], [30, "30 min"], [60, "1 h"], [90, "1½ h"], [120, "2 h"], [180, "3 h"]];
const VIEW_KEY = "household-management-card:view"; // "rooms" (default) or "due", per browser
// BR-UI-12: how a job with an action and object is named on its tile, per browser:
// "icon" (the action's icon, then the object), "word" (the action small above the
// object) or "full" (the job's full name).
// BR-JOB-10: each action's icon (Material Design Icons, as HA has them) and an emoji
// for outside HA.
const ACTIONS = {
  Clean: ["mdi:spray-bottle", "🧴"], Wipe: ["mdi:hand-wash", "🧽"], Dust: ["mdi:feather", "🪶"],
  Vacuum: ["mdi:vacuum", "🧹"], Mop: ["mdi:bucket-outline", "🪣"], Sweep: ["mdi:broom", "🧹"],
  Scrub: ["mdi:brush", "🪥"], Wash: ["mdi:washing-machine", "🫧"], Change: ["mdi:swap-horizontal", "🔄"],
  Empty: ["mdi:delete-outline", "🗑️"], "Take out": ["mdi:trash-can-outline", "🗑️"], Tidy: ["mdi:shimmer", "✨"],
  Sort: ["mdi:sort-variant", "🗂️"], Clear: ["mdi:package-variant-closed", "📦"], Organise: ["mdi:file-cabinet", "🗄️"],
  Check: ["mdi:magnify", "🔍"], Test: ["mdi:check-circle-outline", "✅"], Review: ["mdi:clipboard-check-outline", "📋"],
  Replace: ["mdi:wrench", "🔧"], Restock: ["mdi:cart-outline", "🛒"], Water: ["mdi:watering-can", "🚿"],
  Weed: ["mdi:sprout", "🌱"], Spray: ["mdi:spray", "💨"], Mow: ["mdi:mower", "🌿"],
};
const FILTER_KEY = "household-management-card:filter"; // BR-UI-05: per browser, per owner tab
const NONE = "__none"; // filter value: no owner / no room
const COLLAPSE_KEY = "household-management-card:collapsed"; // BR-UI-09: per browser, per owner tab
// To do: due (or overdue), in progress, or needed (raised ad hoc, open once-off).
const todo = (j) => j.status === "due" || j.status === "needed" || j.status === "in_progress";
// BR-STAGE-08/09: "Put on (2 of 3)", "Empty next (3 of 3)" once started, or "Oil ready tomorrow".
// BR-STAGE-12: a held stage ("Dishwasher running · ready about 9:30pm") waits too.
const waiting = (j) => !!j.stage_held || (!!j.stage_ready_at && new Date(j.stage_ready_at) > new Date());
const readyText = (j) => j.stage_held
  ? [j.stage_hold_reason || "On hold", j.stage_hold_until && new Date(j.stage_hold_until) > new Date() ? `ready about ${whenText(j.stage_hold_until)}` : ""].filter(Boolean).join(" · ")
  : `ready ${whenText(j.stage_ready_at)}`;
const stageText = (j) => !j.stage_count ? ""
  : j.stage_held ? `${readyText(j)} · then ${j.stage_name}`
  : waiting(j) ? `${j.stage_name} ready ${whenText(j.stage_ready_at)}`
  : `${j.stage_name}${j.status === "in_progress" ? " next" : ""} (${j.stage_number} of ${j.stage_count})`;
// A time today, yesterday, tomorrow or this week: "8:40pm", "yesterday 8:40pm", "Tue 7am".
const clock = (d) => d.toLocaleTimeString("en-AU", { hour: "numeric", minute: d.getMinutes() ? "2-digit" : undefined }).replace(/\s/g, "").toLowerCase();
const whenText = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(d) - day(new Date())) / 86400000);
  if (diff === 0) return clock(d);
  if (diff === -1) return `yesterday ${clock(d)}`;
  if (diff === 1) return `tomorrow ${clock(d)}`;
  if (Math.abs(diff) < 7) return `${d.toLocaleDateString("en-AU", { weekday: "short" })} ${clock(d)}`;
  return d.toLocaleDateString("en-AU", { day: "numeric", month: "short" });
};
// BR-TIME: a running timer's elapsed time, e.g. "12 min", "1 h 5 min".
const elapsed = (iso) => {
  const m = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 1 ? "<1 min" : durText(m);
};
const waitText = (h) => (h % 24 === 0 ? `+${h / 24}d` : `+${h}h`);
// Stages as typed in the editor: "Oil +1d" for a stage that waits.
const stageLines = (j) => (j?.stages || []).map((n, i) => (j.stage_waits?.[i] ? `${n} ${waitText(j.stage_waits[i])}` : n));
const matText = (j) => (j.materials?.length ? `<div class="note">🧺 ${esc(j.materials.join(", "))}</div>` : "");

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmtDay = (iso) =>
  iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-AU", { weekday: "short", day: "numeric", month: "short" }) : "";
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
// BR-DUE-07: "overdue" only once late by a big share of the interval; before that, "Due now".
const dueText = (d, overdue = true) =>
  d < 0 && !overdue ? "Due now" : d < -1 ? `${-d} days overdue` : d === -1 ? "1 day overdue" : d === 0 ? "Due today" : d === 1 ? "Due tomorrow" : `In ${d} days`;
const dueOf = (j) => dueText(j.days_until_due, j.overdue);
// Done today and not due again yet: a ✓ with the time, greyed (BR-UI-10/11).
const doneToday = (j) => j.status !== "due" && j.status !== "in_progress" && j.status !== "needed" && !!j.last_done && daysSince(j.last_done) === 0;
const ago = (days) =>
  days === null || days === undefined ? "" : days <= 0 ? "today" : days === 1 ? "yesterday" : days < 14 ? `${days} days ago`
    : days < 60 ? `${Math.round(days / 7)} weeks ago` : days < 730 ? `${Math.round(days / 30)} months ago` : `${Math.round(days / 365)} years ago`;
const daysSince = (iso) => (iso ? Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)) : null);
// BR-ADHOC-04: how long ago an ad hoc job was raised, always in days.
const raisedText = (d) => (d === null || d === undefined ? "Needed" : d <= 0 ? "Raised today" : d === 1 ? "Raised yesterday" : `Raised ${d} days ago`);
// BR-ONCE-02: a once-off job reads from when it was added.
const addedText = (d) => (d === null || d === undefined ? "Needed" : d <= 0 ? "Added today" : d === 1 ? "Added yesterday" : `Added ${d} days ago`);
const KIND_LABEL = { recurring: "Recurring", adhoc: "Ad hoc", once: "Once-off" };
// BR-TIME-01: an estimate, e.g. ~20 min, ~1 h 30 min.
const durText = (m) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`);
const estText = (m) => (!m ? "" : `~${durText(m)}`);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"}`;
const WEEKDAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// BR-SEASON-03: "Oct–Mar" for a run of months (wrapping the year end), else the months listed.
function seasonText(j) {
  const ms = j.active_months || [];
  if (j.in_season == null || !ms.length) return "";
  const on = new Set(ms);
  const start = ms.find((m) => !on.has(m === 1 ? 12 : m - 1));
  if (start !== undefined) {
    let end = start;
    let n = 1;
    while (on.has(end === 12 ? 1 : end + 1) && n < ms.length) { end = end === 12 ? 1 : end + 1; n++; }
    if (n === ms.length) return start === end ? `${MONTHS[start - 1]} only` : `${MONTHS[start - 1]}–${MONTHS[end - 1]} only`;
  }
  return `${ms.map((m) => MONTHS[m - 1]).join(", ")} only`;
}
// BR-SCHED-02: the editor's schedule, read from and written to an RRULE.
function parseRule(rule) {
  const p = Object.fromEntries((rule || "").split(";").map((x) => x.split("=")));
  if (p.FREQ === "WEEKLY") return { type: "weekly", interval: Number(p.INTERVAL || 1), days: (p.BYDAY || "").split(",").filter(Boolean) };
  if (p.FREQ === "MONTHLY" && p.BYMONTHDAY) return { type: "monthday", monthday: Number(p.BYMONTHDAY) };
  if (p.FREQ === "MONTHLY" && p.BYDAY) return { type: "nthday", nth: Number(p.BYDAY.slice(0, -2)), day: p.BYDAY.slice(-2) };
  return { type: "every" };
}
function ruleString(r) {
  if (r.type === "weekly") return `FREQ=WEEKLY${r.interval > 1 ? `;INTERVAL=${r.interval}` : ""};BYDAY=${r.days.join(",")}`;
  if (r.type === "monthday") return `FREQ=MONTHLY;BYMONTHDAY=${r.monthday}`;
  if (r.type === "nthday") return `FREQ=MONTHLY;BYDAY=${r.nth}${r.day}`;
  return null;
}
const everyText = (n) => (n === 1 ? "Daily" : n === 7 ? "Weekly" : n === 14 ? "Fortnightly" : n % 7 === 0 ? `Every ${n / 7} weeks` : `Every ${n} days`);

// ------------------------------------------------ which jobs show (BR-UI-05, BR-UI-10)
// Pure functions, tested on their own by tests/e2e/logic.js through the card's `logic`.

// The Show choice in the Filter panel (BR-UI-05). New browsers start on "routines".
const SHOW_OPTIONS = [["all", "Show all jobs"], ["routines", "Show all, but routines only when due"], ["todo", "Show only what's to do"]];
const DEFAULT_SHOW = "routines";
// Shown when only what's due is shown: to do, or done today, so a tick stays in view until tomorrow.
const dueOrDoneToday = (j) => todo(j) || doneToday(j);
// Whose job it is now: who's doing it next time if set, else its owner (BR-JOB-11).
const who = (j) => j.assignee || j.owner || null;
// Today as YYYY-MM-DD, local time.
const todayIso = () => { const t = new Date(); return new Date(t.getTime() - t.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };

// The Filter panel's lists, the label pills and the search box. `names` turns ids into
// names for the search: { area(id), person(id), label(id) }.
function matchesFilter(j, f, text, names) {
  if (f.owner && (f.owner === NONE ? who(j) : who(j) !== f.owner)) return false;
  if (f.room && (f.room === NONE ? j.area_id : j.area_id !== f.room)) return false;
  if (f.kind && j.kind !== f.kind) return false;
  if (f.label && !(j.labels || []).includes(f.label)) return false;
  // Every word typed must appear in the name, action, object, room, owner or a label.
  const words = (text || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = [j.name, j.action, j.object, names.area(j.area_id), names.person(j.owner), names.person(j.assignee), ...(j.labels || []).map(names.label)]
    .filter(Boolean).join(" ").toLowerCase();
  return words.every((w) => hay.includes(w));
}

// BR-UI-17: the next job to do, best first. First what's not ticked in an open session
// (ordinary sessions before room ones), due or not; then what's to do. Either way: not
// waiting on a stage; someone's own or nobody's when `me` is known (anyone's on a shared
// login); most overdue (or longest raised) first, those with no estimate after.
function suggestJobs(jobs, me, sessions = []) {
  const mine = (j) => !waiting(j) && (!me || !who(j) || who(j) === me);
  const late = (j) => (j.days_until_due ?? -(j.raised_days ?? 0));
  const order = (a, b) => late(a) - late(b) || a.name.localeCompare(b.name);
  const best = (list) => [...list.filter((j) => j.estimate_minutes).sort(order), ...list.filter((j) => !j.estimate_minutes).sort(order)];
  const byId = new Map(jobs.map((j) => [j.id, j]));
  const inSession = (sticky) => sessions.filter((s) => !!s.sticky === sticky)
    .flatMap((s) => s.jobs.filter((e) => !e.done).map((e) => byId.get(e.id)))
    .filter((j) => j && mine(j));
  const first = [...best(inSession(false)), ...best(inSession(true))];
  const seen = new Set(first.map((j) => j.id));
  return [...first, ...best(jobs.filter((j) => !seen.has(j.id) && todo(j) && mine(j)))];
}

// Split what passes the filter into the three lanes (BR-UI-10), after the Show choice.
function laneJobs(jobs, show) {
  const shown = jobs.filter((j) => (show === "todo" || (show === "routines" && j.routine) ? dueOrDoneToday(j) : true));
  return {
    routines: shown.filter((j) => j.routine),
    projects: shown.filter((j) => !j.routine && j.stage_count),
    rest: shown.filter((j) => !j.routine && !j.stage_count),
  };
}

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
  .btn.ok { background: var(--success-color, #43a047); color: #fff; font-weight: 600; }
  .dlg .row2 .btn.ok { flex: 2; }
  .btn.danger { color: var(--error-color, #db4437); }
  .btn.small { min-height: 36px; padding: 0 12px; font-size: .9em; }
  .body { padding: 0 8px 12px; }
  .search { padding: 4px 16px 4px; }
  .search input { width: 100%; box-sizing: border-box; min-height: 40px; }
  .ghead { display: flex; align-items: center; gap: 8px; padding: 12px 8px 6px; font-weight: 600; color: var(--secondary-text-color); font-size: .85em; text-transform: uppercase; letter-spacing: .03em; }
  .ghead .count { margin-left: auto; font-weight: 400; text-transform: none; }
  .ghead.click { cursor: pointer; user-select: none; border-radius: 8px; }
  .ghead.click:hover { background: var(--secondary-background-color); }
  .chev-s { width: 1em; display: inline-block; }
  .room h3.click { cursor: pointer; user-select: none; }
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
  .dot.due { background: var(--warning-color, #f59e0b); }
  .dot.due.over { background: var(--error-color, #db4437); }
  .dot.soon { background: none; border: 2px solid var(--warning-color, #f59e0b); width: 6px; height: 6px; }
  .dot.done { background: var(--success-color, #43a047); }
  .dot.needed { background: var(--primary-color); }
  .dot.idle { background: var(--divider-color); border: 1px solid var(--secondary-text-color); }
  .dot.in_progress { background: conic-gradient(var(--primary-color) 0 50%, var(--divider-color) 50% 100%); }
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
  .dlg .li.click { cursor: pointer; display: flex; gap: 8px; align-items: baseline; }
  /* Job details (BR-UI-07): theme colours only, so it matches the rest of the dashboard. */
  .det-head { display: flex; align-items: flex-start; gap: 10px; }
  .det-head h2 { flex: 1; min-width: 0; font-size: 1.45em; line-height: 1.2; margin: 0; overflow-wrap: anywhere; }
  .schip { --c: var(--primary-color); flex: none; margin-top: 3px; padding: 4px 12px; border-radius: 999px; font-size: .8em; font-weight: 600; white-space: nowrap;
    color: var(--c); background: color-mix(in srgb, var(--c) 16%, transparent); }
  .schip.late { --c: var(--error-color, #db4437); }
  .schip.due, .schip.soon { --c: var(--warning-color, #f59e0b); }
  .fresh { display: flex; align-items: center; gap: 12px; margin: 4px 0 12px; padding: 10px 12px; border-radius: 12px;
    background: color-mix(in srgb, var(--primary-color) 10%, transparent); }
  .fresh span { flex: 1; }
  .strip { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; margin: 4px 0 12px; }
  .rt { display: flex; align-items: center; gap: 6px; padding: 8px 8px 8px 12px; border-radius: 12px; background: var(--secondary-background-color);
    border-left: 4px solid var(--divider-color); min-width: 0; }
  .rt.due, .rt.in_progress { border-left-color: var(--warning-color, #f59e0b); }
  .rt.soon { border-left-color: color-mix(in srgb, var(--warning-color, #f59e0b) 45%, transparent); }
  .rt.needed { border-left-color: var(--primary-color); }
  .rt.overdue { border-left-color: var(--error-color, #db4437); }
  .rt.done { border-left-color: var(--success-color, #43a047); }
  .rt.fin { opacity: .65; border-left-color: var(--success-color, #43a047); }
  .rt .sub.late { color: var(--error-color, #db4437); font-weight: 500; }
  .rt .raise.small { min-height: 36px; padding: 0 10px; font-size: .85em; }
  .rt .main { flex: 1; min-width: 0; cursor: pointer; }
  .rt .name { font-weight: 500; overflow: hidden; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-height: 1.25; overflow-wrap: anywhere; }
  .rt .sub { font-size: .85em; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rt .tick { width: 36px; height: 36px; flex: none; }
  .rt .tick.add { color: var(--primary-color); border-color: var(--primary-color); font-weight: 700; }
  .rt .tick.in-other { opacity: .35; }
  .sg { display: flex; align-items: center; gap: 6px; padding: 8px 8px 8px 16px; min-height: 56px; }
  .sg-main { flex: 1; min-width: 0; cursor: pointer; }
  .sg-name { font-weight: 500; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .sg-next { font-size: .7em; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--primary-color); margin-right: 4px; }
  .sg-sub { color: var(--secondary-text-color); font-size: .85em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sg-b { flex: none; width: 40px; height: 40px; border-radius: 50%; background: var(--secondary-background-color, #eef1f4); font-size: 1.1em; }
  .sg-b.ok { background: var(--success-color, #43a047); color: #fff; }
  .pickbar { position: sticky; top: calc(var(--header-height, 0px) + 8px); z-index: 2; display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin: 0 8px 8px; padding: 8px 8px 8px 14px; border-radius: 12px; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .pickbar .btn { background: var(--card-background-color, #fff); color: var(--primary-text-color); }
  .acts .pick-line { align-items: center; }
  .acts .pick-line .lbl { font-size: .85em; color: var(--secondary-text-color); margin-right: 4px; }
  .acts .pick-line .btn { flex: 0 1 auto; min-width: 0; }
  .rt .act-w { display: block; font-size: .7em; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--primary-color); line-height: 1.3; }
  .sublane { display: flex; align-items: center; gap: 4px; margin: 8px 0 4px; font-size: .8em; font-weight: 700; letter-spacing: .04em; color: var(--secondary-text-color); }
  .sublane ha-icon { --mdc-icon-size: 16px; }
  label .hint { font-weight: 400; color: var(--secondary-text-color); }
  .sublane.jobs { border-top: 1px solid var(--divider-color); padding-top: 10px; margin-top: 4px; }
  /* Routines are lighter, outlined tiles; other jobs keep the filled tile. */
  .strip.routines .rt { background: transparent; border-top: 1px solid var(--divider-color); border-right: 1px solid var(--divider-color); border-bottom: 1px solid var(--divider-color); padding-top: 6px; padding-bottom: 6px; }
  .lane { margin: 16px 0 4px; font-size: .8em; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--primary-color); }
  .schip.done { --c: var(--success-color, #43a047); }
  .schip.idle { --c: var(--secondary-text-color); }
  .det-sched { color: var(--secondary-text-color); font-size: .9em; margin: 4px 0 12px; }
  .facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
  .fact { display: flex; align-items: center; gap: 10px; padding: 8px; border-radius: 12px; background: var(--secondary-background-color); min-width: 0; }
  .fact .ic { width: 34px; height: 34px; border-radius: 50%; display: grid; place-items: center; flex: none; font-size: 1.05em;
    color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 14%, transparent); --mdc-icon-size: 20px; }
  .fact .k { font-size: .75em; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .03em; }
  .fact .v { font-weight: 500; overflow-wrap: anywhere; }
  .fact .v small { font-weight: 400; color: var(--secondary-text-color); }
  .sect { margin-top: 16px; }
  .sect-h { display: flex; align-items: baseline; gap: 8px; font-weight: 600; font-size: .85em; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .03em; margin-bottom: 6px; }
  .sect-h .count { margin-left: auto; text-transform: none; font-weight: 500; letter-spacing: 0; }
  .stage-list { cursor: pointer; border-radius: 12px; }
  .stage-list:hover { background: var(--secondary-background-color); }
  .st { display: flex; align-items: center; gap: 10px; padding: 6px 4px; }
  .st .mk { width: 24px; height: 24px; border-radius: 50%; border: 2px solid var(--divider-color); display: grid; place-items: center; font-size: .75em; flex: none; }
  .st.ticked .mk { background: var(--success-color, #43a047); border-color: var(--success-color, #43a047); color: #fff; }
  .st.ticked .nm { color: var(--secondary-text-color); text-decoration: line-through; }
  .st.cur .mk { border-color: var(--primary-color); }
  .st.cur .nm { font-weight: 600; }
  .st .when { margin-left: auto; font-size: .8em; color: var(--secondary-text-color); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .fpanel { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 6px; }
  .lchip.lpick { cursor: pointer; opacity: .55; border: 1px dashed currentColor; }
  .lchip.lpick.on { opacity: 1; border-style: solid; }
  #f-labels { margin-bottom: 8px; }
  .lchip { --c: var(--primary-color); display: inline-flex; align-items: center; gap: 4px; padding: 4px 12px; border-radius: 999px; font-size: .85em; font-weight: 500;
    color: var(--c); background: color-mix(in srgb, var(--c) 15%, transparent); border: 1px solid color-mix(in srgb, var(--c) 35%, transparent); --mdc-icon-size: 16px; }
  .mats { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 4px 12px; }
  .mats li { display: flex; gap: 8px; align-items: center; }
  .mats li::before { content: "✓"; color: var(--success-color, #43a047); font-weight: 700; }
  .acts { display: flex; flex-direction: column; gap: 8px; margin-top: 16px; }
  .acts .btn.big { min-height: 52px; font-size: 1.05em; width: 100%; }
  .acts .line { display: flex; gap: 8px; flex-wrap: wrap; }
  .acts .line .btn { flex: 1 1 0; min-width: 120px; }
  .timer { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 12px; background: color-mix(in srgb, var(--primary-color) 12%, transparent); }
  .timer .t { flex: 1; font-weight: 600; color: var(--primary-color); font-variant-numeric: tabular-nums; }
  .timer.stale { background: color-mix(in srgb, var(--warning-color, #f59e0b) 14%, transparent); }
  .timer.stale .t { color: var(--warning-color, #f59e0b); font-weight: 500; }
  .linkbtn { color: var(--primary-color); font-size: .85em; padding: 6px 0; text-decoration: underline; }
  .notes { white-space: pre-wrap; overflow-wrap: anywhere; padding: 12px 14px; border-radius: 12px; font-size: .92em; line-height: 1.45;
    background: color-mix(in srgb, var(--secondary-background-color) 70%, transparent); color: var(--primary-text-color); border-left: 3px solid var(--divider-color); }
  .dlg .li.stg { align-items: center; min-height: 52px; }
  .dlg .li .when { margin-left: auto; font-size: .8em; color: var(--secondary-text-color); white-space: nowrap; }
  textarea { min-height: 72px; resize: vertical; line-height: 1.35; }
  .note { font-size: .8em; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 1px; }
  .box { width: 32px; height: 32px; border-radius: 8px; border: 2px solid var(--divider-color); display: grid; place-items: center; flex: none; background: var(--card-background-color, #fff); }
  .box.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
  .toast-undo { color: var(--primary-color, #03a9f4); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; margin-left: 12px; padding: 4px; }
  .toast { position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%); background: #323232; color: #fff; padding: 12px 16px; border-radius: 8px; z-index: 20; max-width: 90vw; }
  .toast[hidden] { display: none; }
  .box[disabled] { opacity: .35; cursor: default; }
  .fits { color: var(--success-color, #43a047); }
  .over { color: var(--error-color, #db4437); }
  .rt .done-name, .row .main .done-name { text-decoration: line-through; opacity: .6; }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 8px 0; }
  .filters .btn { flex: none; }
  .filters select { flex: 1 1 120px; width: auto; min-height: 40px; padding: 6px 8px; font-size: .9em; }
  .filters select.set { border-color: var(--primary-color); color: var(--primary-color); }
  .stage { color: var(--primary-color); font-weight: 500; padding: 4px 0; text-decoration: underline dotted; text-underline-offset: 3px; }
  [hidden] { display: none !important; }
`;

class HouseholdManagementCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._filter = {};
    this._collapsed = new Set();
    try {
      this._view = localStorage.getItem(VIEW_KEY) === "due" ? "due" : "rooms";
    } catch (_e) {
      this._view = "rooms";
    }
    this._text = "";
  }

  static getStubConfig() {
    return {};
  }

  // The pure rules above, for tests.
  static get logic() {
    return { parseRule, ruleString, seasonText, matchesFilter, laneJobs, suggestJobs, todo, doneToday, who, SHOW_OPTIONS, DEFAULT_SHOW };
  }

  setConfig(config) {
    this._config = config || {};
    try {
      this._filter = JSON.parse(localStorage.getItem(this._filterKey()) || "{}") || {};
    } catch (_e) {
      this._filter = {};
    }
    delete this._filter.status; // a filter stored before Show replaced the Status list
    if (!SHOW_OPTIONS.some(([v]) => v === this._filter.show)) this._filter.show = DEFAULT_SHOW;
    this._showFilter = false;
    try {
      // "Later" in the due-date view starts folded.
      this._collapsed = new Set(JSON.parse(localStorage.getItem(this._collapseKey()) || '["due:later"]'));
    } catch (_e) {
      this._collapsed = new Set(["due:later"]);
    }
  }

  _collapseKey() {
    return `${COLLAPSE_KEY}:${this._config?.owner || "all"}`;
  }

  _saveCollapsed() {
    try {
      localStorage.setItem(this._collapseKey(), JSON.stringify([...this._collapsed]));
    } catch (_e) {
      // storage blocked: it just isn't remembered
    }
  }

  _head(key, title, count) {
    // BR-UI-09: a section header that folds its section away; the counts stay visible.
    const open = !this._collapsed.has(key);
    return `<div class="ghead click" data-action="collapse" data-key="${esc(key)}" role="button" tabindex="0" aria-expanded="${open}">
      <span class="chev-s">${open ? "▾" : "▸"}</span>${title}<span class="count">${count}</span></div>`;
  }

  _filterKey() {
    return `${FILTER_KEY}:${this._config?.owner || "all"}`;
  }

  getCardSize() {
    return this._config?.show === "suggest" ? 1 : 8;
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
    if (this._timerTick) {
      clearInterval(this._timerTick);
      this._timerTick = null;
    }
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
          <button class="btn small" id="feedback" data-action="feedback" hidden title="Say how the features you've switched on are going">Feedback</button>
          <button class="btn small" id="new-session" data-action="new-session" hidden>＋ Session</button>
          <button class="btn small" id="new-job" data-action="new-job">＋ Job</button></div>
        <div class="search" id="search" hidden><input type="search" id="q" placeholder="Search jobs" aria-label="Search jobs" autocomplete="off" enterkeyhint="search"></div>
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
      // A stage in the checklist (role="checkbox") or the stage list in the details (role="button"): Enter or Space.
      else if ((e.key === "Enter" || e.key === " ") && ["checkbox", "button"].includes(e.target.getAttribute("role")) && e.target.dataset.action) {
        e.preventDefault();
        this._action(e.target.dataset.action, e.target);
      }
    });
    root.addEventListener("change", (e) => {
      if (e.target.dataset.change) this._action(e.target.dataset.change, e.target);
    });
    root.getElementById("sheet").addEventListener("click", (e) => {
      if (e.target.id === "sheet") this._closeSheet();
    });
    // BR-UI-14: the search box sits outside the redrawn body, so typing never loses focus.
    root.getElementById("q").addEventListener("input", (e) => {
      this._text = e.target.value;
      this._render();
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
    // The session picker and a stage checklist follow live changes (another phone ticking...).
    if (this._picker && !this.shadowRoot.getElementById("sheet").hidden) this._pickerSheet(this._picker);
    if (this._stagesFor && !this.shadowRoot.getElementById("sheet").hidden) this._stageSheet(this._stagesFor);
    if (this._detailFor && !this.shadowRoot.getElementById("sheet").hidden) this._detailSheet(this._detailFor);
    this._tickTimers();
  }

  _tickTimers() {
    // BR-TIME: running timers count up on screen, so redraw every 30 s while any run.
    const running = (this._data?.jobs || []).some((j) => j.timer_started);
    if (running && !this._timerTick) {
      this._timerTick = setInterval(() => {
        this._render();
        if (this._detailFor && !this.shadowRoot.getElementById("sheet").hidden) this._detailSheet(this._detailFor);
      }, 30000);
    } else if (!running && this._timerTick) {
      clearInterval(this._timerTick);
      this._timerTick = null;
    }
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

  async _tick(id) {
    // BR-STAGE-05: the tick does the current stage; the last stage completes the job.
    const job = this._data.jobs.find((j) => j.id === id);
    const staged = !!job?.stage_count;
    const r = await this._call(staged ? "complete_stage" : "complete_job", { job: id });
    if (!r) return false;
    if (staged && r.stage_number !== 1) this._toast(`✓ ${job.stage_name} · next: ${r.stage_name}`);
    else this._doneToast(job?.name, r);
    return true;
  }

  async _raise(id) {
    const job = this._data.jobs.find((j) => j.id === id);
    if (!(await this._call("raise_job", { job: id }))) return false;
    this._toast(`${job?.name || "Job"} raised: it needs doing`);
    return true;
  }

  _toast(message, undoId = null) {
    // BR-UNDO-04: a Done that can be undone says so, with Undo, for a little longer.
    const el = this.shadowRoot.getElementById("toast");
    el.innerHTML = esc(message) + (undoId ? ` <button class="toast-undo" data-action="undo-done" data-id="${esc(undoId)}">Undo</button>` : "");
    el.hidden = false;
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => (el.hidden = true), undoId ? 8000 : 3500);
  }

  _doneToast(name, r) {
    this._toast(r.next_due ? `✓ ${name || "Done"} · next ${fmtDay(r.next_due)}` : `✓ ${name || "Done"}`, r.can_undo ? r.id : null);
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
    // The per-person filter: that person's jobs (BR-JOB-11: who's doing it next time
    // counts first) and, with include_unowned, jobs nobody has.
    const owner = this._owner();
    return !owner || who(j) === owner || (!!this._config?.include_unowned && !who(j));
  }

  _jobs() {
    const d = this._data;
    const names = {
      area: (id) => d.areas.find((a) => a.area_id === id)?.name,
      person: (id) => (id ? this._person(id)?.name : ""),
      label: (id) => (d.labels || []).find((l) => l.label_id === id)?.name,
    };
    return d.jobs.filter((j) => this._mine(j) && matchesFilter(j, this._filter, this._text, names));
  }

  _filterBar() {
    // BR-UI-05: the search box is above; here the Filter button and the label pills, and
    // inside the Filter panel the Show choice, person, room and kind, and Collapse all.
    const d = this._data;
    const f = this._filter;
    const sel = (key, label, options, any = true) => `<select data-change="filter" data-key="${key}" aria-label="${label}" class="${f[key] && (any || f[key] !== "all") ? "set" : ""}">
        ${any ? `<option value="">${label}: any</option>` : ""}${options.map(([v, l]) => `<option value="${esc(v)}" ${f[key] === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
    // The count includes the Show choice unless it's "all", so nothing is hidden unnoticed.
    const n = ["owner", "room", "kind", "label"].filter((k) => f[k]).length + (f.show !== "all" ? 1 : 0);
    let html = `<div class="filters" role="group" aria-label="Filter jobs">
      <button class="btn small ${n ? "primary" : ""}" data-action="filter-toggle" aria-expanded="${!!this._showFilter}">Filter${n ? ` · ${n}` : ""} ${this._showFilter ? "▴" : "▾"}</button>`;
    // Label pills: one tap shows only that label's jobs, a second tap shows all again.
    for (const l of d.labels || []) {
      html += this._labelChip(l.label_id, f.label === l.label_id).replace('<button type="button" class="lchip', '<button type="button" data-action="label-filter" class="lchip');
    }
    if (!this._showFilter) return html + `</div>`;
    // The selects sit in their own box, kept across redraws (see _render): replacing a
    // select while Android's picker is still on screen jumps the picker to the top of the page.
    const plain = (key, label, options) => key + label + options.map(([v, l]) => v + "\u0000" + l).join("\u0001");
    const parts = [];
    const add = (key, label, options, any = true) => {
      parts.push(plain(key, label, options));
      return sel(key, label, options, any);
    };
    html += `<span class="fsel" style="display:contents">`;
    html += add("show", "Show", SHOW_OPTIONS, false);
    if (!this._owner()) html += add("owner", "Person", [...d.people.map((p) => [p.entity_id, p.name]), [NONE, "Nobody"]]);
    html += add("room", "Room", [...d.areas.map((a) => [a.area_id, a.name]), [NONE, "No room"]]);
    html += add("kind", "Kind", Object.entries(KIND_LABEL));
    this._selShape = parts.join("\u0002");
    html += `</span><div class="fpanel">`;
    if (n) html += `<button class="btn small" data-action="filter-clear">Clear all</button>`;
    return html + `<button class="btn small" data-action="collapse-all">Collapse all</button></div></div>`;
  }

  _title(show) {
    if (this._config?.title) return this._config.title;
    const owner = this._owner();
    if (owner) return `${this._person(owner)?.name || owner.replace(/^person\./, "")}'s jobs`;
    return show === "rooms" ? "Room sessions" : show === "session" ? "Sessions" : "Jobs";
  }

  _render() {
    const d = this._data;
    if (!d) return;
    const show = this._config?.show || "all";
    if (show === "suggest") return this._renderSuggest();
    // BR-UI-04: adding jobs to a session from the list shows the list, whatever the card shows.
    const picking = this._picking();
    const regular = !!picking || show === "all" || show === "regular";
    const sessions = !picking && (show === "session" || show === "rooms" || (show === "all" && (d.sessions || []).length > 0));
    this.shadowRoot.getElementById("title").textContent = this._title(show);
    this.shadowRoot.getElementById("new-job").hidden = !regular;
    this.shadowRoot.getElementById("new-session").hidden = show !== "session" && show !== "rooms";
    this.shadowRoot.getElementById("feedback").hidden = !(d.features || []).length; // BR-FEAT-04
    let html = "";
    if (picking) {
      html += `<div class="pickbar"><span>Adding to <b>${esc(picking.name)}</b> · ${plural(picking.total, "job")}</span>
        <button class="btn small" data-action="list-pick-done">Done</button></div>`;
    }
    if (sessions) html += this._sessionsBlock(show);
    const mine = regular ? this._data.jobs.filter((j) => this._mine(j)) : [];
    const jobs = regular ? this._jobs() : [];
    this.shadowRoot.getElementById("search").hidden = !mine.length;
    if (!regular) {
      // sessions only
    } else if (!mine.length) {
      const who = this._owner() ? this._person(this._owner())?.name : null;
      html += `<div class="empty">${who ? `No jobs for ${esc(who)} yet.` : "No jobs yet."} Tap <b>＋ Job</b> to add ${who ? "one" : "the first one"}.</div>`;
    } else {
      const on = (v) => (this._view === v ? "on" : "");
      html += `<div class="seg" role="group" aria-label="Group jobs">
          <button class="${on("rooms")}" data-action="view" data-view="rooms" aria-pressed="${this._view === "rooms"}">By room</button>
          <button class="${on("due")}" data-action="view" data-view="due" aria-pressed="${this._view === "due"}">By due date</button></div>`;
      html += this._filterBar();
      // BR-JOB-02: never-done jobs all due at once get a one-tap fresh start.
      if (d.fresh_start_count >= 3 && !this._owner()) {
        html += `<div class="fresh"><span>${d.fresh_start_count} jobs you haven't done yet are all due now.</span>
          <button class="btn primary" data-action="fresh-start" title="Spread them across their first interval, on the quietest days">Spread them out</button></div>`;
      }
      // BR-UI-10: three lanes: routines (jobs labelled Routine), the other jobs, and
      // projects (staged jobs that aren't routines), after the Show choice.
      const { routines, projects, rest } = laneJobs(jobs, this._filter.show);
      if (!jobs.length) html += `<div class="empty">No jobs match the filter.</div>`;
      else if (!routines.length && !rest.length && !projects.length) html += `<div class="empty">Nothing to do here. Nice.</div>`;
      // BR-UI-12: by room, each room's routines are a row at the top of its section;
      // by due date, they're one strip at the top.
      if (this._view === "due") {
        if (routines.length) html += this._routineStrip(routines);
        if (rest.length) {
          if (routines.length || projects.length) html += `<div class="lane">Jobs</div>`;
          html += this._dueView(rest);
        }
      } else if (routines.length || rest.length) {
        html += this._roomView([...routines, ...rest]);
      }
      if (projects.length) {
        const count = projects.filter(todo).length;
        html += this._head("lane:projects", "Projects", `${count ? `${count} to do · ` : ""}${projects.length}`)
          + (this._collapsed.has("lane:projects") ? "" : this._tiles(projects));
      }
    }
    const body = this.shadowRoot.getElementById("body");
    const typing = body.querySelector("#task-name");
    const draft = typing?.value || "";
    const focused = this.shadowRoot.activeElement?.id === "task-name";
    // Keep the filter selects across the redraw when they offer the same choices, so an
    // open or closing picker never loses the element it's drawn against.
    const oldSel = body.querySelector(".fsel");
    const keep = oldSel && this._shownShape === this._selShape && html.includes('<span class="fsel"');
    body.innerHTML = html;
    if (keep) {
      const fresh = body.querySelector(".fsel");
      fresh.replaceWith(oldSel);
      for (const s of oldSel.querySelectorAll("select")) {
        const want = this._filter[s.dataset.key] || "";
        if (s.value !== want) s.value = want;
        s.classList.toggle("set", !!want && want !== "all");
      }
    }
    this._shownShape = html.includes('<span class="fsel"') ? this._selShape : null;
    // The Collapse all button reads Expand all once every section shown is folded.
    const heads = [...body.querySelectorAll(".ghead[data-action=collapse]")];
    const all = body.querySelector("[data-action=collapse-all]");
    if (all) {
      all.hidden = !heads.length;
      all.textContent = heads.length && heads.every((h) => h.getAttribute("aria-expanded") === "false") ? "Expand all" : "Collapse all";
    }
    const fresh = body.querySelector("#task-name");
    if (fresh && draft) fresh.value = draft;
    if (fresh && focused) fresh.focus();
  }

  _routineStrip(list) {
    // BR-UI-10: what's due first, then coming up, then done for now. A tick does the
    // job (or its current stage); the name opens its details.
    const sorted = this._routineOrder(list);
    const count = list.filter(todo).length;
    let html = this._head("lane:routines", "Routines", `${count ? `${count} to do · ` : ""}${list.length}`);
    if (this._collapsed.has("lane:routines")) return html;
    return html + this._tiles(sorted, true, "routines");
  }

  _routineOrder(list) {
    // To do first, then coming up, then the rest, then done today.
    const order = (j) => (doneToday(j) ? 3 : j.status === "due" || j.status === "in_progress" ? 0 : j.status === "soon" ? 1 : 2);
    return [...list].sort((a, b) => order(a) - order(b));
  }

  _roomView(list) {
    // BR-JOB-05: by room (area name order), "No room" last. The order inside each room
    // comes from the integration: due, needed, soon, the rest, then idle ad hoc jobs.
    const d = this._data;
    const byId = new Map(list.map((j) => [j.id, j]));
    const groups = d.job_groups || [{ area_id: null, room: null, job_ids: d.jobs.map((j) => j.id) }];
    return groups.map((g) => {
      const jobs = g.job_ids.map((id) => byId.get(id)).filter(Boolean);
      if (!jobs.length) return "";
      const count = jobs.filter(todo).length;
      const key = `room:${g.area_id || NONE}`;
      const routines = jobs.filter((j) => j.routine);
      const others = jobs.filter((j) => !j.routine);
      return this._head(key, esc(g.room || "No room"), `${count ? `${count} to do · ` : ""}${jobs.length}`)
        + (this._collapsed.has(key) ? ""
          : (routines.length ? `<div class="sublane rtn"><ha-icon icon="mdi:sync"></ha-icon>Routines</div>${this._tiles(this._routineOrder(routines), false, "routines")}` : "")
            + (routines.length && others.length ? `<div class="sublane jobs">Other jobs</div>` : "")
            + this._tiles(others, false));
    }).join("");
  }

  _dueView(list) {
    // The 0.4.0 view. Needed ad hoc and once-off jobs count as due now; idle and
    // done ones sit under Later.
    const jobs = list; // already in order: due, needed, soon, the rest, idle, done once-off
    // BR-UI-03: Due now is everything to do (in progress, due, needed; BR-STAGE-09: a
    // started job however far off); Coming up has a due date in the next week; Later the rest.
    const due = jobs.filter(todo);
    const soon = jobs.filter((j) => !todo(j) && j.days_until_due != null && j.days_until_due > 0 && j.days_until_due <= SOON_DAYS);
    const later = jobs.filter((j) => !due.includes(j) && !soon.includes(j));
    let html = this._head("due:now", "Due now", due.length);
    if (!this._collapsed.has("due:now")) html += due.length ? this._tiles(due) : `<div class="empty">Nothing due. Nice.</div>`;
    if (soon.length) html += this._head("due:soon", "Coming up", soon.length) + (this._collapsed.has("due:soon") ? "" : this._tiles(soon));
    if (later.length) html += this._head("due:later", "Later", later.length) + (this._collapsed.has("due:later") ? "" : this._tiles(later));
    return html;
  }

  _tileName(j) {
    // BR-UI-12/16: "CLEAN" small above "Oven"; a job with no object shows its full name.
    if (!j.object) return esc(j.name);
    return `<span class="act-w">${esc(j.action || "")}</span>${esc(j.object)}`;
  }

  _tiles(list, showRoom = true, cls = "") {
    return list.length ? `<div class="strip ${cls}">${list.map((j) => this._tile(j, showRoom)).join("")}</div>` : "";
  }

  _tile(j, showRoom = true, extra = "") {
    // BR-UI-11: every job is a compact tile: a coloured left edge for its status, the
    // name (and owner) on one line, one status line, and the tick on the right. Notes,
    // materials, labels and the rest are on its details, a tap on the name away.
    const adhoc = j.kind === "adhoc";
    const once = j.kind === "once";
    const idle = j.status === "idle";
    const gone = once && j.status === "done"; // done once-off: shown for a week, then removed
    const dated = j.kind !== "recurring" && j.next_due; // BR-SKIP-06: a due date set on it
    let when;
    if (j.status === "in_progress") when = "";
    else if (gone) {
      const left = ONCE_KEEP_DAYS - (daysSince(j.last_done) ?? 0);
      when = `Done ${ago(daysSince(j.last_done))} · ${left <= 1 ? "goes tonight" : `goes in ${left} days`}`;
    } else if (doneToday(j)) when = `✓ ${whenText(j.last_done)}`;
    else if (dated) when = j.days_until_due <= SOON_DAYS ? dueOf(j) : `Due ${fmtDay(j.next_due)}`;
    else if (once) when = addedText(j.raised_days);
    else if (adhoc) when = idle ? "Not needed" : raisedText(j.raised_days);
    else if (j.in_season === false && j.days_until_due > SOON_DAYS) when = `Back in ${MONTHS[Number(j.season_starts.slice(5, 7)) - 1]}`; // BR-SEASON-03
    else when = j.days_until_due <= SOON_DAYS ? dueOf(j) : `Next ${fmtDay(j.next_due)}`;
    const bits = [j.timer_started ? `⏱ ${elapsed(j.timer_started)}` : "", when].filter(Boolean).map(esc);
    // A staged job's stage opens its checklist (BR-STAGE-11); the room comes last.
    if (j.stage_count && !gone) bits.push(`<button class="stage" data-action="stages" data-id="${esc(j.id)}" aria-label="Stages of ${esc(j.name)}">${esc(stageText(j))}</button>`);
    if (showRoom && j.room) bits.push(esc(j.room));
    const edge = gone || doneToday(j) ? "fin" : j.overdue ? "due overdue" : j.status;
    const tickLabel = j.stage_count ? `Tick off ${j.stage_name} for ${j.name}` : `Mark ${j.name} done`;
    const pick = this._picking();
    if (pick && j.session_id && j.session_id !== pick.id) bits.push(`In ${esc(j.session)}`);
    const right = pick
      ? (j.session_id === pick.id
        ? `<button class="tick on" data-action="list-remove" data-id="${esc(j.id)}" aria-label="Take ${esc(j.name)} out of ${esc(pick.name)}">✓</button>`
        : j.session_id || gone ? `<span class="tick in-other" title="${j.session_id ? `In ${esc(j.session)}` : "Done"}">·</span>`
        : `<button class="tick add" data-action="list-add" data-id="${esc(j.id)}" aria-label="Add ${esc(j.name)} to ${esc(pick.name)}">＋</button>`)
      : gone ? `<span class="tick on" title="Done">✓</span>`
      : idle ? `<button class="raise small" data-action="raise" data-id="${esc(j.id)}" aria-label="Raise ${esc(j.name)}: it needs doing">Raise</button>`
      : `<button class="tick" data-action="done" data-id="${esc(j.id)}" title="${j.stage_count ? esc(j.stage_name) : "Done"}" aria-label="${esc(tickLabel)}">✓</button>`;
    return `<div class="rt ${esc(edge)}" data-job="${esc(j.name)}">
      <div class="main" data-action="job-details" data-id="${esc(j.id)}" role="button" tabindex="0">
        <div class="name ${gone ? "done-name" : ""}">${this._tileName(j)}${this._initials(who(j))}</div>
        <div class="sub ${j.overdue ? "late" : ""}">${bits.join(" · ")}</div></div>
      ${extra}${right}</div>`;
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

  _me() {
    // The person signed in on this device, if any (a shared login has none).
    const uid = this._hass?.user?.id;
    const p = uid && Object.values(this._hass.states || {}).find((st) => st.entity_id.startsWith("person.") && st.attributes?.user_id === uid);
    return p ? p.entity_id : null;
  }

  _renderSuggest() {
    // BR-UI-17: one row for a hub, the next job to do: tap for its details, ↻ another,
    // ▶ start its timer, ✓ done.
    const root = this.shadowRoot;
    root.querySelector(".top").hidden = true;
    root.getElementById("search").hidden = true;
    const sessions = this._data.sessions || [];
    const list = suggestJobs(this._data.jobs, this._me(), sessions);
    const j = list.length ? list[(this._sgIndex || 0) % list.length] : null;
    let html;
    if (!j) html = `<div class="sg"><div class="sg-main"><div class="sg-name">Nothing to do. Nice.</div></div></div>`;
    else {
      const s = sessions.find((x) => x.jobs.some((e) => e.id === j.id && !e.done));
      const sub = [j.estimate_minutes ? estText(j.estimate_minutes) : "time unknown", s ? `📋 In ${s.name}` : j.status === "in_progress" ? stageText(j) : j.days_until_due != null ? dueOf(j) : j.kind === "once" ? addedText(j.raised_days) : raisedText(j.raised_days)];
      html = `<div class="sg">
        <div class="sg-main" data-action="job-details" data-id="${esc(j.id)}" role="button" tabindex="0">
          <div class="sg-name"><span class="sg-next">Next</span> ${esc(j.name)}${this._initials(who(j))}</div>
          <div class="sg-sub">${esc(sub.filter(Boolean).join(" · "))}</div></div>
        ${list.length > 1 ? `<button class="sg-b" data-action="suggest-next" title="Another" aria-label="Suggest another">↻</button>` : ""}
        <button class="sg-b" data-action="suggest-start" data-id="${esc(j.id)}" title="Start timer" aria-label="Start the timer on ${esc(j.name)}">▶</button>
        <button class="sg-b ok" data-action="done" data-id="${esc(j.id)}" title="${j.stage_count ? esc(j.stage_name) : "Done"}" aria-label="Done: ${esc(j.name)}">✓</button></div>`;
    }
    root.getElementById("body").innerHTML = html;
  }

  _has(feature) {
    // BR-FEAT-02: whether an optional feature is switched on.
    return (this._data?.features || []).some((f) => f.id === feature);
  }

  _feedbackSheet(pick) {
    // BR-FEAT-04: a note on a switched-on feature (or the switches) for the feedback list.
    const options = [...(this._data.features || []).map((f) => f.name), "Feature switches"];
    const chosen = pick || this._fbPick || options[0];
    this._fbPick = chosen;
    this._picker = null;
    this._detailFor = null;
    this._stagesFor = null;
    const note = this.shadowRoot.getElementById("f-feedback")?.value || "";
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>Feedback</h2>
      <div class="sub">How's it going? It's added to your feedback list, with the date and your name.</div>
      <div class="line pick-line">${options.map((o) =>
        `<button class="btn small ${o === chosen ? "primary" : ""}" data-action="feedback-pick" data-feature="${esc(o)}" aria-pressed="${o === chosen}">${esc(o)}</button>`).join("")}</div>
      <label for="f-feedback">Note</label>
      <textarea id="f-feedback" maxlength="500" placeholder="What works, what doesn't">${esc(note)}</textarea>
      <div class="row2"><button class="btn" data-action="close">Cancel</button>
        <button class="btn primary" data-action="feedback-save">Save</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _picking() {
    // The session being filled from the jobs list, while it's open (BR-UI-04).
    const s = this._listPick ? this._session(this._listPick) : null;
    if (!s) this._listPick = null;
    return s;
  }

  _sessionsBlock(show) {
    // Sticky sessions (a room's, open until ended) first, then the rest, oldest first.
    // show: "rooms" lists sticky ones only, "session" all, "all" all under a heading.
    let list = [...(this._data.sessions || [])].sort((a, b) => (b.sticky ? 1 : 0) - (a.sticky ? 1 : 0));
    if (show === "rooms") list = list.filter((s) => s.sticky);
    if (!list.length) {
      return show === "rooms"
        ? `<div class="empty">No room sessions. A room session stays open until you end it: a place to collect one room's jobs, like a bedroom makeover.</div>
          <div style="padding:0 8px"><button class="btn primary" data-action="new-session" data-sticky="1">＋ Start a room session</button></div>`
        : `<div class="empty">No sessions open. A session is a list of jobs to get through in one go, like "Saturday morning".</div>
          <div style="padding:0 8px"><button class="btn primary" data-action="new-session">＋ Start a session</button></div>`;
    }
    let html = show === "all" ? `<div class="ghead">Sessions<span class="count">${list.length}</span></div>` : "";
    for (const s of list) {
      const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
      const meta = s.sticky
        ? `📌 Stays open · started ${esc(ago(daysSince(s.started)))} · ${this._timeLine(s)}`
        : `Started ${esc(ago(daysSince(s.started)))}${s.started_by && this._person(s.started_by) ? ` by ${esc(this._person(s.started_by).name)}` : ""} · ${this._timeLine(s)}`;
      html += `<div class="room session" data-session="${esc(s.id)}">
        <h3 class="click" data-action="collapse" data-key="session:${esc(s.id)}" role="button" tabindex="0" aria-expanded="${!this._collapsed.has(`session:${s.id}`)}"><span class="chev-s">${this._collapsed.has(`session:${s.id}`) ? "▸" : "▾"}</span>${s.sticky ? "🏠" : "📋"} ${esc(s.name)}<span class="chip ${s.done && s.done === s.total ? "active" : ""}">${s.done}/${s.total}</span></h3>
        <div class="bar"><span style="width:${pct}%"></span></div>
        <div class="meta">${meta}</div>
        ${this._collapsed.has(`session:${s.id}`) ? "" : `
        ${s.jobs.length ? s.jobs.map((j) => `<div class="row">
            <button class="tick ${j.done ? "on" : ""}" data-action="session-tick" data-id="${esc(j.id)}" data-done="${j.done ? 1 : 0}" aria-label="${j.done ? "Untick" : "Tick off"} ${esc(j.name)}">✓</button>
            <div class="main" data-action="job-details" data-id="${esc(j.id)}">
              <div class="name ${j.done ? "done-name" : ""}">${esc(j.name)}${j.done ? this._initials(j.done_by) : this._initials(j.owner)}</div>
              <div class="sub">${[s.sticky ? "" : j.room, j.estimate_minutes ? estText(j.estimate_minutes) : "?", j.done && j.done_minutes ? `took ${durText(j.done_minutes)}` : ""].filter(Boolean).map(esc).join(" · ")}</div>
              ${j.done ? "" : matText(j)}
            </div>
            <button class="x" data-action="session-remove" data-id="${esc(j.id)}" title="Take out of this session" aria-label="Take ${esc(j.name)} out of ${esc(s.name)}">✕</button>
          </div>`).join("") : `<div class="empty">Nothing in it yet. ${s.sticky ? "Type a task below, or add jobs." : "Add some jobs."}</div>`}
        ${s.sticky ? `<div class="add"><input id="task-name" placeholder="Add a task for the ${esc(s.room || s.name)}…" autocomplete="off" enterkeyhint="done" data-enter="sticky-add" data-id="${esc(s.id)}">
          <button class="btn" data-action="sticky-add" data-id="${esc(s.id)}">Add</button></div>` : ""}
        <div class="actions">
          <button class="btn" data-action="session-pick" data-id="${esc(s.id)}">＋ Add jobs</button>
          <button class="btn" data-action="list-pick" data-id="${esc(s.id)}">Add from the list</button>
          <button class="btn" data-action="session-edit" data-id="${esc(s.id)}">Rename</button>
          <button class="btn ${s.total && s.done === s.total ? "primary" : ""}" data-action="session-end" data-id="${esc(s.id)}" ${s.sticky ? 'data-confirm="1"' : ""}>End session</button>
        </div>`}</div>`;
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

  _sessionSheet(s, sticky = false) {
    // New session (s null) or rename / change the time of an open one. A new one can
    // stick to a room (BR-SES-12): it stays open until ended, one per room.
    this._picker = null;
    this._stagesFor = null;
    this._detailFor = null;
    const taken = new Set((this._data.sessions || []).filter((x) => x.sticky).map((x) => x.area_id));
    const rooms = this._data.areas.filter((a) => !taken.has(a.area_id))
      .map((a) => `<option value="${esc(a.area_id)}">${esc(a.name)}</option>`).join("");
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${s ? "Change session" : sticky ? "New room session" : "New session"}</h2>
      <div class="sub">${s ? "" : "Name it, say how long you've got, then pick the jobs."}</div>
      ${s ? "" : `<label for="s-room">Stick to a room</label>
      <select id="s-room"><option value="" ${sticky ? "" : "selected"}>No: ends when you're done</option>${rooms}</select>`}
      <label for="s-name">Name</label>
      <input id="s-name" maxlength="60" value="${esc(s?.name || "")}" placeholder="${s ? "" : "e.g. Saturday morning (blank: today's date, or the room's name)"}" data-enter="session-save" data-id="${esc(s?.id || "")}">
      ${this._timeField(s ? s.available_minutes : null)}
      <div class="row2"><button class="btn" data-action="close">Cancel</button>
        <button class="btn primary" data-action="session-save" data-id="${esc(s?.id || "")}">${s ? "Save" : "Start and pick jobs"}</button></div>`;
    this._wireTime();
    this.shadowRoot.getElementById("sheet").hidden = false;
    if (sticky) {
      const box = this.shadowRoot.getElementById("s-room");
      if (box.options.length > 1) box.selectedIndex = 1;
      box.focus();
    } else this.shadowRoot.getElementById("s-name").focus();
  }

  _pickerSheet(sessionId) {
    // BR-SES-02: pick jobs by room, in the order: due, needed, soon, idle, the rest.
    const s = this._session(sessionId);
    if (!s) return this._closeSheet();
    this._picker = sessionId;
    this._stagesFor = null;
    this._detailFor = null;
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
        const status = j.kind === "recurring" ? (j.status === "done" ? `Next ${fmtDay(j.next_due)}` : dueOf(j))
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

  // ------------------------------------------------------------- actions

  _onClick(e) {
    const el = e.target.closest("[data-action]");
    if (el) this._action(el.dataset.action, el);
  }

  async _action(action, el) {
    const id = el.dataset.id;
    const v = (sel) => this.shadowRoot.querySelector(sel)?.value?.trim() ?? "";
    switch (action) {
      case "label-filter":
        this._filter = { ...this._filter, label: this._filter.label === el.dataset.label ? undefined : el.dataset.label };
        this._saveFilter();
        return this._render();
      case "view":
        this._view = el.dataset.view === "due" ? "due" : "rooms";
        try {
          localStorage.setItem(VIEW_KEY, this._view);
        } catch (_e) {
          // private mode or storage blocked: the choice just isn't remembered
        }
        return this._render();
      case "done":
        return this._tick(id);
      case "finish": {
        // The whole job, whatever stage it's on (BR-STAGE-05).
        const job = this._data.jobs.find((j) => j.id === id);
        const r = await this._call("complete_job", { job: id });
        if (r) this._doneToast(job?.name, r);
        return;
      }
      case "undo-done": {
        // BR-UNDO-04: put back the last Done.
        const r = await this._call("undo_done", { job: id });
        if (r) {
          this._toast(`${r.name} isn't done after all`);
          if (this._detailFor === id) this._detailSheet(id);
        }
        return;
      }
      case "timer-start":
        if (await this._call("start_timer", { job: id })) this._toast("Timer started");
        return;
      case "timer-stop": {
        const r = await this._call("stop_timer", { job: id });
        const row = r?.durations?.[r.durations.length - 1];
        if (r) this._toast(row ? `Recorded ${durText(row.minutes)}` : "Stopped");
        return;
      }
      case "timer-cancel":
        if (await this._call("cancel_timer", { job: id })) this._toast("Timer cancelled");
        return;
      case "use-measured": {
        const box = this.shadowRoot.getElementById("f-est");
        if (box) box.value = el.dataset.minutes;
        return;
      }
      case "stages":
        return this._stageSheet(id);
      case "stage-toggle": {
        // BR-STAGE-11: tick up to this stage, or untick it (and any after it).
        const job = this._data.jobs.find((j) => j.id === id);
        const stage = Number(el.dataset.stage);
        if (el.dataset.on === "1") {
          if (await this._call("untick_stage", { job: id, stage })) this._toast(`Unticked ${job?.stages?.[stage - 1] || "stage"}`);
          return;
        }
        const r = await this._call("complete_stage", { job: id, stage });
        if (r && r.stage_number === 1 && !r.stage_ticks?.length) this._doneToast(job?.name, r);
        return;
      }
      case "raise":
        return this._raise(id);
      case "new-job":
        return this._jobSheet(null);
      case "job-details":
        return this._detailSheet(id);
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
        return this._sessionSheet(null, el.dataset.sticky === "1" || this._config?.show === "rooms");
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
        const room = v("#s-room");
        const r = await this._call("start_session", {
          ...(name ? { name } : {}), ...(minutes ? { available_minutes: minutes } : {}), ...(room ? { sticky: true, room } : {}),
        });
        if (r && room) return this._closeSheet(); // a room session fills over time: no picker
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
        // Nothing is lost, unticked jobs just go back to the list (BR-SES-07), but a room
        // session has been open a while, so ending it takes a second tap.
        if (el.dataset.confirm && !el.dataset.sure) {
          el.dataset.sure = "1";
          el.textContent = "Tap again to end";
          return;
        }
        const r = await this._call("end_session", { session: id });
        if (r) this._toast(`${r.name} ended · ${r.done.length} done${r.not_done.length ? ` · ${r.not_done.length} back on the list` : ""}`);
        return;
      }
      case "sticky-add": {
        // BR-SES-16: a name typed into a room session; a new one becomes a once-off job.
        const input = el.id === "task-name" ? el : el.parentElement?.querySelector("#task-name");
        const name = input?.value?.trim();
        if (!name) return;
        input.value = ""; // clear first: the live update redraws the box while we wait
        const r = await this._call("add_to_session", { job: [name], session: id });
        if (!r) {
          const box = this.shadowRoot.querySelector("#body #task-name");
          if (box && !box.value) box.value = name; // failed: give the text back
        }
        this.shadowRoot.querySelector("#body #task-name")?.focus();
        return;
      }
      case "filter":
        this._filter = { ...this._filter, [el.dataset.key]: el.value || undefined };
        this._saveFilter();
        return this._render();
      case "collapse": {
        const key = el.dataset.key;
        if (this._collapsed.has(key)) this._collapsed.delete(key);
        else this._collapsed.add(key);
        this._saveCollapsed();
        return this._render();
      }
      case "fresh-start": {
        const r = await this._call("fresh_start");
        if (r) this._toast(`Spread ${r.moved} ${r.moved === 1 ? "job" : "jobs"} across their first interval`);
        return;
      }
      case "collapse-all": {
        // Fold or unfold every section of the jobs list as it's shown now.
        const keys = [...this.shadowRoot.querySelectorAll("#body .ghead[data-action=collapse]")].map((h) => h.dataset.key);
        const fold = keys.some((k) => !this._collapsed.has(k));
        for (const k of keys) fold ? this._collapsed.add(k) : this._collapsed.delete(k);
        this._saveCollapsed();
        return this._render();
      }
      case "filter-toggle":
        this._showFilter = !this._showFilter;
        return this._render();
      case "filter-clear":
        this._filter = { show: "all" };
        this._saveFilter();
        return this._render();
      case "suggest-next":
        this._sgIndex = (this._sgIndex || 0) + 1;
        return this._render();
      case "suggest-start":
        if (await this._call("start_timer", { job: id })) {
          this._toast("Timer started");
          this._detailSheet(id);
        }
        return;
      case "due-sheet":
        return this._dueSheet(id);
      case "due-set": {
        const r = await this._call("set_due_date", { job: id, date: v("#f-due") });
        if (r) {
          this._toast(`${r.name} due ${fmtDay(r.next_due)}`);
          this._detailSheet(id);
        }
        return;
      }
      case "feedback":
        this._fbPick = null;
        return this._feedbackSheet();
      case "feedback-pick":
        return this._feedbackSheet(el.dataset.feature);
      case "feedback-save": {
        const note = v("#f-feedback").trim();
        if (!note) return this._toast("Write a note first");
        if (await this._call("add_feedback", { feature: this._fbPick, note })) {
          this._closeSheet();
          this._toast("Thanks, noted");
        }
        return;
      }
      case "due-clear": {
        const r = await this._call("set_due_date", { job: id });
        if (r) {
          this._toast(r.next_due ? `${r.name} back to its schedule · next ${fmtDay(r.next_due)}` : `${r.name} has no due date`);
          this._detailSheet(id);
        }
        return;
      }
      case "assign": {
        const job = this._data.jobs.find((j) => j.id === id);
        const person = job?.assignee === el.dataset.person ? null : el.dataset.person;
        if (await this._call("assign_job", person ? { job: id, person } : { job: id })) {
          this._toast(person ? `${this._person(person)?.name || "They"}'ll do ${job?.name || "it"} next time` : `${job?.name || "Job"}: back to ${job?.owner ? this._person(job.owner)?.name || "its owner" : "anyone"}`);
        }
        return;
      }
      case "add-to-session": {
        const s = this._session(el.dataset.session);
        if (await this._call("add_to_session", { job: [id], session: el.dataset.session })) this._toast(`Added to ${s?.name || "the session"}`);
        return;
      }
      case "list-pick":
        this._listPick = id;
        this._render();
        return this.shadowRoot.getElementById("body")?.scrollIntoView?.({ block: "start" });
      case "list-pick-done":
        this._listPick = null;
        return this._render();
      case "list-add":
        if (this._picking()) await this._call("add_to_session", { job: [id], session: this._listPick });
        return;
      case "list-remove":
        await this._call("remove_from_session", { job: id });
        return;
      case "skip":
      case "snooze": {
        const job = this._data.jobs.find((j) => j.id === id);
        const r = await this._call(action === "skip" ? "skip_job" : "snooze_job", { job: id });
        if (r) {
          if (!this._detailFor) this._closeSheet(); // on the details, stay and show the new date
          this._toast(`${action === "skip" ? "Skipped" : "Snoozed"} ${job?.name || "job"} · next ${fmtDay(r.next_due)}`);
        }
        return;
      }
      default:
        return;
    }
  }

  _statusLine(job) {
    if (job.status === "in_progress") return `In progress · started ${whenText(job.round_started)}`;
    if (job.kind === "adhoc") return job.status === "needed" ? raisedText(job.raised_days) : "Not needed right now";
    if (job.kind === "once") return job.status === "done" ? "Done · goes a week after" : addedText(job.raised_days);
    return dueOf(job);
  }

  _statusChip(job) {
    // BR-UI-07: the header's status chip: [class, text].
    if (job.status === "in_progress") return ["", job.stage_held ? job.stage_hold_reason || "On hold" : "In progress"];
    // An ad hoc or once-off job with a due date set reads like a recurring one once due or coming up.
    if (job.status === "needed") return ["", job.kind === "adhoc" ? "Needed" : "To do"];
    if (job.status === "idle") return ["idle", "Not needed"];
    if (job.kind === "once" && job.status === "done") return ["done", "Done"];
    const d = job.days_until_due;
    if (d < 0 && job.overdue) return ["late", d === -1 ? "1 day overdue" : `${-d} days overdue`];
    if (d < 0) return ["due", "Due now"];
    if (d === 0) return ["due", "Due today"];
    if (job.status === "soon") return ["soon", d === 1 ? "Due tomorrow" : `Due in ${d} days`];
    return ["done", "Up to date"]; // done for now: the next due date is in the facts
  }

  _icon(mdi, emoji) {
    // HA's own icons when the card runs in HA; an emoji anywhere else.
    return customElements.get("ha-icon") ? `<ha-icon icon="${esc(mdi)}"></ha-icon>` : emoji;
  }

  _labelChip(id, pick = null) {
    // pick: null for a plain chip; true or false for a toggle in the editor (BR-LABEL-05).
    const l = this._data.all_labels?.find((x) => x.label_id === id) || this._data.labels?.find((x) => x.label_id === id) || { name: id };
    const c = l.color ? (/^(#|rgb|hsl)/.test(l.color) ? l.color : `var(--${l.color}-color, var(--primary-color))`) : "";
    const inner = `${l.icon && customElements.get("ha-icon") ? `<ha-icon icon="${esc(l.icon)}"></ha-icon>` : ""}${esc(l.name)}`;
    const style = c ? ` style="--c:${esc(c)}"` : "";
    if (pick === null) return `<span class="lchip"${style}>${inner}</span>`;
    return `<button type="button" class="lchip lpick ${pick ? "on" : ""}"${style} data-label="${esc(id)}" aria-pressed="${pick}">${pick ? "✓ " : ""}${inner}</button>`;
  }

  _labelOptions(job) {
    // Every label in HA (by name), with the job's own first in case HA no longer lists one.
    const known = this._data.all_labels || this._data.labels || [];
    const all = known.map((l) => l.label_id);
    // BR-UI-15: the Routine label is always offered; picking it makes the label if HA has none.
    const routine = known.find((l) => (l.name || "").toLowerCase() === "routine")?.label_id || "Routine";
    return [...new Set([...(job?.labels || []), routine, ...all])];
  }

  _detailActions(job) {
    // The job's own actions, on its details (display mode still: each is one clear tap).
    const id = esc(job.id);
    const gone = job.kind === "once" && job.status === "done";
    const idle = job.status === "idle";
    const t = job.timer_started;
    const timer = !t ? `<button class="btn" data-action="timer-start" data-id="${id}">▶ Start timer</button>`
      : job.timer_stale ? `<div class="timer stale"><span class="t">⏱ Over 12 h: it won't be recorded</span>
          <button class="btn small" data-action="timer-cancel" data-id="${id}">Cancel timer</button></div>`
      : `<div class="timer"><span class="t">⏱ ${esc(elapsed(t))}${job.timer_by && this._person(job.timer_by) ? ` · ${esc(this._person(job.timer_by).name)}` : ""}</span>
          <button class="btn small" data-action="timer-stop" data-id="${id}" title="Record the time without marking it done">Stop</button>
          <button class="btn small" data-action="timer-cancel" data-id="${id}" title="Throw the time away">Cancel</button></div>`;
    // BR-UI-08: Mark done (or the current stage) is the green button bottom right of
    // the sheet (_detailDone); Finish whole job stays up here.
    const done = gone || !job.stage_count ? ""
      : `<div class="line"><button class="btn" data-action="finish" data-id="${id}">Finish whole job</button></div>`;
    const more = [
      idle ? `<button class="btn" data-action="raise" data-id="${id}">Raise: it needs doing</button>` : "",
      job.kind === "recurring" ? `<button class="btn" data-action="skip" data-id="${id}" title="Move it one interval on without doing it">Skip this time</button>
        <button class="btn" data-action="snooze" data-id="${id}" title="Push this due date out 3 days">Snooze 3 days</button>` : "",
    ].join("");
    // BR-SKIP-06: a due date on any job. BR-JOB-11: who's doing it next time.
    // BR-UI-04: put it in an open session, or take it out.
    const people = this._data.people || [];
    const next = gone || !people.length ? "" : `<div class="line pick-line"><span class="lbl">Next time</span>${people.map((p) =>
      `<button class="btn small ${job.assignee === p.entity_id ? "primary" : ""}" data-action="assign" data-id="${id}" data-person="${esc(p.entity_id)}" aria-pressed="${job.assignee === p.entity_id}">${esc(p.name)}</button>`).join("")}</div>`;
    const open = (this._data.sessions || []);
    const sess = gone ? ""
      : job.session_id ? `<div class="line"><button class="btn" data-action="session-remove" data-id="${id}">Take out of ${esc(job.session)}</button></div>`
      : open.length ? `<div class="line pick-line"><span class="lbl">Add to</span>${open.map((s) =>
        `<button class="btn small" data-action="add-to-session" data-id="${id}" data-session="${esc(s.id)}">＋ ${esc(s.name)}</button>`).join("")}</div>` : "";
    const due = gone ? "" : `<button class="btn" data-action="due-sheet" data-id="${id}">📅 Set due date</button>`;
    // BR-UNDO-04: while the last Done can be undone.
    const undo = job.can_undo ? `<div class="line"><button class="btn" data-action="undo-done" data-id="${id}">↩ Undo done</button></div>` : "";
    return `<div class="acts">${gone ? "" : timer}${done}${undo}${more.trim() || due ? `<div class="line">${more}${due}</div>` : ""}${next}${sess}</div>`;
  }

  _detailDone(job) {
    if (job.kind === "once" && job.status === "done") return "";
    const t = job.timer_started;
    const text = job.stage_count ? `✓ ${job.stage_name}${job.stage_number === job.stage_count ? " · done" : ""}`
      : `✓ Mark done${t && !job.timer_stale ? ` · ${elapsed(t)}` : ""}`;
    const title = job.stage_count && job.stage_number === job.stage_count ? "Tick the last stage: the job's done" : "Mark it done";
    return `<button class="btn ok" data-action="done" data-id="${esc(job.id)}" title="${esc(title)}">${esc(text)}</button>`;
  }

  _detailSheet(id) {
    // BR-UI-06/07: a job's details, read-only. Nothing here changes it apart from the
    // stage list, which opens the checklist; Edit turns the sheet into the editor.
    const job = this._data.jobs.find((j) => j.id === id);
    if (!job) return this._closeSheet();
    this._picker = null;
    this._stagesFor = null;
    this._detailFor = id;
    const person = (pid) => this._person(pid)?.name || "";
    const [chipCls, chipText] = this._statusChip(job);
    const sched = job.kind === "recurring"
      ? [job.schedule_text || everyText(job.every_days), seasonText(job), job.lead_days != null ? `heads-up ${plural(job.lead_days, "day")} before` : ""]
      : [KIND_LABEL[job.kind], job.kind === "adhoc" && job.status === "needed" ? raisedText(job.raised_days) : job.kind === "once" && job.status !== "done" ? addedText(job.raised_days) : ""];
    if (job.status === "in_progress") sched.push(`started ${whenText(job.round_started)}`);
    const fact = (mdi, emoji, k, v) => `<div class="fact"><span class="ic">${this._icon(mdi, emoji)}</span>
      <div style="min-width:0"><div class="k">${k}</div><div class="v">${v}</div></div></div>`;
    const facts = [
      job.next_due
        ? fact("mdi:calendar-clock", "📅", job.kind === "recurring" ? "Next due" : "Due by",
          `${esc(fmtDay(job.next_due))}${job.kind === "recurring" && job.due_override ? " <small>(set)</small>" : ""}`) : "",
      fact("mdi:history", "🕘", "Last done", job.last_done
        ? `${esc(fmtDay(job.last_done.slice(0, 10)))}${job.last_done_by && person(job.last_done_by) ? ` <small>by ${esc(person(job.last_done_by))}</small>` : ""}` : "Never"),
      job.action ? fact((ACTIONS[job.action] || [])[0] || "mdi:checkbox-marked-outline", (ACTIONS[job.action] || [])[1] || "✔️", "Action",
        `${esc(job.action)}${job.object ? ` <small>· ${esc(job.object)}</small>` : ""}`) : "",
      fact("mdi:door", "🚪", "Room", esc(job.room || "Any room")),
      fact("mdi:account", "👤", "Usually done by", esc(job.owner ? person(job.owner) || job.owner : "Anyone")),
      job.assignee ? fact("mdi:account-arrow-right", "👉", "Next time", esc(person(job.assignee) || job.assignee)) : "",
      job.estimate_minutes || job.measured_minutes ? fact("mdi:timer-outline", "⏱️", "Estimate",
        `${job.estimate_minutes ? esc(estText(job.estimate_minutes)) : "None"}${job.measured_minutes ? ` <small>· measured ${esc(durText(job.measured_minutes))}</small>` : ""}`) : "",
      job.session ? fact("mdi:playlist-check", "📋", "Session", esc(job.session)) : "",
    ].join("");
    let stages = "";
    if (job.stage_count) {
      const ticks = new Map((job.stage_ticks || []).map((t) => [t.stage, t]));
      const pct = Math.round((ticks.size / job.stage_count) * 100);
      stages = `<div class="sect"><div class="sect-h">Stages<span class="count">${ticks.size} of ${job.stage_count} done</span></div>
        <div class="bar"><span style="width:${pct}%"></span></div>
        <div class="stage-list" data-action="stages" data-id="${esc(job.id)}" role="button" tabindex="0" title="Open the stage checklist">
        ${job.stages.map((n, i) => {
          const t = ticks.get(i);
          const cur = !t && i === job.stage_number - 1;
          const right = t ? whenText(t.at) : cur && waiting(job) ? readyText(job) : job.stage_waits?.[i] ? waitText(job.stage_waits[i]) : cur ? "next" : "";
          return `<div class="st ${t ? "ticked" : ""} ${cur ? "cur" : ""}"><span class="mk">${t ? "✓" : i + 1}</span><span class="nm">${esc(n)}</span><span class="when">${esc(right)}</span></div>`;
        }).join("")}</div></div>`;
    }
    const labels = job.labels?.length
      ? `<div class="sect"><div class="sect-h">Labels</div><div class="chips">${job.labels.map((l) => this._labelChip(l)).join("")}</div></div>` : "";
    const mats = job.materials?.length
      ? `<div class="sect"><div class="sect-h">Materials</div><ul class="mats">${job.materials.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>` : "";
    const notes = job.note ? `<div class="sect"><div class="sect-h">Notes</div><div class="notes">${esc(job.note)}</div></div>` : "";
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <div class="det-head"><h2>${esc(job.name)}${this._initials(who(job))}</h2><span class="schip ${chipCls}">${esc(chipText)}</span></div>
      <div class="det-sched">${esc(sched.filter(Boolean).join(" · "))}</div>
      <div class="facts">${facts}</div>
      ${this._detailActions(job)}
      ${stages}${labels}${mats}${notes}
      <div class="row2"><button class="btn" data-action="close">Close</button>
        <button class="btn" data-action="edit-job" data-id="${esc(job.id)}">Edit</button>${this._detailDone(job)}</div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _dueSheet(id) {
    // BR-SKIP-06: due on a date until it's next done. Its own sheet, so a live update
    // can't redraw the date box while it's being picked.
    const job = this._data.jobs.find((j) => j.id === id);
    if (!job) return this._closeSheet();
    this._picker = null;
    this._detailFor = null;
    this._stagesFor = null;
    const today = todayIso();
    const value = job.next_due && job.next_due >= today ? job.next_due : today;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${esc(job.name)}</h2>
      <div class="sub">Due on this date, whatever its schedule says. Once it's done it goes back to ${job.kind === "recurring" ? "its schedule" : "having no due date"}.</div>
      <label for="f-due">Due date</label>
      <input type="date" id="f-due" min="${today}" value="${esc(value)}">
      <div class="row2"><button class="btn" data-action="job-details" data-id="${esc(id)}">Cancel</button>
        ${job.due_override ? `<button class="btn" data-action="due-clear" data-id="${esc(id)}">${job.kind === "recurring" ? "Back to schedule" : "No due date"}</button>` : ""}
        <button class="btn primary" data-action="due-set" data-id="${esc(id)}">Set</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _stageSheet(id) {
    // BR-STAGE-11: every stage with who ticked it and when. Tapping an unticked one
    // ticks it and those before it; tapping a ticked one steps back to it. Straight
    // after the job finished, its round shows here so it can be reopened.
    const job = this._data.jobs.find((j) => j.id === id);
    if (!job || !job.stage_count) return this._closeSheet();
    this._picker = null;
    this._detailFor = null;
    this._stagesFor = id;
    const ticks = job.stage_ticks?.length ? job.stage_ticks : job.finished_ticks || [];
    const byStage = new Map(ticks.map((t) => [t.stage, t]));
    const head = job.status === "in_progress" ? `In progress · started ${whenText(job.round_started)}`
      : job.finished_ticks?.length ? `Finished ${whenText(job.last_done)} · untick a stage to reopen it`
      : "Not started · tap a stage to tick it (and the ones before it)";
    const rows = job.stages.map((name, i) => {
      const t = byStage.get(i);
      const current = !t && i === job.stage_number - 1 && job.status === "in_progress";
      const who = t?.by && this._person(t.by) ? `${this._person(t.by).name} · ` : "";
      const right = t ? `${who}${whenText(t.at)}`
        : current && waiting(job) ? readyText(job)
        : current ? "next" : job.stage_waits?.[i] ? `${waitText(job.stage_waits[i])} after ${job.stages[i - 1]}` : "";
      return `<div class="li click stg" data-action="stage-toggle" data-id="${esc(id)}" data-stage="${i + 1}" data-on="${t ? 1 : 0}"
          role="checkbox" aria-checked="${!!t}" tabindex="0">
        <span class="box ${t ? "on" : ""}">${t ? "✓" : ""}</span><span>${esc(name)}</span><span class="when">${esc(right)}</span></div>`;
    }).join("");
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${esc(job.name)}</h2>
      <div class="sub">${esc(head)}</div>
      ${rows}
      <div class="row2"><button class="btn" data-action="job-details" data-id="${esc(id)}">Details</button>
        <button class="btn primary" data-action="close">Done</button></div>`;
    this.shadowRoot.getElementById("sheet").hidden = false;
  }

  _jobSheet(job) {
    this._stagesFor = null;
    this._detailFor = null;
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
    const status = job ? this._statusLine(job) : "";
    this._picker = null;
    this.shadowRoot.getElementById("dlg").innerHTML = `
      <h2>${job ? "Edit job" : "New job"}</h2>
      ${job ? `<div class="sub">${esc(status)}${job.last_done ? ` · last done ${esc(fmtDay(job.last_done.slice(0, 10)))}${job.last_done_by && this._person(job.last_done_by) ? ` by ${esc(this._person(job.last_done_by).name)}` : ""}` : " · never done"}</div>` : `<div class="sub" id="f-help">${help[kind]}</div>`}
      <label for="f-name">Job</label>
      <input id="f-name" value="${esc(job?.name || "")}" placeholder="e.g. Change the sheets" data-enter="save-job" data-id="${esc(job?.id || "")}">
      <div class="pair">
        <div><label for="f-action">Action</label>
          <select id="f-action"><option value="">None</option>${Object.keys(ACTIONS).map((a) => `<option ${job?.action === a ? "selected" : ""}>${esc(a)}</option>`).join("")}</select></div>
        <div style="flex:2"><label for="f-object">Object (short name on tiles)</label>
          <input id="f-object" maxlength="60" placeholder="e.g. Oven" value="${esc(job?.object || "")}"></div>
      </div>
      <label>Kind</label>
      <div class="seg" id="f-kind" role="group" aria-label="Kind">
        <button type="button" data-kind="recurring" class="${kind === "recurring" ? "on" : ""}" aria-pressed="${kind === "recurring"}">Recurring</button>
        <button type="button" data-kind="adhoc" class="${kind === "adhoc" ? "on" : ""}" aria-pressed="${kind === "adhoc"}">Ad hoc</button>
        <button type="button" data-kind="once" class="${kind === "once" ? "on" : ""}" aria-pressed="${kind === "once"}">Once-off</button></div>
      ${this._scheduleFields(job, kind)}
      <div class="pair" id="f-often"${kind !== "recurring" ? " hidden" : ""}>
        <div><label for="f-every">How often</label>
          <select id="f-every">${presets.map(([n, l]) => `<option value="${n}" ${n === every ? "selected" : ""}>${l}</option>`).join("")}
            ${presets.some(([n]) => n === every) ? "" : `<option value="${every}" selected>${esc(everyText(every))}</option>`}
            <option value="custom">Other…</option></select></div>
        <div><label for="f-days">Days</label><input id="f-days" type="number" min="1" max="3650" value="${every}" inputmode="numeric"></div>
        <div><label for="f-lead">Heads-up days</label><input id="f-lead" type="number" min="0" max="60" inputmode="numeric" placeholder="Off" value="${esc(job?.lead_days ?? "")}"></div>
      </div>
      ${job ? "" : `<label class="check" id="f-raised-wrap"${kind === "adhoc" ? "" : " hidden"}><input type="checkbox" id="f-raised" checked> Needs doing now</label>`}
      <label for="f-est">Estimate (minutes)</label>
      <input id="f-est" type="number" min="1" max="1440" inputmode="numeric" placeholder="Optional, e.g. 20" value="${esc(job?.estimate_minutes ?? "")}">
      ${job?.measured_minutes ? `<button type="button" class="linkbtn" data-action="use-measured" data-minutes="${job.measured_minutes}">Use measured time (${esc(durText(job.measured_minutes))})</button>` : ""}
      <label for="f-room">Room</label>
      <select id="f-room"><option value="">No particular room</option>${areas}</select>
      <label for="f-owner">Usually done by</label>
      <select id="f-owner"><option value="">Anyone</option>${people}</select>
      <label for="f-mat">Materials (comma between each)</label>
      <input id="f-mat" maxlength="600" placeholder="Optional, e.g. Bin bags, Spray" value="${esc((job?.materials || []).join(", "))}">
      <label for="f-stages">Stages (one per line, in order; end one with +1d or +8h if it has to wait after the one before)</label>
      <textarea id="f-stages" placeholder="Optional, e.g.&#10;Fill&#10;Put on&#10;Empty +8h">${esc(stageLines(job).join("\n"))}</textarea>
      <label>Labels <span class="hint">(Routine makes it a routine)</span></label>
      <div class="chips" id="f-labels" role="group" aria-label="Labels">${this._labelOptions(job).map((l) => this._labelChip(l, (job?.labels || []).includes(l))).join("")}</div>
      <input id="f-newlabel" maxlength="100" placeholder="Add a new label, e.g. Cleaner" aria-label="New label">
      <label for="f-note">Notes</label>
      <textarea id="f-note" maxlength="500" placeholder="e.g. which product to use, where things go">${esc(job?.note || "")}</textarea>
      <div class="row2">
        ${job ? `<button class="btn danger" data-action="delete-job" data-id="${esc(job.id)}">Delete</button>
          <button class="btn" data-action="job-details" data-id="${esc(job.id)}">Cancel</button>` : `<button class="btn" data-action="close">Cancel</button>`}
        <button class="btn primary" data-action="save-job" data-id="${esc(job?.id || "")}">${job ? "Save" : "Add job"}</button>
      </div>`;
    // BR-LABEL-05: tap a label to put it on or take it off.
    this.shadowRoot.getElementById("f-labels").addEventListener("click", (e) => {
      const b = e.target.closest(".lpick");
      if (!b) return;
      const on = !b.classList.contains("on");
      b.outerHTML = this._labelChip(b.dataset.label, on);
    });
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
      for (const x of ["f-sched", "f-season"]) {
        const box = this.shadowRoot.getElementById(x);
        if (box) box.hidden = b.dataset.kind !== "recurring";
      }
      const raised = this.shadowRoot.getElementById("f-raised-wrap");
      if (raised) raised.hidden = !adhoc;
      const helpEl = this.shadowRoot.getElementById("f-help");
      if (helpEl) helpEl.textContent = help[b.dataset.kind];
    });
    this._wireScheduleFields();
    this.shadowRoot.getElementById("sheet").hidden = false;
    if (!job) this.shadowRoot.getElementById("f-name").focus();
  }

  _scheduleFields(job, kind) {
    // BR-SCHED-02 and BR-SEASON-01: only while their switches are on, for recurring jobs.
    const hide = kind !== "recurring" ? " hidden" : "";
    let html = "";
    if (this._has("fixed_schedule")) {
      const r = parseRule(job?.schedule_rule);
      const opt = (v, l, cur) => `<option value="${v}" ${String(v) === String(cur) ? "selected" : ""}>${l}</option>`;
      html += `<div id="f-sched"${hide}>
        <label for="f-rule">Repeats</label>
        <select id="f-rule">${opt("every", "Every so many days after it's done", r.type)}${opt("weekly", "On set days of the week", r.type)}
          ${opt("monthday", "On a date each month", r.type)}${opt("nthday", "On a weekday each month", r.type)}</select>
        <div id="f-weekly" class="pick-line"${r.type === "weekly" ? "" : " hidden"}>
          <div class="chips" id="f-days-of-week">${WEEKDAYS.map((d, i) => `<button type="button" class="btn small wd ${(r.days || []).includes(d) ? "primary" : ""}" data-day="${d}" aria-pressed="${(r.days || []).includes(d)}">${DAY_NAMES[i]}</button>`).join("")}</div>
          <select id="f-weeks" aria-label="How many weeks">${[1, 2, 3, 4].map((n) => opt(n, n === 1 ? "Every week" : `Every ${n} weeks`, r.interval || 1)).join("")}</select></div>
        <div id="f-monthday"${r.type === "monthday" ? "" : " hidden"}><select id="f-mday" aria-label="Day of the month">${Array.from({ length: 28 }, (_, i) => opt(i + 1, `On the ${ordinal(i + 1)}`, r.monthday || 1)).join("")}${opt(-1, "On the last day", r.monthday)}</select></div>
        <div id="f-nthday" class="pair"${r.type === "nthday" ? "" : " hidden"}>
          <select id="f-nth" aria-label="Which week">${[[1, "First"], [2, "Second"], [3, "Third"], [4, "Fourth"], [-1, "Last"]].map(([n, l]) => opt(n, l, r.nth || 1)).join("")}</select>
          <select id="f-wday" aria-label="Weekday">${WEEKDAYS.map((d, i) => opt(d, DAY_NAMES[i], r.day || "SA")).join("")}</select></div>
      </div>`;
    }
    if (this._has("seasons")) {
      const on = new Set(job?.active_months || []);
      html += `<div id="f-season"${hide}><label>In season <span class="hint">(none picked: all year)</span></label>
        <div class="chips" id="f-months">${MONTHS.map((m, i) => `<button type="button" class="btn small mo ${on.has(i + 1) ? "primary" : ""}" data-month="${i + 1}" aria-pressed="${on.has(i + 1)}">${m}</button>`).join("")}</div></div>`;
    }
    return html;
  }

  _wireScheduleFields() {
    const root = this.shadowRoot;
    const toggle = (b) => {
      const on = !b.classList.contains("primary");
      b.classList.toggle("primary", on);
      b.setAttribute("aria-pressed", String(on));
    };
    for (const id of ["f-days-of-week", "f-months"]) {
      root.getElementById(id)?.addEventListener("click", (e) => {
        const b = e.target.closest("button");
        if (b) toggle(b);
      });
    }
    const rule = root.getElementById("f-rule");
    if (!rule) return;
    const show = () => {
      for (const t of ["weekly", "monthday", "nthday"]) root.getElementById(`f-${t}`).hidden = rule.value !== t;
      // Every so many days: How often and Days; a fixed schedule sets how often itself.
      for (const id of ["f-every", "f-days"]) root.getElementById(id).parentElement.hidden = rule.value !== "every";
    };
    rule.addEventListener("change", show);
    show();
  }

  _scheduleValues() {
    // What the editor's schedule and season fields say, for update_job / add_job.
    const root = this.shadowRoot;
    const out = {};
    const rule = root.getElementById("f-rule");
    if (rule) {
      const r = { type: rule.value };
      if (r.type === "weekly") {
        r.days = [...root.querySelectorAll("#f-days-of-week .wd.primary")].map((b) => b.dataset.day);
        r.interval = Number(root.getElementById("f-weeks").value);
        if (!r.days.length) return { error: "Pick at least one day of the week" };
      }
      if (r.type === "monthday") r.monthday = Number(root.getElementById("f-mday").value);
      if (r.type === "nthday") Object.assign(r, { nth: Number(root.getElementById("f-nth").value), day: root.getElementById("f-wday").value });
      out.schedule_rule = ruleString(r);
    }
    if (root.getElementById("f-months")) {
      out.active_months = [...root.querySelectorAll("#f-months .mo.primary")].map((b) => Number(b.dataset.month));
    }
    return out;
  }

  async _saveJob(id) {
    const $ = (x) => this.shadowRoot.getElementById(x);
    const name = $("f-name").value.trim();
    const kind = this.shadowRoot.querySelector("#f-kind .on")?.dataset.kind || "recurring";
    const every = parseInt($("f-days").value, 10);
    const estRaw = $("f-est").value.trim();
    const est = estRaw ? Number(estRaw) : null;
    if (!name) return this._toast("Give the job a name");
    const sched = kind === "recurring" ? this._scheduleValues() : {};
    if (sched.error) return this._toast(sched.error);
    if (kind === "recurring" && !sched.schedule_rule && !(every >= 1)) return this._toast("How often must be at least 1 day");
    if (est !== null && !(Number.isInteger(est) && est >= 1 && est <= 1440)) return this._toast("The estimate must be 1 to 1440 minutes");
    const leadRaw = $("f-lead").value.trim();
    const lead = leadRaw ? Number(leadRaw) : null;
    if (kind === "recurring" && lead !== null && !(Number.isInteger(lead) && lead >= 0 && lead <= 60)) return this._toast("The heads-up must be 0 to 60 days");
    const room = $("f-room").value;
    const owner = $("f-owner").value;
    const note = $("f-note").value;
    const materials = $("f-mat").value.split(",").map((x) => x.trim()).filter(Boolean);
    const stages = $("f-stages").value.split("\n").map((x) => x.trim()).filter(Boolean);
    const labels = [...this.shadowRoot.querySelectorAll("#f-labels .lpick.on")].map((b) => b.dataset.label)
      .concat($("f-newlabel").value.split(",").map((x) => x.trim()).filter(Boolean));
    if (stages.length === 1) return this._toast("A job needs at least two stages, or none");
    const often = kind === "recurring" ? { ...(sched.schedule_rule ? {} : { every_days: every }), lead_days: lead, ...sched } : {};
    const action = $("f-action").value || null;
    const object = $("f-object").value.trim() || null;
    const old = id ? this._data.jobs.find((j) => j.id === id) : null;
    // Only send stages when they changed: a new list starts again at the first stage.
    const stagesChanged = !old || stageLines(old).join("\n") !== stages.join("\n");
    const labelsChanged = !old || [...(old.labels || [])].sort().join("\n") !== [...labels].sort().join("\n");
    // Close straight away (the save can take a moment on a phone). If it fails, the
    // sheet comes back as it was, with the error in the toast.
    const sheet = this.shadowRoot.getElementById("sheet");
    const dlg = this.shadowRoot.getElementById("dlg");
    sheet.hidden = true;
    const r = id
      ? await this._call("update_job", {
          job: id, name, kind, ...often, estimate_minutes: est, room: room || null, owner: owner || null, note, materials,
          ...(stagesChanged ? { stages } : {}), ...(labelsChanged ? { labels } : {}), action, object,
        })
      : await this._call("add_job", {
          name, kind, ...often, ...(kind === "adhoc" ? { raised: $("f-raised").checked } : {}),
          ...(est !== null ? { estimate_minutes: est } : {}), ...(room ? { room } : {}), ...(owner ? { owner } : {}), ...(note.trim() ? { note } : {}),
          ...(materials.length ? { materials } : {}), ...(stages.length ? { stages } : {}), ...(labels.length ? { labels } : {}),
          ...(action ? { action } : {}), ...(object ? { object } : {}),
        });
    if (r) {
      if (sheet.hidden) this._closeSheet(); // unless another sheet was opened meanwhile
      this._toast(id ? "Saved" : `Added ${name}`);
    } else if (sheet.hidden && dlg.querySelector("#f-name")) {
      sheet.hidden = false; // failed: show the sheet again to fix it
    }
  }

  _saveFilter() {
    for (const k of Object.keys(this._filter)) if (!this._filter[k]) delete this._filter[k];
    try {
      localStorage.setItem(this._filterKey(), JSON.stringify(this._filter));
    } catch (_e) {
      // storage blocked: the filter just isn't remembered
    }
  }

  _closeSheet() {
    this._picker = null;
    this._stagesFor = null;
    this._detailFor = null;
    this.shadowRoot.getElementById("sheet").hidden = true;
    this.shadowRoot.getElementById("dlg").innerHTML = "";
  }
}

// ----------------------------------------------------------- card API v1 (BR-API)
// docs/CARD_API.md: <household-job-tile> and HouseholdJobTile.openJob, for other cards.
// They reuse the card's own tile, actions and sheets, so they can't drift from the Jobs tab.

// One subscription per connection, shared by every tile and the page's sheet host.
const API_STORE = { conn: null, unsub: null, data: null, listeners: new Set(), waiters: [], closing: null };

function apiListen(hass, fn) {
  const s = API_STORE;
  clearTimeout(s.closing);
  if (s.conn !== hass.connection) {
    if (s.unsub) Promise.resolve(s.unsub).then((u) => u && u()).catch(() => {});
    Object.assign(s, { conn: hass.connection, data: null, unsub: null });
    s.unsub = hass.connection.subscribeMessage((data) => {
      s.data = data;
      for (const l of [...s.listeners]) l(data);
      for (const w of s.waiters.splice(0)) w(data);
    }, { type: `${DOMAIN}/subscribe` }).catch(() => null);
  }
  s.listeners.add(fn);
  if (s.data) fn(s.data);
  return () => {
    s.listeners.delete(fn);
    if (!s.listeners.size) {
      s.closing = setTimeout(() => {
        if (s.listeners.size || !s.unsub) return;
        Promise.resolve(s.unsub).then((u) => u && u()).catch(() => {});
        Object.assign(s, { conn: null, unsub: null, data: null });
      }, 5000);
    }
  };
}

function apiData(hass) {
  // The latest snapshot, waiting for the first one if there's none yet (10 s at most).
  const s = API_STORE;
  if (s.conn === hass.connection && s.data) return Promise.resolve(s.data);
  return new Promise((resolve) => {
    const stop = apiListen(hass, () => {});
    const t = setTimeout(() => resolve(null), 10000);
    s.waiters.push((d) => {
      clearTimeout(t);
      resolve(d);
    });
    setTimeout(stop, 0);
  });
}

// The details sheet, the stage checklist and the messages, drawn once per page at the
// top of the document, so the card a tile sits in can't clip them.
class HouseholdJobHost extends HouseholdManagementCard {
  static get(hass) {
    let host = document.querySelector("household-job-host");
    if (!host) {
      host = document.createElement("household-job-host");
      document.body.appendChild(host);
    }
    host.setConfig({});
    host.hass = hass;
    return host;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built) {
      this._built = true;
      this.shadowRoot.innerHTML = `<style>${STYLE}</style>
        <div class="sheet" id="sheet" hidden><div class="dlg" id="dlg"></div></div>
        <div class="toast" id="toast" hidden></div>`;
      const root = this.shadowRoot;
      root.addEventListener("click", (e) => this._onClick(e));
      root.addEventListener("change", (e) => {
        if (e.target.dataset.change) this._action(e.target.dataset.change, e.target);
      });
      root.getElementById("sheet").addEventListener("click", (e) => {
        if (e.target.id === "sheet") this._closeSheet();
      });
    }
    if (this._stop && this._conn !== hass.connection) this._stop();
    if (!this._stop || this._conn !== hass.connection) {
      this._conn = hass.connection;
      this._stop = apiListen(hass, (d) => this._update(d));
    }
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {}

  disconnectedCallback() {}

  _render() {}
}

class HouseholdJobTile extends HouseholdManagementCard {
  static get apiVersion() {
    return 1;
  }

  static get observedAttributes() {
    return ["job-id", "variant", "actions", "snooze-days"];
  }

  // Opens the job's details sheet on this page, as the Jobs tab does.
  static async openJob(hass, jobId) {
    if (!hass?.connection) return false;
    const data = await apiData(hass);
    if (!data?.jobs?.some((j) => j.id === jobId)) return false;
    const host = HouseholdJobHost.get(hass);
    host._data = data;
    host._detailSheet(jobId);
    return true;
  }

  constructor() {
    super();
    this._config = {};
    this.shadowRoot.innerHTML = `<style>${STYLE} :host{display:block;min-width:0} .strip{display:block;margin:0} .tick{width:36px;height:36px} .tick.snooze{font-size:1em;color:var(--secondary-text-color)}</style><div id="body"></div>`;
    this.shadowRoot.addEventListener("click", (e) => this._onClick(e));
    this.shadowRoot.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && e.target.getAttribute("role") === "button" && e.target.dataset.action) {
        e.preventDefault();
        this._action(e.target.dataset.action, e.target);
      }
    });
  }

  setConfig() {}

  set hass(hass) {
    this._hass = hass;
    if (this.isConnected) this._listen();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    if (this._hass) this._listen();
  }

  disconnectedCallback() {
    if (this._stop) this._stop();
    this._stop = null;
  }

  attributeChangedCallback() {
    this._render();
  }

  _listen() {
    if (this._stop && this._conn === this._hass.connection) return;
    if (this._stop) this._stop();
    this._conn = this._hass.connection;
    this._stop = apiListen(this._hass, (d) => {
      this._data = d;
      this._render();
    });
  }

  _snoozeDays() {
    const n = Math.round(Number(this.getAttribute("snooze-days")));
    return n >= 1 && n <= 30 ? n : 3;
  }

  _render() {
    const body = this.shadowRoot.getElementById("body");
    const j = this._data?.jobs?.find((x) => x.id === this.getAttribute("job-id"));
    this.toggleAttribute("missing", !j);
    if (!j) {
      body.innerHTML = "";
      return;
    }
    const words = (this.getAttribute("actions") || "").split(/\s+/);
    // Snooze needs a due date (a repeat has one); a done once-off job has nothing to snooze.
    const snooze = words.includes("snooze") && j.next_due && !(j.kind === "once" && j.status === "done")
      ? `<button class="tick snooze" data-action="tile-snooze" data-id="${esc(j.id)}" title="Snooze ${plural(this._snoozeDays(), "day")}" aria-label="Snooze ${esc(j.name)} ${plural(this._snoozeDays(), "day")}">${this._icon("mdi:alarm-snooze", "💤")}</button>`
      : "";
    const routine = this.getAttribute("variant") === "routine" ? "routines" : "";
    body.innerHTML = `<div class="strip ${routine}">${this._tile(j, false, snooze)}</div>`;
  }

  _host() {
    const host = HouseholdJobHost.get(this._hass);
    if (this._data) host._data = this._data;
    return host;
  }

  _toast(message, undoId = null) {
    this._host()._toast(message, undoId);
  }

  _emit(action, phase) {
    this.dispatchEvent(new CustomEvent("household-job-action", {
      bubbles: true, composed: true, detail: { job_id: this.getAttribute("job-id"), action, phase },
    }));
  }

  async _action(action, el) {
    const id = el.dataset.id;
    const job = this._data?.jobs?.find((j) => j.id === id);
    const run = async (name, fn) => {
      this._emit(name, "start");
      this._emit(name, (await fn()) ? "done" : "error");
    };
    switch (action) {
      case "done":
        return run(job?.stage_count ? "stage" : "done", () => this._tick(id));
      case "raise":
        return run("raise", () => this._raise(id));
      case "tile-snooze":
        return run("snooze", async () => {
          const days = this._snoozeDays();
          const r = await this._call("snooze_job", { job: id, days });
          if (r) this._toast(`${job?.name || "Job"} snoozed ${plural(days, "day")}`);
          return !!r;
        });
      case "job-details":
        return this._host()._detailSheet(id);
      case "stages":
        return this._host()._stageSheet(id);
      default:
        return undefined;
    }
  }
}

if (!customElements.get("household-job-host")) customElements.define("household-job-host", HouseholdJobHost);
if (!customElements.get("household-job-tile")) customElements.define("household-job-tile", HouseholdJobTile);

if (!customElements.get("household-management-card")) {
  customElements.define("household-management-card", HouseholdManagementCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "household-management-card",
    name: "Household Management",
    description: "Household jobs by room (recurring, ad hoc and once-off, with stages and materials), a filter, sessions and room sessions.",
  });
  console.info(`%c HOUSEHOLD-MANAGEMENT-CARD %c ${VERSION} `, "background:#0a7;color:#fff", "background:#333;color:#fff");
}
