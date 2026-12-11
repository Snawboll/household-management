// Drives the jobs card against a live HA. Usage: node drive.js BASE TOKEN OUTDIR CARD_JS
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const [base, token, out, cardJs] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 400, height: 860 }, deviceScaleFactor: 2, hasTouch: true });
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
    throw new Error(`Expected ${re} (${label}). Card says: ${(await text()).slice(0, 600)}`);
  };
  const row = (name) => card.locator(".row", { hasText: name });

  // Jobs are grouped by room by default, in area name order, "No room" last (BR-JOB-05).
  await expect(/By room/, "loaded");
  await expect(/No room/, "no-room group");
  const heads = await card.evaluate((el) => [...el.shadowRoot.querySelectorAll("#body .ghead")].map((h) => h.firstChild.textContent.trim()));
  if (heads.slice(0, 4).join("|") !== "Bathroom|Kitchen|Main bedroom|No room") throw new Error("room groups out of order: " + heads.join("|"));
  const injected = await card.evaluate((el) => !!el.shadowRoot.querySelector("#body b"));
  if (injected) throw new Error("HTML injection: a job name rendered as markup");
  await shot("1-jobs-by-room");

  // The 0.4.0 view is one tap away.
  await click("[data-action=view][data-view=due]");
  await expect(/Due now/, "due view");
  await expect(/1 day overdue/, "sheets overdue");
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
  await click("#dlg [data-action=save-job]");
  await expect(/Added Vacuum the couch/, "job added");
  await expect(/📝 Lift the cushions out first/, "job note shown");
  await expect(/Fortnightly · ~15 min/, "estimate shown");

  // An ad hoc job: no schedule, raised when it's added (BR-ADHOC-01, BR-ADHOC-03).
  await click("[data-action=new-job]");
  await card.locator("#f-name").fill("Clean the windows");
  await click("#f-kind [data-kind=adhoc]");
  if (await card.locator("#f-often").isVisible()) throw new Error("how often still shown for an ad hoc job");
  if (!(await card.locator("#f-raised").isChecked())) throw new Error("a new ad hoc job should start raised");
  await card.locator("#f-est").fill("45");
  await card.locator("#f-room").selectOption({ label: "Lounge" });
  await shot("2c-new-adhoc-job");
  await click("#dlg [data-action=save-job]");
  await expect(/Added Clean the windows/, "ad hoc job added");
  await expect(/Raised today · Ad hoc · ~45 min/, "raised, with estimate");
  await shot("2d-adhoc-raised");
  await row("Clean the windows").locator("[data-action=done]").click();
  await expect(/Not needed · done today/, "idle after done, still listed");
  if (!(await row("Clean the windows").locator("[data-action=raise]").count())) throw new Error("no raise control on an idle ad hoc job");
  await shot("2e-adhoc-idle");
  await row("Clean the windows").locator("[data-action=raise]").click();
  await expect(/Clean the windows raised/, "raise toast");
  await expect(/Raised today · Ad hoc/, "raised again");
  if (await row("Clean the windows").locator("[data-action=raise]").count()) throw new Error("raise control still shown on a raised job");

  // Rooms: plan the Lounge by picking from its list.
  await expect(/Plan the Bathroom/, "suggests a room");
  await card.locator("select[data-change=pick-room]").selectOption({ label: "Lounge" });
  await expect(/Planning/, "planning");
  await expect(/has no tasks yet/, "empty list");
  await click("[data-action=start]");
  await expect(/No tasks selected/, "start needs a task picked");
  await shot("2b-start-needs-a-task");
  for (const t of ["Wipe the skirting boards", "Wash the cushion covers", "Dust the shelves"]) {
    await card.locator("#task-name").fill(t);
    await card.locator("#task-name").press("Enter");
    await expect(new RegExp(t), "task added");
  }
  await expect(/Planning · 3 picked/, "all three picked");
  if (/No tasks selected/.test(await text())) throw new Error("error still shown after picking");
  if (await card.locator("#body #task-name").inputValue()) throw new Error("add box not cleared after adding");
  await card.locator(".row", { hasText: "Dust the shelves" }).locator("[data-action=pick]").click();
  await expect(/Planning · 2 picked/, "one unpicked");
  await shot("3-room-planning");
  await click("[data-action=start]");
  await expect(/Started today/, "started, no deadline");
  await expect(/0\/2/, "progress");
  // New ideas wait for next time; the project doesn't change.
  await card.locator("#task-name").fill("Clean the windows");
  await card.locator("#task-name").press("Enter");
  await expect(/Saved for the Lounge's next turn/, "saved for next time");
  if (await card.locator("#body #task-name").inputValue()) throw new Error("add box not cleared after saving for next time");
  await expect(/0\/2/, "still two");
  // Reword a task under way; it can't be deleted while it's part of the project.
  await card.locator(".room .main", { hasText: "Wash the cushion covers" }).click();
  await expect(/Edit task/, "task sheet");
  if (await card.locator("#dlg [data-action=delete-task]").count()) throw new Error("delete offered for a locked task");
  await card.locator("#t-name").fill("Wash the couch cushion covers");
  await card.locator("#t-note").fill("Cold wash, then air dry\nZips closed");
  await click("#dlg [data-action=save-task]");
  await expect(/Wash the couch cushion covers/, "renamed");
  await expect(/📝 Cold wash, then air dry/, "note shown under the task");
  await card.locator(".room .tick").first().click();
  await expect(/1\/2/, "ticked");
  await shot("4-room-active");
  // Finishing asks first.
  await click("[data-action=finish]");
  await expect(/Finish the Lounge\?/, "confirm sheet");
  await expect(/clocks restart/, "done list");
  await expect(/Not done/, "not-done list");
  await shot("5-finish-confirm");
  await click("#dlg [data-action=close]");
  await expect(/1\/2/, "still on the Lounge after 'Not yet'");
  await click("[data-action=finish]");
  await click("#dlg [data-action=finish-confirm]");
  await expect(/Lounge finished/, "finished");
  await expect(/Planning/, "moved on");
  // Another room's list can be added to any time.
  await card.locator(".row", { hasText: "Kitchen" }).locator("[data-action=room-sheet]").click();
  await expect(/Never had a room project/, "room sheet");
  await card.locator("#dlg #task-name").fill("Clean the oven");
  await card.locator("#dlg #task-name").press("Enter");
  await expect(/Added to the Kitchen/, "added to another room");
  await shot("6-room-sheet");
  await click("#dlg [data-action=close]");
  await click("[data-action=toggle-past]");
  await expect(/1 done · 1 not done/, "past room listed");
  await click("[data-action=past-room]");
  await expect(/✗ Wash the couch cushion covers/, "not done shown");
  await shot("7-past-room");

  // ------------------------------------------------ 0.6.0: sessions (BR-SES)
  const mount = (config) => page.evaluate(async ([b, t, c]) => {
    document.body.innerHTML = "";
    const el = document.createElement("household-management-card");
    el.setConfig(c);
    el.hass = await window.makeHass(b, t);
    document.body.appendChild(el);
  }, [base, token, config]);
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
  await mount({ owner: "person.kelsie", show: "regular" });
  await expect(/Kelsie's jobs/, "owner title");
  await expect(/Change the sheets/, "Kelsie's job shown");
  if (/Clean the shower screen/.test(await text())) throw new Error("someone else's job shown");
  if (/Clear the gutters/.test(await text())) throw new Error("unowned job shown without include_unowned");
  await click("[data-action=new-job]");
  if ((await card.locator("#f-owner").inputValue()) !== "person.kelsie") throw new Error("new job not preset to Kelsie");
  await card.locator("#f-name").fill("Fix the gate");
  await click("#f-kind [data-kind=once]");
  if (await card.locator("#f-often").isVisible()) throw new Error("how often shown for a once-off job");
  if (await card.locator("#f-raised").isVisible()) throw new Error("needs doing now shown for a once-off job");
  await click("#dlg [data-action=save-job]");
  await expect(/Added today · Once-off/, "once-off added");
  await row("Fix the gate").locator("[data-action=done]").click();
  await expect(/Done today · goes in 7 days/, "once-off done");
  await shot("12-kelsies-jobs");
  await mount({ owner: "person.kelsie", include_unowned: true, show: "regular" });
  await expect(/Clear the gutters/, "unowned included");

  console.log(JSON.stringify({ ok: true, errors }));
  await browser.close();
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String(e && e.stack || e) }));
  process.exit(1);
});
