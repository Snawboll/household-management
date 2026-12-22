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

  console.log(JSON.stringify({ ok: true, errors }));
  await browser.close();
})().catch((e) => {
  console.log(JSON.stringify({ ok: false, error: String(e && e.stack || e) }));
  process.exit(1);
});
