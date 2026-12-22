// Drives the jobs card against a live HA. Usage: node drive.js BASE TOKEN OUTDIR CARD_JS [TIME_ZONE]
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const [base, token, out, cardJs, timezoneId] = process.argv.slice(2);
if (timezoneId) process.env.TZ = timezoneId; // dates worked out here match HA's day

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 400, height: 860 }, deviceScaleFactor: 2, hasTouch: true, ...(timezoneId ? { timezoneId } : {}) });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text()));
  await page.goto(base + "/api/");
  await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width">
    <style>body{margin:0;padding:8px;background:#f3f4f6;font-family:Roboto,system-ui,sans-serif;
      --primary-color:#03a9f4;--card-background-color:#fff;--secondary-background-color:#eef1f4;
      --primary-text-color:#212121;--secondary-text-color:#727272;--divider-color:#e0e0e0;--success-color:#43a047;--error-color:#db4437;--warning-color:#f59e0b}
      ha-card{display:block;background:var(--card-background-color);border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,.15)}</style>
    </head><body></body></html>`);
  await page.addScriptTag({ content: fs.readFileSync(path.join(__dirname, "hass_shim.js"), "utf8") });
  await page.addScriptTag({ content: fs.readFileSync(cardJs, "utf8") });
  await page.evaluate(async ([b, t]) => {
    const card = document.createElement("household-management-card");
    card.setConfig({});
    card.hass = await window.makeHass(b, t);
    document.body.appendChild(card);
  }, [base, token]);

  const card = page.locator("household-management-card");
  const shot = async (name) => {
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(out, name + ".png"), fullPage: true });
  };
  const text = () => card.evaluate((el) => el.shadowRoot.textContent);
  const click = async (sel) => {
    await card.locator(sel).first().click();
    await page.waitForTimeout(250);
  };
  const expect = async (re, label) => {
    for (let i = 0; i < 40; i++) {
      if (re.test(await text())) return;
      await page.waitForTimeout(100);
    }
    const all = await text();
    const dlg = await card.evaluate((el) => el.shadowRoot.getElementById("dlg")?.textContent || "");
    throw new Error(`Expected ${re} (${label}). Sheet says: ${dlg.replace(/\s+/g, " ").slice(0, 800)} Card says: …${all.replace(/\s+/g, " ").slice(-800)}`);
  };
  // Every job is a tile (BR-UI-11), found by its full name whatever it shows (BR-UI-12).
  const row = (name) => card.locator(`#body .rt[data-job="${name}"]`);
  // A tap on a job shows its details, read-only; Edit opens the editor (BR-UI-06).
  const openEdit = async (name) => {
    await row(name).locator(".main").click();
    await page.waitForTimeout(150);
    if (await card.locator("#dlg input, #dlg textarea, #dlg select").count()) throw new Error(`details for ${name} has form fields`);
    await click("#dlg [data-action=edit-job]");
    await card.locator("#f-name").waitFor();
  };
  // Saving a job closes its sheet.
  const save = async (label) => {
    await click("#dlg [data-action=save-job]");
    for (let i = 0; i < 30; i++) {
      if (await card.evaluate((el) => el.shadowRoot.getElementById("sheet").hidden)) return;
      await page.waitForTimeout(100);
    }
    throw new Error(`sheet still open after save (${label}). Card says: ${(await text()).slice(-300)}`);
  };

  // Jobs are grouped by room by default, in area name order, "No room" last (BR-JOB-05).
  await expect(/By room/, "loaded");
  await expect(/No room/, "no-room group");
  // BR-FEAT-02: no feature on, so no Feedback button.
  if (await card.locator("#feedback").isVisible()) throw new Error("Feedback shown with every feature off");
  // BR-UI-05: a new browser shows routines only when due, and the Filter button counts it;
  // outside the Filter panel there are only the label pills. The shower screen isn't due yet.
  if (await card.locator("#body select").count()) throw new Error("a filter list outside the Filter panel");
  await expect(/Filter · 1/, "the Show choice counts as a filter");
  await click("[data-action=filter-toggle]");
  if ((await card.locator("select[data-key=show]").inputValue()) !== "routines") throw new Error("Show doesn't start on routines when due");
  if (await row("Clean the shower screen").count()) throw new Error("a routine that isn't due shows");
  if (!(await row("Feed the cat").count())) throw new Error("a due routine is hidden");
  await shot("1f-routines-due");
  await card.locator("select[data-key=show]").selectOption("all");
  if (!(await row("Clean the shower screen").count())) throw new Error("Show all jobs still hides a routine");
  await click("[data-action=filter-toggle]"); // close the panel
  const heads = await card.evaluate((el) => [...el.shadowRoot.querySelectorAll("#body .ghead")].map((h) => h.querySelector(".chev-s").nextSibling.textContent.trim()));
  if (heads.slice(0, 4).join("|") !== "Bathroom|Kitchen|Main bedroom|No room") throw new Error("room groups out of order: " + heads.join("|"));
  const injected = await card.evaluate((el) => !!el.shadowRoot.querySelector("#body b"));
  if (injected) throw new Error("HTML injection: a job name rendered as markup");
  await shot("1-jobs-by-room");

  // Three lanes (BR-UI-10): the daily routine is a chip in the strip, not a row.
  const strip = await card.evaluate((el) => [...el.shadowRoot.querySelectorAll("#body .strip.routines .rt .name")].map((n) => n.textContent.trim()));
  // Routines are the jobs labelled Routine (BR-UI-15), first in each room's section.
  if (strip.join("|") !== "Clean the shower screenS|Change the sheetsA|Feed the cat") throw new Error("routine strip: " + strip.join("|"));
  if ((await row("Feed the cat").count()) !== 1) throw new Error("a routine shows twice");
  const catSub = (await card.locator('.rt:has-text("Feed the cat") .sub').textContent()).trim();
  if (catSub !== "Due now") throw new Error(`a day late isn't overdue for a daily job (BR-DUE-07): ${catSub}`);
  await shot("1d-lanes");
  // Action and object (BR-JOB-10): the action as a small word above the object (BR-UI-12).
  const nameOf = () => row("Clear the gutters").locator(".name").innerHTML();
  if (!/act-w">Clean<\/span>Gutters/.test(await nameOf())) throw new Error("no action word: " + (await nameOf()));
  if (await card.locator("[data-action=names-mode]").count()) throw new Error("names toggle still there");
  await shot("1e-action-words");
  await card.locator('.rt:has-text("Feed the cat") [data-action=done]').click();
  await expect(/✓ Feed the cat · next/, "ticked from the strip");
  // BR-UNDO-04, feature off: undo: no Undo on the toast or the details.
  if (await card.locator(".toast-undo").count()) throw new Error("Undo offered with the feature off");

  // Sections fold away and stay folded (BR-UI-09).
  await click('#body .ghead[data-key^="room:"]'); // the first room
  if ((await card.locator("#body .ghead[aria-expanded=false]").count()) !== 1) throw new Error("room didn't fold");
  await click("[data-action=filter-toggle]"); // Collapse all is in the Filter panel
  await click("[data-action=collapse-all]");
  await expect(/Expand all/, "all folded");
  if (await card.locator("#body .row").count()) throw new Error("rows still showing when all folded");
  await shot("1c-all-folded");
  await click("[data-action=collapse-all]");
  await expect(/Collapse all/, "all open again");
  await click("[data-action=filter-toggle]");

  // BR-UI-03: By due date is one tap away: Due now, Coming up, Later.
  await click("[data-action=view][data-view=due]");
  await expect(/Due now/, "due view");
  await expect(/3 days overdue/, "sheets overdue: late by over a quarter of its interval (BR-DUE-07)");
  await expect(/Coming up/, "coming up");
  await shot("1b-jobs-by-due-date");

  // Tick a due job off.
  await row("Change the sheets").locator("[data-action=done]").click();
  await expect(/Change the sheets · next/, "done toast");
  await click("[data-action=view][data-view=rooms]");
  await expect(/Main bedroom/, "back to rooms");

  // Add a job in a room, every fortnight.
  await click("[data-action=new-job]");
  await expect(/New job/, "job sheet");
  await card.locator("#f-name").fill("Vacuum the couch");
  await card.locator("#f-every").selectOption("14");
  await card.locator("#f-room").selectOption({ label: "Lounge" });
  await card.locator("#f-note").fill("Lift the cushions out first");
  await card.locator("#f-est").fill("15");
  await shot("2-new-job");
  await save("new ad hoc");
  await expect(/Added Vacuum the couch/, "job added");
  // A failed save (same name) brings the sheet back with what was typed.
  await click("[data-action=new-job]");
  await card.locator("#f-name").fill("Vacuum the couch");
  await click("#dlg [data-action=save-job]");
  await expect(/already/, "duplicate refused");
  if (await card.evaluate((el) => el.shadowRoot.getElementById("sheet").hidden)) throw new Error("sheet not shown again after a failed save");
  if ((await card.locator("#f-name").inputValue()) !== "Vacuum the couch") throw new Error("typed name lost after a failed save");
  await click("#dlg [data-action=close]");
  // Tiles keep to one status line: notes and the estimate are on the details (BR-UI-11).
  if ((await row("Vacuum the couch").locator(".sub").textContent()).includes("Lift")) throw new Error("note on the tile");

  // An ad hoc job: no schedule, raised when it's added (BR-ADHOC-01, BR-ADHOC-03).
  await click("[data-action=new-job]");
  await card.locator("#f-name").fill("Clean the windows");
  await click("#f-kind [data-kind=adhoc]");
  if (await card.locator("#f-often").isVisible()) throw new Error("how often still shown for an ad hoc job");
  if (!(await card.locator("#f-raised").isChecked())) throw new Error("a new ad hoc job should start raised");
  await card.locator("#f-est").fill("45");
  await card.locator("#f-room").selectOption({ label: "Lounge" });
  await shot("2c-new-adhoc-job");
  await save("new staged");
  await expect(/Added Clean the windows/, "ad hoc job added");
  await expect(/Clean the windows\s*Raised today/, "raised, with estimate");
  await shot("2d-adhoc-raised");
  await row("Clean the windows").locator("[data-action=done]").click();
  await expect(/Clean the windows\s*✓ \d/, "idle after done, still listed");
  if (!(await row("Clean the windows").locator("[data-action=raise]").count())) throw new Error("no raise control on an idle ad hoc job");
  await shot("2e-adhoc-idle");
  await row("Clean the windows").locator("[data-action=raise]").click();
  await expect(/Clean the windows raised/, "raise toast");
  await expect(/Clean the windows\s*Raised today/, "raised again");
  if (await row("Clean the windows").locator("[data-action=raise]").count()) throw new Error("raise control still shown on a raised job");

  // ------------------------------------------------ 0.9.0: stages and materials (BR-STAGE, BR-MAT)
  await click("[data-action=new-job]");
  await card.locator("#f-name").fill("Do the washing");
  await card.locator("#f-every").selectOption("14"); // staged and not a routine: a project (BR-UI-10)
  await card.locator("#f-room").selectOption({ label: "Bathroom" });
  await card.locator("#f-mat").fill("Detergent, Pegs");
  await card.locator("#f-stages").fill("Fill\nPut on\nEmpty");
  await shot("3-new-staged-job");
  await save("lead time");
  await expect(/Fill \(1 of 3\)/, "first stage shown");
  await row("Do the washing").locator("[data-action=done]").click();
  await expect(/✓ Fill · next: Put on/, "stage toast");
  await expect(/Put on next \(2 of 3\)/, "second stage, in progress");
  await shot("4-staged-job");

  // The stage checklist: tick ahead, untick to step back, reopen a finished job (BR-STAGE-11).
  await click('#body .rt:has-text("Do the washing") [data-action=stages]');
  await expect(/In progress · started/, "checklist open");
  await shot("4b-stage-checklist");
  await click('#dlg [data-action=stage-toggle][data-stage="3"]'); // Put on and Empty: done
  await expect(/✓ Do the washing/, "finished from the checklist");
  await expect(/Finished .* untick a stage to reopen it/, "finished round shown");
  await click('#dlg [data-action=stage-toggle][data-stage="3"]'); // a mis-tap: undo Empty
  await expect(/Unticked Empty/, "unticked");
  await expect(/In progress · started/, "reopened");
  await click("#dlg [data-action=close]");
  await expect(/Empty next \(3 of 3\)/, "back to the last stage");
  // A stage that waits on the one before (BR-STAGE-08).
  await openEdit("Do the washing");
  if ((await card.locator("#f-stages").inputValue()) !== "Fill\nPut on\nEmpty") throw new Error("stages box wrong");
  await card.locator("#f-stages").fill("Fill\nPut on\nEmpty +8h");
  await save("stage wait");
  await expect(/Empty ready/, "waiting stage");
  await row("Do the washing").locator(".main .name").click();
  await expect(/In progress[\s\S]*Fortnightly[\s\S]*Room[\s\S]*Bathroom[\s\S]*Stages\s*2 of 3 done/, "details sheet");
  await expect(/Materials[\s\S]*Detergent[\s\S]*Pegs/, "materials in details");
  await shot("4c-job-details");
  await click("#dlg [data-action=edit-job]");
  await click('#dlg [data-action=job-details]'); // Cancel goes back to the details
  await expect(/Stages\s*2 of 3 done/, "cancel back to details");
  await click("#dlg [data-action=close]");
  // Labels as chips in their HA colour, materials as a list, notes last (BR-UI-07).
  await row("Wipe out the fridge").locator(".main").click();
  await expect(/Due in 2 days[\s\S]*Next due[\s\S]*Usually done by[\s\S]*Labels[\s\S]*Weekly[\s\S]*Materials[\s\S]*Spray[\s\S]*Cloth[\s\S]*Notes[\s\S]*Top shelf first/, "fridge details");
  const chip = await card.evaluate((el) => getComputedStyle(el.shadowRoot.querySelector("#dlg .lchip")).color);
  if (chip !== "rgb(126, 87, 194)") throw new Error("label chip not in its colour: " + chip);
  await shot("4d-job-details-labels-notes");
  await click("#dlg [data-action=close]");

  // Skip and snooze, and a heads-up lead time (BR-SKIP, BR-DUE).
  // BR-UI-08: Skip, Snooze, Done and the timer are on the details, not in the editor.
  await openEdit("Clear the gutters");
  // BR-SCHED-07, BR-SEASON-05 (feature off: fixed_schedule, feature off: seasons): no schedule or months in the editor.
  if (await card.locator("#f-rule, #f-months").count()) throw new Error("schedule or season fields with the features off");
  if (await card.locator("#dlg [data-action=skip]").count()) throw new Error("skip still in the editor");
  await card.locator("#f-lead").fill("7");
  await save("delete then save");
  await expect(/Saved/, "lead time saved");
  await row("Clear the gutters").locator(".main").click();
  await expect(/Skip this time/, "skip offered for a recurring job");
  await shot("5-details-with-actions");
  await click("#dlg [data-action=snooze]");
  await expect(/Snoozed Clear the gutters · next/, "snoozed");
  await expect(/heads-up 7 days before/, "details stay open, updated");
  // BR-SKIP-06: a due date set by hand, then back to the schedule.
  const inDays = (n) => { const t = new Date(Date.now() + n * 86400000); return new Date(t.getTime() - t.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
  await click("#dlg [data-action=due-sheet]");
  await card.locator("#f-due").fill(inDays(2));
  await shot("5c-set-due-date");
  await click("#dlg [data-action=due-set]");
  await expect(/Clear the gutters due /, "due date set");
  await expect(/Next due[\s\S]*\(set\)/, "details show the set date");
  if (!/In 2 days/.test(await row("Clear the gutters").textContent())) throw new Error("tile doesn't show the set date");
  await click("#dlg [data-action=due-sheet]");
  await click("#dlg [data-action=due-clear]");
  await expect(/Clear the gutters back to its schedule/, "back to the schedule");
  // BR-JOB-11: who's doing it next time; its initial shows on the tile. A second tap clears it.
  await click('#dlg [data-action=assign][data-person="person.sam"]');
  await expect(/Sam'll do Clear the gutters next time/, "assigned");
  await expect(/Next time[\s\S]*Sam/, "details show next time");
  if ((await row("Clear the gutters").locator(".who").textContent()) !== "S") throw new Error("tile doesn't show who's next");
  await shot("5d-next-time");
  await click('#dlg [data-action=assign][data-person="person.sam"]');
  await expect(/Clear the gutters: back to anyone/, "next time cleared");
  await click("#dlg [data-action=close]");
  await row("Wipe out the fridge").locator(".main").click();
  await click("#dlg [data-action=skip]");
  await expect(/Skipped Wipe out the fridge · next/, "skipped");
  await click("#dlg [data-action=close]");
  // The timer (BR-TIME): start, a running chip on the row, stop records, then done.
  await row("Vacuum the couch").locator(".main").click();
  await click("#dlg [data-action=timer-start]");
  await expect(/Timer started/, "timer started");
  await expect(/⏱ <1 min/, "timer running");
  await expect(/Mark done · <1 min/, "done records the timer");
  await shot("5b-timer-running");
  await click("#dlg [data-action=timer-stop]");
  await expect(/Recorded 1 min/, "stop records at least a minute");
  await click("#dlg [data-action=timer-start]");
  await click("#dlg [data-action=timer-cancel]");
  await expect(/Timer cancelled/, "timer cancelled");
  // Mark done is the green button, bottom right of the details.
  const last = await card.locator("#dlg .row2 .btn").last().getAttribute("data-action");
  if (last !== "done") throw new Error(`Mark done isn't bottom right: ${last}`);
  await click("#dlg [data-action=done]");
  await expect(/✓ Vacuum the couch · next/, "done from the details");
  await expect(/Up to date/, "details show it done");
  await click("#dlg [data-action=close]");
  await row("Clean the windows").locator(".main").click();
  if (await card.locator("#dlg [data-action=skip]").count()) throw new Error("skip offered for an ad hoc job");
  // BR-SKIP-06: an ad hoc job can have a due date too.
  await click("#dlg [data-action=due-sheet]");
  await card.locator("#f-due").fill(inDays(10));
  await click("#dlg [data-action=due-set]");
  await expect(/Due by/, "ad hoc job due by a date");
  if (!/Due /.test(await row("Clean the windows").textContent())) throw new Error("tile doesn't show the ad hoc due date");
  await click("#dlg [data-action=due-sheet]");
  await click("#dlg [data-action=due-clear]");
  await expect(/Clean the windows has no due date/, "ad hoc due date cleared");
  await click("#dlg [data-action=edit-job]");
  await click("#dlg [data-action=delete-job]"); // first tap only asks
  await save("once-off");

  // The filter bar (BR-UI-05): narrows both views, remembered per browser.
  const shown = (name) => row(name).count();
  if (await card.locator("select[data-key=room]").count()) throw new Error("filter fields shown before asked for");
  await click("[data-action=filter-toggle]");
  await card.evaluate((el) => { el._roomSel = el.shadowRoot.querySelector("select[data-key=room]"); });
  await card.locator("select[data-key=room]").selectOption({ label: "Lounge" });
  // The select picked from stays the same element, so Android's picker has nothing to jump from.
  if (!(await card.evaluate((el) => el._roomSel.isConnected && el._roomSel === el.shadowRoot.querySelector("select[data-key=room]") && el._roomSel.classList.contains("set"))))
    throw new Error("the filter select was replaced on change");
  await expect(/Vacuum the couch/, "lounge job shown");
  if (await shown("Change the sheets")) throw new Error("room filter let another room's job through");
  await card.locator("select[data-key=kind]").selectOption("adhoc");
  if (await shown("Vacuum the couch")) throw new Error("kind filter let a recurring job through");
  if (!(await shown("Clean the windows"))) throw new Error("kind filter hid the ad hoc job");
  await shot("6-filtered");
  await click("[data-action=filter-clear]");
  if (!(await shown("Change the sheets"))) throw new Error("clear didn't show everything again");
  // BR-UI-14: search by name, action, object, room, owner or label, without losing focus.
  await card.locator("#q").pressSequentially("loun");
  await card.locator("#q").pressSequentially("ge");
  if (!(await card.evaluate((el) => el.shadowRoot.activeElement?.id === "q"))) throw new Error("search box lost focus while typing");
  if (!(await shown("Vacuum the couch")) || (await shown("Change the sheets"))) throw new Error("search by room wrong");
  await shot("6b-search");
  await card.locator("#q").fill("gutters clean");
  if (!(await shown("Clear the gutters"))) throw new Error("search by object and action missed the job");
  await card.locator("#q").fill("nothing like this");
  await expect(/No jobs match the filter/, "nothing matches");
  await card.locator("#q").fill("");
  // BR-UI-05: Show only what's to do.
  await card.locator("select[data-key=show]").selectOption("todo");
  if (await shown("Clear the gutters")) throw new Error("to do showed a job that isn't due");
  if (!(await shown("Clean the windows"))) throw new Error("to do hid a raised job");
  await shot("6c-todo");
  await card.locator("select[data-key=show]").selectOption("all");
  if (!(await shown("Clear the gutters"))) throw new Error("Show all jobs didn't show it again");
  // BR-UI-16: label pills filter in one tap, and a second tap shows everything again.
  await card.locator('.filters [data-action=label-filter][data-label="weekly"]').click();
  if (!(await shown("Wipe out the fridge")) || (await shown("Change the sheets"))) throw new Error("label chip filter wrong");
  await shot("6d-label-chip");
  await card.locator('.filters [data-action=label-filter][data-label="weekly"]').click();
  if (!(await shown("Change the sheets"))) throw new Error("label chip didn't clear");
  await card.locator('.filters [data-action=label-filter][data-label="weekly"]').click();
  await card.locator("select[data-key=owner]").selectOption("__none");
  if (!(await shown("Wipe out the fridge"))) throw new Error("nobody filter hid an unowned job");

  // ------------------------------------------------ 0.6.0: sessions (BR-SES)
  const mount = (config) => page.evaluate(async ([b, t, c]) => {
    document.body.innerHTML = "";
    const el = document.createElement("household-management-card");
    el.setConfig(c);
    el.hass = await window.makeHass(b, t);
    document.body.appendChild(el);
  }, [base, token, config]);
  await mount({});
  await expect(/By room/, "remounted");
  if (!(await card.locator('.filters .lpick.on[data-label="weekly"]').count())) throw new Error("filter not remembered");
  await click("[data-action=filter-toggle]");
  await click("[data-action=filter-clear]");
  await click("[data-action=filter-toggle]");

  // Labels are set and changed in the editor (BR-LABEL-05).
  await openEdit("Change the sheets");
  if ((await card.locator("#f-labels .lpick.on").count()) !== 1) throw new Error("sheets has only the Routine label yet");
  await click('#f-labels .lpick[data-label="weekly"]');
  if ((await card.locator("#f-labels .lpick.on").count()) !== 2) throw new Error("label didn't toggle on");
  await card.locator("#f-newlabel").fill("Cleaner");
  await shot("4e-label-picker");
  await save("labels");
  await row("Change the sheets").locator(".main .name").click();
  await expect(/Labels[\s\S]*Cleaner[\s\S]*Routine[\s\S]*Weekly/, "labels saved and shown");
  await click("#dlg [data-action=close]");
  await openEdit("Wipe out the fridge");
  await click('#f-labels .lpick.on[data-label="weekly"]'); // take it off
  await save("label removed");
  // BR-UI-04: the sessions view.
  await mount({ show: "session" });
  await expect(/No sessions open/, "no sessions");
  await click("#body [data-action=new-session]");
  await expect(/New session/, "new session sheet");
  await card.locator("#s-name").fill("Saturday morning");
  await click("#s-time [data-min='60']");
  await shot("8-new-session");
  await click("#dlg [data-action=session-save]");
  await expect(/Add to Saturday morning/, "picker opens");
  await expect(/fits/, "fits hint");
  const pick = (name) => card.locator("#dlg .row", { hasText: name }).locator("[data-action=session-toggle]").click();
  await pick("Vacuum the couch");
  await expect(/1 picked/, "one picked");
  await pick("Clean the windows");
  await expect(/Planned ~1 h of 1 h · 0 min spare/, "planned against time");
  await pick("Wipe out the fridge");
  await expect(/Planned ~1 h \+ 1 \? of 1 h/, "unknown estimate counted as ?");
  await shot("9-session-picker");
  await click("#dlg [data-action=close]");
  await expect(/0\/3/, "session card");
  await card.locator(".session .row", { hasText: "Vacuum the couch" }).locator("[data-action=session-tick]").click();
  await expect(/1\/3/, "ticked in session");
  await card.locator(".session .row", { hasText: "Wipe out the fridge" }).locator("[data-action=session-remove]").click();
  await expect(/1\/2/, "removed from session");
  await shot("10-session");
  // BR-UI-04: fill a session from the jobs list, and from a job's details.
  await card.locator(".session", { hasText: "Saturday morning" }).locator("[data-action=list-pick]").click();
  await expect(/Adding to Saturday morning · 2 jobs/, "picking from the list");
  if (await card.locator("#body .session").count()) throw new Error("session panels shown while picking");
  await row("Clear the gutters").locator("[data-action=list-add]").click();
  await expect(/Adding to Saturday morning · 3 jobs/, "added from the list");
  await row("Clear the gutters").locator("[data-action=list-remove]").waitFor();
  await shot("10b-add-from-list");
  await row("Clear the gutters").locator("[data-action=list-remove]").click();
  await expect(/Adding to Saturday morning · 2 jobs/, "taken out from the list");
  await row("Clear the gutters").locator(".main").click();
  await click('#dlg [data-action=add-to-session]');
  await expect(/Added to Saturday morning/, "added from the details");
  await expect(/Take out of Saturday morning/, "details offer taking it out");
  await click("#dlg [data-action=session-remove]");
  await expect(/Add to\s*＋ Saturday morning/, "taken out from the details");
  await click("#dlg [data-action=close]");
  await click("[data-action=list-pick-done]");
  await expect(/1\/2/, "back to the session");
  // A second session: jobs in the first can't be picked again.
  await click("#new-session");
  await click("#s-time [data-min='']");
  await click("#dlg [data-action=session-save]");
  await expect(/Add to Session /, "second session picker");
  await expect(/in Saturday morning/, "shows which session a job is in");
  if (!(await card.locator("#dlg .row", { hasText: "Clean the windows" }).locator("[data-action=session-toggle]").isDisabled()))
    throw new Error("a job in another session can be picked");
  await click("#dlg [data-action=close]");
  await expect(/no time limit/, "no limit");
  await card.locator(".session", { hasText: "Saturday morning" }).locator("[data-action=session-end]").click();
  await expect(/Saturday morning ended · 1 done · 1 back on the list/, "ended");
  await shot("11-session-ended");

  // ------------------------------------------------ 0.6.0: one person's jobs, once-off jobs
  // BR-UI-01: one person's card.
  await mount({ owner: "person.alex", show: "regular" });
  await expect(/Alex's jobs/, "owner title");
  await expect(/Change the sheets/, "Alex's job shown");
  if (/Clean the shower screen/.test(await text())) throw new Error("someone else's job shown");
  if (await row("Clear the gutters").count()) throw new Error("unowned job shown without include_unowned");
  await click("[data-action=new-job]");
  if ((await card.locator("#f-owner").inputValue()) !== "person.alex") throw new Error("new job not preset to Alex");
  await card.locator("#f-name").fill("Fix the gate");
  await click("#f-kind [data-kind=once]");
  if (await card.locator("#f-often").isVisible()) throw new Error("how often shown for a once-off job");
  if (await card.locator("#f-raised").isVisible()) throw new Error("needs doing now shown for a once-off job");
  await save("once-off");
  await expect(/Added today/, "once-off added");
  await row("Fix the gate").locator("[data-action=done]").click();
  await expect(/Done today · goes in 7 days/, "once-off done");
  await shot("12-one-persons-jobs");
  await click("[data-action=filter-toggle]");
  if (await card.locator("select[data-key=owner]").count()) throw new Error("person filter shown on one person's tab");
  await click("[data-action=filter-toggle]");

  // ------------------------------------------------ 0.9.0: room sessions (BR-SES-12..17)
  await mount({ show: "rooms" });
  await expect(/No room sessions/, "no room sessions");
  await click("#body [data-action=new-session]");
  await expect(/New room session/, "room session sheet");
  if ((await card.locator("#s-room").inputValue()) === "") throw new Error("room not preset");
  await card.locator("#s-room").selectOption({ label: "Lounge" });
  await click("#dlg [data-action=session-save]");
  await expect(/Stays open/, "room session shown");
  await card.locator("#task-name").fill("Hang the mirror");
  await card.locator("#task-name").press("Enter");
  await expect(/Hang the mirror/, "typed task added");
  await card.locator(".session .row", { hasText: "Hang the mirror" }).locator("[data-action=session-tick]").click();
  await expect(/1\/1/, "ticked");
  await shot("13-room-session");
  await click("[data-action=session-end]");
  await expect(/Tap again to end/, "ending a room session asks first");
  await mount({ owner: "person.alex", include_unowned: true, show: "regular" });
  await row("Clear the gutters").waitFor(); // unowned included

  // BR-UI-17: the next job in one row; ↻ another; ▶ starts its timer; ✓ marks it done.
  await mount({ show: "suggest" });
  await expect(/Next/, "a job suggested");
  if (await card.locator(".top").isVisible()) throw new Error("header on the suggest card");
  await shot("14-suggest");
  const first = await card.locator(".sg-main").getAttribute("data-id");
  if (await card.locator("[data-action=suggest-next]").count()) {
    await click("[data-action=suggest-next]");
    if ((await card.locator(".sg-main").getAttribute("data-id")) === first) throw new Error("Another showed the same job");
  }
  await click("[data-action=suggest-start]");
  await expect(/Timer started/, "started from the suggestion");
  await expect(/Mark done · <1 min/, "its details open with the timer running");
  await click("#dlg [data-action=timer-cancel]");
  // A job in an open session comes first, due or not, saying which session; ✓ ticks it off there.
  const keep = ["Clear the gutters", "Clean the windows", "Wipe out the fridge", "Vacuum the couch"];
  const pickId = await card.evaluate((el, keep) => el._data.jobs.find((j) => !["due", "needed", "in_progress"].includes(j.status) && !j.stage_count && !keep.includes(j.name))?.id, keep);
  if (!pickId) throw new Error("no job that isn't due to put in a session");
  await card.evaluate((el, id) => el._call("start_session", { name: "Quick tidy", jobs: [id] }), pickId);
  await mount({ show: "suggest" });
  await expect(/Next[\s\S]*📋 In Quick tidy/, "the session's job suggested first");
  if ((await card.locator(".sg-main").getAttribute("data-id")) !== pickId) throw new Error("session job not first");
  await shot("14b-suggest-session");
  await click(".sg-b.ok");
  await expect(/✓ /, "done from the suggestion");
  await page.waitForFunction((id) => document.querySelector("household-management-card").shadowRoot.querySelector(".sg-main")?.dataset.id !== id, pickId);
  if (!(await card.evaluate((el) => el._data.sessions.find((x) => x.name === "Quick tidy").jobs[0].done))) throw new Error("not ticked in its session");
  await card.evaluate((el) => el._call("end_session", { session: el._data.sessions.find((x) => x.name === "Quick tidy").id }));

  console.log(JSON.stringify({ ok: true, errors }));
  await browser.close();
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String(e && e.stack || e) }));
  process.exit(1);
});
