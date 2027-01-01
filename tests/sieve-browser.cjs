"use strict";

const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const file = require("node:url").pathToFileURL(
  path.resolve(__dirname, "../docs/sieve.ko.html"),
).href;
const engine = require("../tools/sieve.cjs");
const sample = require("../examples/sieve/public.json");
async function check(browser, width) {
  const page = await browser.newPage({
    offline: true,
    serviceWorkers: "block",
    viewport: { width, height: 925 },
  });
  page.setDefaultTimeout(5000);
  const issues = [];
  page.on("pageerror", (e) => issues.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") issues.push(m.text());
  });
  page.on("request", (r) => {
    if (r.url() !== file) issues.push(r.url());
  });
  const text = (id) => page.textContent("#" + id);
  const layout = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      String(width),
    );
  const shot = async (id) => {
    if (process.env.SIEVE_SHOTS && [390, 1280].includes(width))
      await page.locator("#" + id).screenshot({
        path: path.join(process.env.SIEVE_SHOTS, id + "-" + width + ".png"),
      });
  };
  const save = async () => {
    const event = page.waitForEvent("download");
    await page.click("#save");
    const d = await event;
    assert.equal(d.suggestedFilename(), "sieve-audit.json");
    const result = JSON.parse(fs.readFileSync(await d.path(), "utf8"));
    await d.delete();
    return result;
  };
  await page.goto(file);
  await layout();
  assert.deepEqual(await page.locator("#stats strong").allTextContents(), [
    "24회",
    "18회",
    "9회",
    "7회",
  ]);
  assert.match(await text("match"), /12건/);
  assert.equal(await text("step"), "3 / 8회차");
  assert.equal(await text("sent"), "공지");
  assert.equal(await text("gross"), "9,951");
  await shot("simulation");
  assert.deepEqual(await save(), engine.audit(sample));
  await page.click("#next");
  assert.equal(await text("step"), "4 / 8회차");
  assert.equal(await text("sent"), "공지");
  await page.click("#next");
  assert.equal(await text("sent"), "미발행");
  assert.equal(await text("token"), "sale");
  await page.click("#prev");
  assert.equal(await text("token"), "base");
  await page.selectOption("#sku", "X02");
  assert.equal(await text("token"), "없음");
  assert.equal(await text("gross"), "11,980");
  for (const [name, counts, posts] of [
    ["A", [768, 477, 327, 12], 231],
    ["B", [768, 425, 269, 13], 189],
  ]) {
    await page.click("#store" + name);
    await layout();
    assert(await page.isVisible("#labInfo"));
    assert.deepEqual(
      await page.locator("#stats strong").allTextContents(),
      counts.map((n) => n + "회"),
    );
    const batch = await save();
    assert.equal(batch.shared.posts.length, posts);
    assert.deepEqual(batch.shared.posts, batch.full.posts);
  }
  await page.click("#stale");
  assert.match(await text("issue"), /2회차 1번째 상품/);
  assert(await page.isHidden("#valid"));
  assert(await page.isDisabled("#save"));
  assert.match(await text("issue"), /버전/);
  await page.click("#restore");
  await page.click("#editor summary");
  for (const bad of [
    '{"private":"NO_ECHO"}',
    '{"scope":"NO_ECHO"',
    JSON.stringify(sample).replace('{"scope"', '{"scope":"NO_ECHO","scope"'),
  ]) {
    await page.fill("#raw", bad);
    assert(await page.isDisabled("#save"));
    await page.click("#apply");
    assert(await page.isHidden("#valid"));
    assert(await page.isDisabled("#save"));
    assert(!(await text("issue")).includes("NO_ECHO"));
  }
  const id = "X".repeat(64);
  const singleton = {
    scope: "shop",
    caps: [[id, 100]],
    ticks: [[[id, 100, 0, 0, id, 0]]],
  };
  await page.fill("#raw", JSON.stringify(singleton));
  await page.click("#apply");
  await layout();
  assert(await page.isDisabled("#tick"));
  assert(await page.isDisabled("#prev"));
  assert(await page.isDisabled("#next"));
  assert.equal(await text("count-shared"), "0회");
  assert.deepEqual(await save(), engine.audit(singleton));
  await page.click("#restore");
  await page.click("#editor summary");
  assert.equal(await text("ratio"), "11.84배");
  assert.equal(await text("total"), "28,834회");
  assert.equal(await text("poll"), "341,483회");
  assert.match(await text("gate"), /5,314회 여유/);
  await shot("history");
  await page.selectOption("#extra", "products");
  assert.equal(await text("ratio"), "9.60배");
  assert.match(await text("gate"), /1,433회 초과/);
  await page.selectOption("#extra", "none");
  await page.selectOption("#baseline", "known");
  assert.equal(await text("ratio"), "11.13배");
  await page.selectOption("#baseline", "poll");
  await page.selectOption("#method", "required_reset");
  assert.equal(await text("total"), "90,829회");
  await page.selectOption("#method", "full");
  assert.equal(await text("ratio"), "0.48배");
  await page.selectOption("#method", "required_reuse");
  await page.selectOption("#month", "2019-Nov");
  assert.equal(await text("ratio"), "7.02배");
  await layout();
  assert.deepEqual(issues, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all(
      [320, 390, 768, 1280].map((width) => check(browser, width)),
    );
    console.log(
      browser.version(),
      "four widths: seller audit, timeline, invalid fees, exports, monthly evidence, no network",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
