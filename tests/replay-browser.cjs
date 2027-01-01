"use strict";
// Optional Playwright check. Run with the same local setup as audit-browser.cjs.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const api = require("../docs/replay-core.js");
const packed = process.argv.includes("--packed");
const base = pathToFileURL(path.resolve(__dirname,
  packed ? "../artifacts/OfferWatch-Replay.html" : "../docs/replay.html"));
const allowed = packed ? new Set([base.href]) :
  new Set(["replay.html", "replay-ui.js", "replay-data.js", "replay-core.js", "audit-core.js", "site.css", "replay.css", "offer.js", "offer-ui.js"]
  .map(name => new URL(name, base).href));

async function download(page, button, name) {
  const [item] = await Promise.all([page.waitForEvent("download"), page.click(button)]);
  assert.equal(item.suggestedFilename(), name);
  const result = JSON.parse(fs.readFileSync(await item.path(), "utf8"));
  await item.delete();
  return result;
}

async function layouts(page, widths) {
  for (const width of widths) {
    await page.setViewportSize({width, height:800});
    const overflow = await page.evaluate(() => {
      const elements = document.querySelectorAll("html, #plot, #gate, #reasons, #player, #summary .white, #input");
      return [...elements].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.id || e.tagName);
    });
    assert.deepEqual(overflow, [], "overflow at " + width + " px in " + overflow);
  }
}

async function check(browser, lang) {
  const errors = [];
  const context = await browser.newContext({offline:true, serviceWorkers:"block",
    locale:lang === "en" ? "ko-KR" : "en-US"});
  context.on("request", req => {
    const url = new URL(req.url());
    url.search = "";
    if (!allowed.has(url.href) && url.protocol !== "blob:") errors.push(url.href);
  });
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  page.on("pageerror", err => errors.push(err.message));
  page.on("console", msg => { if (msg.type() === "error") errors.push(msg.text()); });
  await page.goto(base.href + "?lang=" + lang);
  assert.equal(await page.getAttribute("html", "lang"), lang);
  if (packed) assert.equal(await page.locator('a:not([href^="#"])').count(), 0);
  else assert.equal(await page.getAttribute("nav .back", "href"), "index.html?lang=" + lang);
  const exported = () => download(page, "#export", "offerwatch-replay.json");
  assert.deepEqual(await exported(), api.replay(api.sample));
  assert.deepEqual(await download(page, "#template", "offerwatch-example.json"), api.sample);
  assert.match(await page.locator("#metrics tr:first-child").textContent(), /57\.1%/);
  await layouts(page, [1440, 1024, 950, 796, 795, 670, 541, 540, 390, 360, 320]);
  await page.click("#inspect");
  assert.equal(await page.inputValue("#pick"), "6");
  assert.equal(await page.locator("#plot .point.invalid").count(), 2);
  await page.click("#edge");
  assert.equal(await page.inputValue("#pick"), "1");
  assert.equal(await page.inputValue("#delay"), "25");
  assert.deepEqual(await exported(), api.replay(api.sample, 25));
  assert.equal(await page.locator("#plot .point").count(), 1);
  assert.equal(await page.locator("#reasons .miss").count(), 1);
  await page.press("#range", "ArrowLeft");
  assert.equal(await page.inputValue("#delay"), "24");
  assert.equal(await page.locator("#plot .point.hit").count(), 2);
  await page.selectOption("#pick", "8");
  assert.equal(await page.locator("#plot .read").count(), 0);
  await page.selectOption("#pick", "9");
  assert.equal(await page.locator("#reasons .unknown").count(), 1);
  await page.selectOption("#pick", "10");
  assert.match(await page.textContent("#plot"), /135 → 159/);
  await page.click("#lang");
  assert.notEqual(await page.getAttribute("html", "lang"), lang);
  assert.equal(await page.inputValue("#pick"), "10");
  await page.click("#lang");
  for (const [key, count, valid, invalid] of [
    ["markup", 11, 2, 3], ["qwen3-0.6b", 24, 6, 14], ["qwen3-1.7b", 24, 6, 14], ["catalog", 2, 1, 0]
  ]) {
    await page.selectOption("#preset", key);
    assert.equal(await page.locator("#pick option").count(), count);
    const data = JSON.parse(await page.inputValue("#raw"));
    if (key === "markup") {
      assert.deepEqual(await download(page, "#template", "offerwatch-example.json"), data);
    }
    const expected = api.replay(data);
    assert.deepEqual([expected.after.hit, expected.after.invalid], [valid, invalid]);
    const metrics = await page.locator("#metrics td:last-child").allTextContents();
    assert.deepEqual(metrics.map(n => parseInt(n, 10)), [valid, expected.after.timely,
      expected.after.miss, invalid, expected.after.quiet]);
    assert.equal(await page.isVisible("#gate.pass"), key === "catalog");
    assert.equal(await page.isVisible("#edge"), false);
    if (key.startsWith("qwen3-")) {
      assert.match(await page.textContent("#provenance"), /60/);
      assert.equal(await page.locator("#reasons small").count(), 2);
      await page.fill("#delay", "60");
      assert.equal(await page.locator("#plot .point").count(), 0);
    }
    await layouts(page, [796, 320]);
  }
  await page.selectOption("#preset", "demo");

  async function stale() {
    assert.equal(await page.isVisible("#summary"), false);
    assert.equal(await page.isDisabled("#export"), true);
    assert.equal(await page.locator("#plot .rail, #metrics tr").count(), 0);
  }
  await page.fill("#delay", "86401");
  await stale();
  const originalOption = await page.locator("#pick option").first().textContent();
  await page.click("#lang");
  assert.notEqual(await page.locator("#pick option").first().textContent(), originalOption);
  await page.click("#lang");
  await page.fill("#delay", "86400");
  assert.deepEqual(await exported(), api.replay(api.sample, 86400));
  await page.fill("#delay", "15");
  await page.click("#editor summary");
  for (const bad of ["[", "{}", '[{"secret":"private-value"}]', JSON.stringify([api.sample[0],api.sample[0]])]) {
    await page.fill("#raw", bad);
    await stale();
    await page.click("#run");
    await stale();
    assert.doesNotMatch(await page.textContent("#state"), /private-value/);
    assert.equal(await page.getAttribute("#raw", "aria-invalid"), "true");
  }
  const load = buffer => page.setInputFiles("#file", {name:"private.json", mimeType:"application/json", buffer});
  await load(Buffer.alloc(api.limit + 1));
  await stale();
  assert.match(await page.textContent("#state"), /1 MiB/);
  await load(Buffer.from([0xff,0xfe]));
  await page.waitForFunction(() => document.getElementById("state").textContent.includes("UTF-8"));
  await stale();
  const clean = [{...api.sample[0], id:"private-value"}, api.sample[3]];
  await load(Buffer.from(JSON.stringify(clean)));
  await page.waitForSelector("#gate.pass");
  assert.deepEqual(await exported(), api.replay(clean));
  assert.doesNotMatch(await page.textContent("#player"), /private-value|690000|KRW/);
  await page.selectOption("#preset", "markup");
  await page.selectOption("#preset", "local");
  assert.deepEqual(await exported(), api.replay(clean));
  assert.deepEqual(await download(page, "#template", "offerwatch-example.json"), api.sample);
  const large = Array.from({length:1000}, (_, i) => ({...api.sample[0], id:"r"+i}));
  await page.fill("#raw", JSON.stringify(large));
  await page.click("#run");
  await page.selectOption("#pick", "1000");
  await layouts(page, [320, 540, 796, 1280]);
  await page.click("#clear");
  await stale();
  await page.click("#reset");
  assert.deepEqual(await exported(), api.replay(api.sample));
  await page.goto(base.href + "?lang=" + lang + "&sample=qwen3-1.7b");
  assert.equal(await page.inputValue("#preset"), "qwen3-1.7b");
  assert.equal((await exported()).before.hit, 6);
  assert.deepEqual(errors, []);
  await context.close();
  console.log("PASS", lang, "layout, five datasets, expiry, consent, missing evidence, editing, downloads and 1,000 requests");
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("Offline Chromium", browser.version());
    for (const lang of ["en", "ko"]) await check(browser, lang);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
