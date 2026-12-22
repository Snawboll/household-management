// Drives the card with optional features switched on (BR-FEAT). drive.js covers them off.
// Usage: node features.js BASE TOKEN OUTDIR CARD_JS [TIME_ZONE]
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
  await page.goto(base + "/api/");
  await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width">
    <style>body{margin:0;padding:8px;background:#f3f4f6;font-family:Roboto,system-ui,sans-serif;
      --primary-color:#03a9f4;--card-background-color:#fff;--secondary-background-color:#eef1f4;
      --primary-text-color:#212121;--secondary-text-color:#727272;--divider-color:#e0e0e0;--success-color:#43a047;--error-color:#db4437;--warning-color:#f59e0b}
      ha-card{display:block;background:var(--card-background-color);border-radius:12px;box-shadow:0 1px 3px rgba(0,0,0,.15)}</style>
    </head><body></body></html>`);
  await page.addScriptTag({ content: fs.readFileSync(path.join(__dirname, "hass_shim.js"), "utf8") });
  await page.addScriptTag({ content: fs.readFileSync(cardJs, "utf8") });
  const card = page.locator("household-management-card");
  const mount = (config) => page.evaluate(async ([b, t, c]) => {
    document.body.innerHTML = "";
    const el = document.createElement("household-management-card");
    el.setConfig(c);
    el.hass = await window.makeHass(b, t);
    document.body.appendChild(el);
  }, [base, token, config]);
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
    throw new Error(`Expected ${re} (${label}). Card says: …${(await text()).replace(/\s+/g, " ").slice(-800)}`);
  };

  // BR-FEAT-04: Feedback in the header while a feature is on: pick it, write, save.
  await mount({});
  await expect(/By room/, "loaded");
  await click("#feedback");
  await expect(/Feedback[\s\S]*Demo[\s\S]*Feature switches/, "the feedback sheet lists the features that are on");
  await card.locator("#f-feedback").fill("Handy so far");
  await shot("20-feedback");
  await click("[data-action=feedback-save]");
  await expect(/Thanks, noted/, "saved");
  await click("#feedback");
  await click('[data-action=feedback-pick][data-feature="Feature switches"]');
  await card.locator("#f-feedback").fill("Easy to find");
  await click("[data-action=feedback-save]");
  await expect(/Thanks, noted/, "saved again");

  // BR-UNDO-04: a Done says Undo for a few seconds, and the details offer it for a day.
  const tile = card.locator('#body .rt[data-job="Mop"]');
  await tile.locator("[data-action=done]").click();
  await expect(/✓ Mop · next[\s\S]*Undo/, "the done toast offers Undo");
  await shot("21-undo-toast");
  await click(".toast-undo");
  await expect(/Mop isn't done after all/, "undone from the toast");
  await expect(/Due today/, "Mop due again");
  await tile.locator("[data-action=done]").click();
  await expect(/✓ Mop/, "done again");
  await tile.locator(".main").click();
  await expect(/↩ Undo done/, "the details offer Undo done");
  await shot("22-undo-details");
  await click("#dlg [data-action=undo-done]");
  await expect(/Mop isn't done after all/, "undone from the details");
  if (await card.locator("#dlg [data-action=undo-done]").count()) throw new Error("Undo done still offered after undoing");
  await click("#dlg [data-action=close]");

  // BR-SCHED-02: the editor's schedule choices. BR-SEASON-01/03: months, and "Back in" on the tile.
  await tile.locator(".main").click();
  await click("#dlg [data-action=edit-job]");
  await card.locator("#f-rule").selectOption("weekly");
  if (!(await card.locator("#f-days").isHidden())) throw new Error("Days still shown for a weekly schedule");
  await click('#f-days-of-week [data-day="TU"]');
  const next = (new Date().getMonth() + 1) % 12 + 1; // next month, so it's out of season now
  await click(`#f-months [data-month="${next}"]`);
  await shot("23-schedule-editor");
  await click("#dlg [data-action=save-job]");
  await expect(/Saved/, "saved with a schedule");
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  await expect(new RegExp(`Back in ${MONTHS[next - 1]}`), "out of season on the tile");
  await tile.locator(".main").click();
  await expect(new RegExp(`Every Tue[\\s\\S]*${MONTHS[next - 1]} only`), "the details show the schedule and season");
  await shot("24-schedule-details");
  await click("#dlg [data-action=close]");

  console.log(JSON.stringify({ ok: true, errors }));
  await browser.close();
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String(e && e.stack || e) }));
  process.exit(1);
});
