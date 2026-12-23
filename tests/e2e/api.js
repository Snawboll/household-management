// The card API v1 (docs/CARD_API.md, BR-API-01..05), as another card would use it.
// Usage: node api.js BASE TOKEN OUTDIR CARD_JS [TIME_ZONE]
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");
const [base, token, out, cardJs, timezoneId] = process.argv.slice(2);
if (timezoneId) process.env.TZ = timezoneId;

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 400, height: 860 }, deviceScaleFactor: 2, hasTouch: true, ...(timezoneId ? { timezoneId } : {}) });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text()));
  try {
    await page.goto(base + "/api/");
    await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width">
      <style>body{margin:0;padding:8px;background:#f3f4f6;font-family:Roboto,system-ui,sans-serif;
        --primary-color:#03a9f4;--card-background-color:#fff;--secondary-background-color:#eef1f4;
        --primary-text-color:#212121;--secondary-text-color:#727272;--divider-color:#e0e0e0;--success-color:#43a047;--error-color:#db4437;--warning-color:#f59e0b}
        /* A card that clips and contains its content, as dashboard cards may. */
        .other{display:grid;grid-template-columns:1fr 1fr;gap:8px;background:#fff;border-radius:12px;padding:8px;overflow:hidden;contain:paint;transform:translateZ(0)}</style>
      </head><body></body></html>`);
    await page.addScriptTag({ content: fs.readFileSync(path.join(__dirname, "hass_shim.js"), "utf8") });
    await page.addScriptTag({ content: fs.readFileSync(cardJs, "utf8") });
    const shot = async (name) => {
      await page.waitForTimeout(250);
      await page.screenshot({ path: path.join(out, name + ".png"), fullPage: true });
    };
    const ids = await page.evaluate(async ([b, t]) => {
      window.hass = await window.makeHass(b, t);
      let subs = 0;
      const sub = window.hass.connection.subscribeMessage;
      window.hass.connection.subscribeMessage = (...a) => { subs++; return sub(...a); };
      window.subCount = () => subs;
      const r = await window.hass.connection.sendMessagePromise({ type: "household_management/subscribe" });
      return r;
    }, [base, token]).catch(() => null);
    void ids;

    // BR-API-01: what another card checks before using the API.
    const ok = await page.evaluate(() => {
      const T = customElements.get("household-job-tile");
      return !!T && Math.floor(Number(T.apiVersion)) === 1 && typeof T.openJob === "function";
    });
    if (!ok) throw new Error("household-job-tile API v1 not offered");

    // Job ids come from the sensors (the job_id attribute); here, from the test.
    const jobs = JSON.parse(fs.readFileSync(path.join(out, "api-jobs.json"), "utf8"));
    await page.evaluate((jobs) => {
      window.events = [];
      const box = document.createElement("div");
      box.className = "other";
      box.addEventListener("household-job-action", (e) => window.events.push(e.detail));
      for (const [name, attrs] of [["Mop", { actions: "snooze", "snooze-days": "1" }], ["Water plants", { variant: "routine", actions: "snooze" }],
        ["Fix tap", { actions: "snooze" }], ["Gone", {}]]) {
        const el = document.createElement("household-job-tile");
        el.setAttribute("job-id", jobs[name] || "no-such-job");
        for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
        el.dataset.name = name;
        box.appendChild(el);
      }
      document.body.appendChild(box);
      for (const el of box.children) el.hass = window.hass;
    }, jobs);
    const tile = (name) => page.locator(`household-job-tile[data-name="${name}"]`);
    const until = async (fn, label) => {
      for (let i = 0; i < 50; i++) {
        if (await page.evaluate(fn)) return;
        await page.waitForTimeout(100);
      }
      throw new Error(`Timed out: ${label}`);
    };
    await until(() => [...document.querySelectorAll("household-job-tile")].filter((t) => t.shadowRoot.querySelector(".rt")).length === 3, "three tiles drawn");
    // BR-API-02: an unknown job is marked missing and draws nothing; all tiles share one subscription.
    if (!(await tile("Gone").evaluate((el) => el.hasAttribute("missing") && !el.shadowRoot.querySelector(".rt")))) throw new Error("missing job drew something");
    if ((await page.evaluate(() => window.subCount())) !== 1) throw new Error(`tiles opened ${await page.evaluate(() => window.subCount())} subscriptions`);
    // Snooze shows only where asked and there's a due date (not on an idle ad hoc job, which has Raise).
    if (!(await tile("Mop").locator(".snooze").count())) throw new Error("no Snooze on Mop");
    if (await tile("Fix tap").locator(".snooze").count()) throw new Error("Snooze on a job with no due date");
    if (!(await tile("Fix tap").locator("[data-action=raise]").count())) throw new Error("no Raise on an idle ad hoc job");
    if (!(await tile("Water plants").evaluate((el) => !!el.shadowRoot.querySelector(".strip.routines .rt")))) throw new Error("routine variant not drawn as a routine");
    await shot("30-api-tiles");

    // BR-API-03: Snooze snoozes by snooze-days, with start then done.
    await tile("Mop").locator(".snooze").click();
    await until(() => window.events.some((e) => e.action === "snooze" && e.phase === "done"), "snooze done event");
    let ev = await page.evaluate(() => window.events.splice(0));
    if (JSON.stringify(ev.map((e) => e.phase)) !== '["start","done"]' || ev[0].action !== "snooze") throw new Error(`events ${JSON.stringify(ev)}`);
    await until(() => /snoozed 1 day/.test(document.querySelector("household-job-host")?.shadowRoot.textContent || ""), "snooze message");

    // The tick: done, then the Raise button.
    await tile("Water plants").locator("[data-action=done]").click();
    await until(() => window.events.some((e) => e.action === "done" && e.phase === "done"), "done event");
    await tile("Fix tap").locator("[data-action=raise]").click();
    await until(() => window.events.some((e) => e.action === "raise" && e.phase === "done"), "raise event");
    ev = await page.evaluate(() => window.events.splice(0));
    if (ev.some((e) => e.phase === "error")) throw new Error(`error events ${JSON.stringify(ev)}`);

    // BR-API-04: the name opens the Jobs tab's details sheet, outside the card that clips.
    await tile("Mop").locator(".main").click();
    const host = page.locator("household-job-host");
    await until(() => /Usually done by|Next due/i.test(document.querySelector("household-job-host").shadowRoot.getElementById("dlg").textContent), "details open");
    await shot("31-api-details");
    await host.locator("[data-action=edit-job]").click();
    await until(() => !!document.querySelector("household-job-host").shadowRoot.getElementById("f-name"), "edit opens");
    await host.locator("[data-action=close]").first().click().catch(() => {});
    await page.evaluate(() => document.querySelector("household-job-host")._closeSheet());
    await shot("32-api-after");

    // BR-API-05: openJob without a tile: true for a job, false for none.
    const r = await page.evaluate(async (id) => {
      const T = customElements.get("household-job-tile");
      return [await T.openJob(window.hass, id), await T.openJob(window.hass, "no-such-job")];
    }, jobs["Fix tap"]);
    if (JSON.stringify(r) !== "[true,false]") throw new Error(`openJob gave ${JSON.stringify(r)}`);
    await until(() => /Fix tap/.test(document.querySelector("household-job-host").shadowRoot.getElementById("dlg").textContent), "openJob opened Fix tap");

    console.log(JSON.stringify({ ok: true, errors }));
  } catch (err) {
    console.log(JSON.stringify({ ok: false, error: String(err?.stack || err), errors }));
  } finally {
    await browser.close();
  }
})();
