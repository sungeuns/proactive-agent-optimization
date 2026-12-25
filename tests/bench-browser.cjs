"use strict";
// Optional offline check. Use the Playwright setup in research/bindings.md.
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const {holdout} = require("../results/field.json");
const start = pathToFileURL(path.resolve(__dirname, "../docs/bench.html"));
const files = ["bench.html", "bench.js", "bench-data.js", "site.css", "bench.css"];
const allowed = new Set(files.map(name => new URL(name, start).href));
const widths = [1440, 1081, 1024, 961, 960, 820, 796, 768, 721, 720, 540, 412, 390, 375, 360, 320];
const fmt = n => n.toLocaleString("en-US");
const pct = (n, d) => d ? (100 * n / d).toFixed(1) + "%" : "—";

async function verifyPolicies(page, source, unit) {
  const records = await page.locator("#policies tbody tr").evaluateAll(rows =>
    rows.map(row => [
      row.dataset.policy, ...[...row.querySelectorAll(".coverage b, td[data-label], .load span, .load b")]
        .map(el => el.textContent)
    ]));
  assert.deepEqual(records, Object.entries(source).map(([id, r]) => {
    const requests = n => unit === "total" ? fmt(n) : (n / r.n).toFixed(2);
    return [id, pct(r.hits, r.eligible), fmt(r.misses), fmt(r.alerted_controls), fmt(r.invalid),
      requests(r.reads), requests(r.callbacks), requests(r.requests)];
  }));
  const badBars = await page.locator("#policies svg").evaluateAll(charts => charts.filter(c =>
    [...c.children].some(r => !Number.isFinite(+r.getAttribute("width")) ||
      +r.getAttribute("width") < 0 || +r.getAttribute("x") + +r.getAttribute("width") > 100.001)).length);
  assert.equal(badBars, 0);
}

async function check(browser, lang) {
  // The query string controls the locale even if the browser prefers the other language.
  const ko = lang === "ko";
  const context = await browser.newContext({offline:true, serviceWorkers:"block", locale:ko ? "en-US" : "ko-KR"});
  const errors = [];
  context.on("request", req => {
    const url = new URL(req.url());
    url.search = "";
    if (!allowed.has(url.href)) errors.push(req.url());
  });
  await context.route(/^(?:https?|wss?):/i, route => route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(6000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", msg => { if (msg.type() === "error") errors.push(msg.text()); });
  await page.goto(start.href + (ko ? "?lang=ko" : ""));
  assert.equal(await page.locator("html").getAttribute("lang"), lang);
  assert.equal(await page.locator("#scenario option").count(), 14);
  assert.equal(await page.locator("#matrix tbody tr").count(), 13);
  assert.match(await page.locator("#lead").textContent(), /43,200/);
  assert.equal(await page.locator("nav .back").getAttribute("href"), "index.html");
  await verifyPolicies(page, holdout.policies, "average");
  await page.selectOption("#units", "total");
  await verifyPolicies(page, holdout.policies, "total");
  await page.locator("summary").click();
  assert.equal(await page.locator("#glossary dt").count(), 5);
  for (const width of widths) {
    await page.setViewportSize({width, height:920});
    const overflow = await page.evaluate(() => {
      const selectors = ["#policies", "#matrix", ".toolbar", ".load div", "#matrix td"];
      const bad = [...document.querySelectorAll(selectors.join(","))]
        .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.tagName + "." + el.className);
      if (document.documentElement.scrollWidth > innerWidth) bad.push("viewport");
      return bad;
    });
    assert.deepEqual(overflow, [], lang + " at " + width + "px, overflow in " + overflow);
  }
  const options = await page.locator("#metric option").evaluateAll(nodes => nodes.map(n => n.value));
  assert.ok(options.length >= 8);
  for (const field of options) {
    await page.selectOption("#metric", field);
    const matrix = await page.locator("#matrix tbody tr").evaluateAll(rows => rows.map(row => [
      row.querySelector("button").dataset.scenario, [...row.querySelectorAll("td")].map(td => td.textContent)
    ]));
    assert.deepEqual(matrix.map(([key]) => key).sort(), Object.keys(holdout.scenarios).sort());
    for (const [key, cells] of matrix) {
      assert.deepEqual(cells, Object.values(holdout.scenarios[key].policies).map(r => {
        if (["hits","timely"].includes(field)) return pct(r[field], r.eligible);
        if (["reads","callbacks","requests"].includes(field)) return (r[field] / r.n).toFixed(2);
        return fmt(r[field]);
      }), key + " / " + field);
    }
  }
  for (const [key, s] of Object.entries(holdout.scenarios)) {
    await page.selectOption("#scenario", key);
    await verifyPolicies(page, s.policies, "total");
  }
  await page.locator('[data-scenario="correction"]').press("Enter");
  assert.equal(await page.evaluate(() => document.activeElement.id), "scenario");
  assert.equal(await page.inputValue("#scenario"), "correction");
  await verifyPolicies(page, holdout.scenarios.correction.policies, "total");
  await page.selectOption("#metric", "timely");
  await page.locator("#lang").click();
  assert.equal(await page.locator("html").getAttribute("lang"), ko ? "en" : "ko");
  assert.equal(await page.inputValue("#scenario"), "correction");
  assert.equal(await page.inputValue("#metric"), "timely");
  assert.equal(await page.inputValue("#units"), "total");
  await verifyPolicies(page, holdout.scenarios.correction.policies, "total");
  assert.equal(await page.locator("#scenario option:checked").textContent(), ko ? "Price rollback" : "할인 철회");
  await context.close();
  assert.deepEqual(errors, []);
  console.log("PASS", lang, widths.length, "widths, 5 policies, 13 scenarios,", options.length, "metrics, keyboard and language switch");
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    console.log("Offline Chromium", browser.version());
    for (const lang of ["en", "ko"]) await check(browser, lang);
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
