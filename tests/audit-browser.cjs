"use strict";
// Optional offline check. Use the Playwright setup in research/bindings.md.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const api = require("../docs/audit-core.js");
const start = pathToFileURL(path.resolve(__dirname, "../docs/audit.html"));
const allowed = new Set(["audit.html", "audit-ui.js", "audit-core.js", "site.css", "audit.css"]
  .map(name => new URL(name, start).href));
const widths = [1440, 1025, 1024, 821, 820, 796, 768, 681, 680, 540, 412, 390, 375, 360, 320];
const example = api.audit(api.sample);

async function download(page, selector, name) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.click(selector)]);
  assert.equal(file.suggestedFilename(), name);
  const body = fs.readFileSync(await file.path(), "utf8");
  await file.delete();
  return JSON.parse(body);
}

async function checkScores(page, report) {
  const cards = await page.locator("#scores > div").evaluateAll(list =>
    list.map(n => [n.dataset.metric, ...[...n.querySelectorAll("b")].map(b => b.textContent)]));
  assert.deepEqual(cards, ["hit","miss","invalid","exact"].map(key => {
    const denom = ["hit","miss"].includes(key) ? report.eligible : report.comparable;
    return [key, ...[report.before,report.after].map(s => denom ? s[key].toLocaleString("en-US") : "—")];
  }));
  assert.equal(await page.locator("#attention .danger").count(), Number(report.after.invalid > 0));
  assert.equal(await page.locator("#attention .unknown").count(), Number(report.unknown > 0));
}

async function checkLayout(page, lang, sizes) {
  for (const width of sizes) {
    await page.setViewportSize({width, height:900});
    const overflow = await page.evaluate(() => {
      const selectors = ["#decisions", "#scores > div", ".toolbar", ".findings button", "#overview", ".pager"];
      const bad = [...document.querySelectorAll(selectors.join(","))]
        .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.id || el.tagName);
      if (document.documentElement.scrollWidth > innerWidth) bad.push("viewport");
      return bad;
    });
    assert.deepEqual(overflow, [], lang + " at " + width + "px, overflow in " + overflow);
  }
}

async function check(browser, lang) {
  const ko = lang === "ko";
  const context = await browser.newContext({offline:true, serviceWorkers:"block", locale:ko ? "en-US" : "ko-KR"});
  const errors = [];
  context.on("request", req => {
    const url = new URL(req.url());
    url.search = "";
    if (!allowed.has(url.href) && !url.href.startsWith("blob:")) errors.push(req.url());
  });
  await context.route(/^(?:https?|wss?):/i, route => route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(7000);
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", msg => { if (msg.type() === "error") errors.push(msg.text()); });
  await page.goto(start.href);
  assert.equal(await page.locator("html").getAttribute("lang"), ko ? "en" : "ko");
  await page.goto(start.href + "?lang=" + lang);
  assert.equal(await page.locator("html").getAttribute("lang"), lang);
  assert.equal(await page.locator("nav .back").getAttribute("href"), "index.html?lang=" + lang);
  await checkScores(page, example);
  await checkLayout(page, lang, widths);
  assert.deepEqual(await download(page, "#template", "pao-quote-example.json"), api.sample);
  assert.deepEqual(await download(page, "#export", "pao-quote-audit.json"), example);
  const affected = key => example.details.filter(d =>
    d.before.issues.includes(key) || d.after.issues.includes(key)).map(d => String(d.row));
  const rowIds = () => page.locator("#decisions tbody td:first-child").allTextContents();
  for (const issue of api.issues) {
    const rows = affected(issue);
    if (!rows.length) continue;
    await page.locator('[data-issue="' + issue + '"]').press("Enter");
    assert.equal(await page.evaluate(() => document.activeElement.id), "filter");
    assert.deepEqual(await rowIds(), rows.slice(0,10));
  }
  for (const [name, expected] of [["gained", example.gained], ["lost", example.lost],
    ["invalid", example.after.invalid], ["unknown", example.unknown]]) {
    await page.selectOption("#filter", name);
    assert.equal((await rowIds()).length, expected);
  }
  await page.selectOption("#filter","all");
  await page.click("#next");
  assert.equal(await page.isDisabled("#next"), true);
  assert.deepEqual(await rowIds(), example.details.slice(10).map(r => String(r.row)));
  await page.click("#prev");
  await page.click("#editor summary");
  const raw = page.locator("#raw");
  async function invalid() {
    assert.equal(await page.isVisible("#report"), false);
    assert.equal(await page.isDisabled("#export"), true);
    assert.equal(await page.locator("#scores > div").count(), 0);
    assert.deepEqual(await rowIds(), []);
  }
  for (const bad of ["{", "[]", '[{"other":"private-data"}]', JSON.stringify([api.sample[0],api.sample[0]])]) {
    await raw.fill(bad);
    await invalid();
    await page.click("#run");
    assert.equal(await raw.getAttribute("aria-invalid"), "true");
    assert.doesNotMatch(await page.textContent("#state"), /private-data/);
    await invalid();
  }
  assert.match(await page.textContent("#state"), /2/);
  await page.click("#reset");
  const secret = "local-only-123";
  const load = buffer => page.locator("#file").setInputFiles({name:secret+".json", mimeType:"application/json",buffer});
  await load(Buffer.alloc(api.limit + 1));
  await invalid();
  assert.match(await page.textContent("#state"), /1 MiB/);
  await load(Buffer.from([0xff,0xfe]));
  await page.waitForFunction(() => document.getElementById("state").textContent.includes("UTF-8"));
  await invalid();
  const row = {...api.sample[0], id:secret, ceiling:678901, checkout:null};
  await load(Buffer.from(JSON.stringify([row])));
  await page.waitForSelector("#report");
  await checkScores(page, api.audit([row]));
  const output = await download(page, "#export", "pao-quote-audit.json");
  assert.deepEqual(output,api.audit([row]));
  assert.doesNotMatch(JSON.stringify(output), /local-only|678901|690000|KRW/);
  assert.doesNotMatch(await page.textContent("#report"), /local-only|678901|690000|KRW/);
  const large = Array.from({length:1000},(_,i) => ({...api.sample[0],id:"r"+i}));
  await raw.fill(JSON.stringify(large));
  await page.click("#run");
  await checkScores(page,api.audit(large));
  await checkLayout(page,lang,[1440,1025,1024,821,796,541,385,320]);
  await page.selectOption("#filter","lost");
  assert.deepEqual(await rowIds(),[]);
  await page.click("#lang");
  assert.equal(await page.locator("html").getAttribute("lang"), ko ? "en" : "ko");
  assert.equal(await page.inputValue("#filter"), "lost");
  await checkScores(page,api.audit(large));
  await page.click("#clear");
  assert.equal(await raw.inputValue(), "");
  await invalid();
  await page.click("#reset");
  assert.deepEqual(JSON.parse(await raw.inputValue()),api.sample);
  await checkScores(page, example);
  await context.close();
  assert.deepEqual(errors,[]);
  console.log("PASS",lang,widths.length,"widths, sample, diagnostics, row navigation, JSON edit, file, errors, privacy, 1000 rows, downloads");
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    console.log("Offline Chromium", browser.version());
    for (const lang of ["en", "ko"]) await check(browser, lang);
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
