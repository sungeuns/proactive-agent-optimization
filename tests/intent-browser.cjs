"use strict";
// Optional offline test. Use Playwright as outlined in research/bindings.md.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const base = pathToFileURL(path.resolve(__dirname, "../docs/intent.html"));
const files = ["intent.html", "site.css", "intent.css", "intent-data.js", "intent.js"];
const allowed = new Set(files.map(f => new URL(f, base).href));
const rows = fs.readFileSync(path.resolve(__dirname, "../examples/requests-transfer.jsonl"), "utf8")
  .trim().split("\n").map(line => JSON.parse(line));

async function run(browser, ko) {
  const context = await browser.newContext({offline:true, serviceWorkers:"block", locale:ko ? "en-US" : "ko-KR"});
  const errors = [];
  context.on("request", req => {
    const url = new URL(req.url());
    url.search = "";
    if (!allowed.has(url.href)) errors.push(url.href);
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", msg => { if (msg.type() === "error") errors.push(msg.text()); });
  await page.goto(base.href + (ko ? "?lang=ko" : ""));
  const lang = ko ? "ko" : "en";
  assert.equal(await page.locator("html").getAttribute("lang"), lang);
  const text = id => page.locator("#" + id).textContent();
  for (const width of [1440,1080,820,796,768,646,540,390,360,320]) {
    await page.setViewportSize({width,height:900});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
  }
  for (const model of ["qwen3-0.6b","qwen3-1.7b"]) {
    const report = require("../results/guard-" + model + ".json");
    const {before,after,screened,fixed,regressed} = report.transfer;
    await page.selectOption("#model", model);
    await page.selectOption("#language","all");
    await page.selectOption("#filter","all");
    const scores = ["correct","false_watch","missed_stop"].flatMap(k => [before[k], after[k]]);
    assert.deepEqual((await page.locator("#scores b").allTextContents()).map(Number), scores);
    assert.equal(await text("message"), rows[0].message);
    await page.locator("#next").press("Enter");
    assert.equal(await text("message"), rows[1].message);
    await page.click("#prev");
    assert.equal(await text("message"), rows[0].message);
    for (const [filter,count] of [["gain",fixed],["loss",regressed],["false",after.false_watch],["miss",after.missed_stop]]) {
      await page.selectOption("#filter", filter);
      assert.equal(await text("counter"), (count ? 1 : 0) + " / " + count);
      if (!count) continue;
      const message = await text("message");
      const idx = rows.findIndex(r => r.message === message);
      const expected = rows[idx].expected;
      const shown = await page.locator("#labels dd").allTextContents();
      assert.deepEqual(shown.map(v => v.split(" ")[0]), [expected, report.labels[idx], screened[idx]]);
      if (filter === "gain") assert.ok(expected !== report.labels[idx] && expected === screened[idx]);
      if (filter === "loss") assert.ok(expected === report.labels[idx] && expected !== screened[idx]);
    }
    await page.selectOption("#filter", "all");
    await page.selectOption("#language", "en");
    assert.equal(await text("counter"), "1 / 32");
    assert.equal(await page.locator("#message").getAttribute("lang"), "en");
  }
  await page.click("#lang");
  assert.equal(await page.locator("html").getAttribute("lang"), ko ? "en" : "ko");
  assert.equal(await text("counter"), "1 / 32");
  await context.close();
  assert.deepEqual(errors, []);
  console.log("PASS", lang, "10 widths, 2 models, scores, language filters, corrections, regressions and navigation");
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    console.log("Offline Chromium",browser.version());
    for (const ko of [false,true]) await run(browser,ko);
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode = 1;});
