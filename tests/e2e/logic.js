// Checks the card's pure rules for which jobs show where (BR-UI-05, BR-UI-10, BR-UI-13, BR-UI-17),
// case by case, in a real browser. Usage: node logic.js CARD_JS
// Prints one JSON line: {"results": [{"name": ..., "ok": true|false, "error": ...}]}.
const { chromium } = require("playwright");
const fs = require("fs");
const [cardJs] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.setContent("<!doctype html><html><body></body></html>");
  await page.addScriptTag({ content: fs.readFileSync(cardJs, "utf8") });
  const results = await page.evaluate(() => {
    const L = customElements.get("household-management-card").logic;
    const today = new Date().toISOString();
    const job = (over) => ({ id: Math.random().toString(16).slice(2), name: "Job", kind: "recurring", status: "done",
      routine: false, labels: [], stage_count: null, owner: null, area_id: null, ...over });
    const names = {
      area: (id) => ({ kitchen: "Kitchen", lounge: "Lounge" })[id],
      person: (id) => ({ "person.alex": "Alex" })[id] || "",
      label: (id) => ({ cleaner: "Cleaner", routine: "Routine" })[id],
    };
    const lanes = (jobs, show) => {
      const l = L.laneJobs(jobs, show);
      return ["routines", "rest", "projects"].map((k) => k + ":" + l[k].map((j) => j.name).join(",")).join(" ");
    };
    const cases = [];
    const check = (name, fn) => cases.push([name, fn]);
    const eq = (got, want) => {
      if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
    };

    // To do: due, in progress, needed; done today stays in view (BR-UI-05).
    check("BR-UI-05 to do means due, in progress or needed", () =>
      eq(["due", "in_progress", "needed", "soon", "done", "idle"].map((status) => L.todo({ status })), [true, true, true, false, false, false]));
    check("BR-UI-05 done today", () => {
      eq(L.doneToday(job({ status: "done", last_done: today })), true);
      eq(L.doneToday(job({ status: "done", last_done: "2020-01-01T09:00:00+00:00" })), false);
      eq(L.doneToday(job({ status: "due", last_done: today })), false);
    });
    check("BR-UI-05 new browsers show routines only when due", () => eq(L.DEFAULT_SHOW, "routines"));
    check("BR-UI-05 the Show choices", () => eq(L.SHOW_OPTIONS.map(([v]) => v), ["all", "routines", "todo"]));

    // The filter's lists and the label pills (BR-UI-05).
    const a = job({ name: "Clean the oven", action: "Clean", object: "Oven", area_id: "kitchen", owner: "person.alex", labels: ["cleaner"] });
    const b = job({ name: "Vacuum the couch", area_id: "lounge", kind: "adhoc" });
    const pass = (f, text = "") => [a, b].filter((j) => L.matchesFilter(j, f, text, names)).map((j) => j.name);
    check("BR-UI-05 no filter passes everything", () => eq(pass({}), ["Clean the oven", "Vacuum the couch"]));
    check("BR-UI-05 person, and Nobody", () => {
      eq(pass({ owner: "person.alex" }), ["Clean the oven"]);
      eq(pass({ owner: "__none" }), ["Vacuum the couch"]);
    });
    check("BR-UI-05 room, and No room", () => {
      eq(pass({ room: "lounge" }), ["Vacuum the couch"]);
      eq(pass({ room: "__none" }), []);
    });
    check("BR-UI-05 kind", () => eq(pass({ kind: "adhoc" }), ["Vacuum the couch"]));
    check("BR-UI-05 label pill", () => eq(pass({ label: "cleaner" }), ["Clean the oven"]));
    check("BR-UI-05 fields combine", () => eq(pass({ label: "cleaner", room: "lounge" }), []));
    // BR-UI-17: the next job to suggest.
    check("BR-UI-17 most overdue first, unestimated last", () => {
      const jobs = [
        job({ name: "Quick late", status: "due", days_until_due: -5, estimate_minutes: 10 }),
        job({ name: "Quick due", status: "due", days_until_due: 0, estimate_minutes: 5 }),
        job({ name: "Too long", status: "due", days_until_due: -9, estimate_minutes: 45 }),
        job({ name: "No estimate", status: "needed", kind: "adhoc", raised_days: 30 }),
        job({ name: "Not due", status: "soon", days_until_due: 2, estimate_minutes: 5 }),
        job({ name: "Raised long ago", status: "needed", kind: "adhoc", raised_days: 8, estimate_minutes: 15 }),
      ];
      eq(L.suggestJobs(jobs, null).map((j) => j.name), ["Too long", "Raised long ago", "Quick late", "Quick due", "No estimate"]);
    });
    check("BR-UI-17 yours or nobody's when signed in, anyone's on a shared login", () => {
      const jobs = [
        job({ name: "Alex's", status: "due", days_until_due: 0, estimate_minutes: 5, owner: "person.alex" }),
        job({ name: "Sam's next", status: "due", days_until_due: -1, estimate_minutes: 5, owner: "person.alex", assignee: "person.sam" }),
        job({ name: "Nobody's", status: "due", days_until_due: 0, estimate_minutes: 5 }),
      ];
      eq(L.suggestJobs(jobs, "person.alex").map((j) => j.name), ["Alex's", "Nobody's"]);
      eq(L.suggestJobs(jobs, "person.sam").map((j) => j.name), ["Sam's next", "Nobody's"]);
      eq(L.suggestJobs(jobs, null).length, 3);
    });
    check("BR-UI-17 open sessions first, ordinary before room, due or not", () => {
      const jobs = [
        job({ id: "late", name: "Late", status: "due", days_until_due: -5, estimate_minutes: 5 }),
        job({ id: "notdue", name: "Not due yet", status: "done", days_until_due: 20, estimate_minutes: 5 }),
        job({ id: "unest", name: "Session unestimated", status: "done", days_until_due: 20 }),
        job({ id: "room", name: "Room job", kind: "once", status: "needed", raised_days: 3, estimate_minutes: 5 }),
        job({ id: "ticked", name: "Ticked", status: "due", days_until_due: -1, estimate_minutes: 5 }),
        job({ id: "long", name: "Too long", status: "done", days_until_due: 9, estimate_minutes: 60 }),
        job({ id: "sams", name: "Sam's", status: "done", days_until_due: 9, estimate_minutes: 5, assignee: "person.sam" }),
      ];
      const sessions = [
        { id: "r", name: "Bedroom", sticky: true, jobs: [{ id: "room", done: false }] },
        { id: "s", name: "Saturday", sticky: false, jobs: [{ id: "unest", done: false }, { id: "notdue", done: false },
          { id: "ticked", done: true }, { id: "long", done: false }, { id: "sams", done: false }] },
      ];
      eq(L.suggestJobs(jobs, "person.alex", sessions).map((j) => j.name),
        ["Too long", "Not due yet", "Session unestimated", "Room job", "Late", "Ticked"]);
      eq(L.suggestJobs(jobs, null, []).map((j) => j.name), ["Late", "Room job", "Ticked"]);
    });
    check("BR-UI-17 nothing waiting on a stage or already done", () => {
      const later = new Date(Date.now() + 3600000).toISOString();
      eq(L.suggestJobs([
        job({ name: "Held", status: "in_progress", estimate_minutes: 5, stage_held: true }),
        job({ name: "Ready later", status: "in_progress", estimate_minutes: 5, stage_ready_at: later }),
        job({ name: "Done", status: "done", estimate_minutes: 5, last_done: today }),
      ], null), []);
    });
    // BR-SCHED-02: the editor's schedule choices to and from an RRULE.
    check("BR-SCHED-02 schedules round-trip", () => {
      for (const rule of ["FREQ=WEEKLY;BYDAY=TU", "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH", "FREQ=MONTHLY;BYMONTHDAY=-1", "FREQ=MONTHLY;BYDAY=1SA", "FREQ=MONTHLY;BYDAY=-1FR"]) {
        eq(L.ruleString(L.parseRule(rule)), rule);
      }
      eq(L.parseRule(null).type, "every");
      eq(L.ruleString({ type: "every" }), null);
    });
    // BR-SEASON-03: the season as words.
    check("BR-SEASON-03 season text", () => {
      eq(L.seasonText({ in_season: true, active_months: [1, 2, 3, 10, 11, 12] }), "Oct–Mar only");
      eq(L.seasonText({ in_season: false, active_months: [6, 7, 8] }), "Jun–Aug only");
      eq(L.seasonText({ in_season: true, active_months: [1, 6] }), "Jan, Jun only");
      eq(L.seasonText({ in_season: false, active_months: [7] }), "Jul only");
      eq(L.seasonText({ in_season: null, active_months: [6] }), ""); // switched off
    });
    // BR-JOB-11: who's doing it next time counts as the person, ahead of the owner.
    check("BR-JOB-11 the next-time person is who the job belongs to", () => {
      const c = job({ name: "Mop", owner: "person.alex", assignee: "person.sam" });
      eq(L.who(c), "person.sam");
      eq(L.who(job({ owner: "person.alex" })), "person.alex");
      eq(L.matchesFilter(c, { owner: "person.sam" }, "", names), true);
      eq(L.matchesFilter(c, { owner: "person.alex" }, "", names), false);
      eq(L.matchesFilter(c, { owner: "__none" }, "", names), false);
    });

    // Search (BR-UI-05): every word, anywhere in name, action, object, room, owner or label.
    check("BR-UI-05 search by name, any case", () => eq(pass({}, "OVEN"), ["Clean the oven"]));
    check("BR-UI-05 search by room", () => eq(pass({}, "loun"), ["Vacuum the couch"]));
    check("BR-UI-05 search by owner and label", () => {
      eq(pass({}, "alex"), ["Clean the oven"]);
      eq(pass({}, "cleaner"), ["Clean the oven"]);
    });
    check("BR-UI-05 search needs every word", () => {
      eq(pass({}, "oven kitchen"), ["Clean the oven"]);
      eq(pass({}, "oven lounge"), []);
    });

    // Lanes and the Show choice (BR-UI-05, BR-UI-10).
    const rDue = job({ name: "rDue", routine: true, status: "due" });
    const rLater = job({ name: "rLater", routine: true, status: "soon" });
    const rTicked = job({ name: "rTicked", routine: true, status: "done", last_done: today });
    const oDue = job({ name: "oDue", status: "due" });
    const oLater = job({ name: "oLater", status: "done", last_done: "2020-01-01T09:00:00+00:00" });
    const raised = job({ name: "raised", kind: "adhoc", status: "needed" });
    const idle = job({ name: "idle", kind: "adhoc", status: "idle" });
    const proj = job({ name: "proj", stage_count: 3, status: "in_progress" });
    const projLater = job({ name: "projLater", stage_count: 3, status: "soon" });
    const rStaged = job({ name: "rStaged", routine: true, stage_count: 3, status: "in_progress" });
    const all = [rDue, rLater, rTicked, oDue, oLater, raised, idle, proj, projLater, rStaged];
    check("BR-UI-10 lanes: routines by label, projects staged, the rest", () =>
      eq(lanes(all, "all"), "routines:rDue,rLater,rTicked,rStaged rest:oDue,oLater,raised,idle projects:proj,projLater"));
    check("BR-UI-05 routines only when due hides routines not due, nothing else", () =>
      eq(lanes(all, "routines"), "routines:rDue,rTicked,rStaged rest:oDue,oLater,raised,idle projects:proj,projLater"));
    check("BR-UI-05 only what's to do, ticked today kept", () =>
      eq(lanes(all, "todo"), "routines:rDue,rTicked,rStaged rest:oDue,raised projects:proj"));
    check("BR-UI-15 how often a job repeats doesn't make it a routine", () =>
      eq(lanes([job({ name: "daily", every_days: 1, status: "due" })], "all"), "routines: rest:daily projects:"));

    return cases.map(([name, fn]) => {
      try {
        fn();
        return { name, ok: true };
      } catch (e) {
        return { name, ok: false, error: String(e.message || e) };
      }
    });
  });
  console.log(JSON.stringify({ results }));
  await browser.close();
})().catch((e) => {
  console.log(JSON.stringify({ results: [{ name: "logic.js", ok: false, error: String(e) }] }));
  process.exit(1);
});
