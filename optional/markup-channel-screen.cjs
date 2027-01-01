"use strict";

// Test only the committed static assets. Intercept every request in Chromium.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const report = require("../results/markup-channel.json");
const extraction = require("../results/markup-depth.json");
const root = path.resolve(__dirname, "..");
const base = "http://127.0.0.1:19000/proactive-agent-optimization/";
const pageName = "markup-channel.ko.html";
const files = [
  pageName,
  "markup.css",
  "markup-channel.css",
  "markup-channel-data.js",
  "markup-channel.js",
  "pulse.svg",
];
const problem = [];
async function inspect(page, en, width) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto(base + pageName + (en ? "?lang=en" : ""));
  const el = (selector) => page.locator(selector);
  const content = (selector) => el(selector).textContent();
  const fits = async () => {
    const dimensions = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      innerWidth,
    ]);
    assert.equal(dimensions[0], dimensions[1]);
    const price = await el("#unit").boundingBox();
    const postage = await el("#postage").boundingBox();
    assert.equal(price.height, postage.height);
    assert.equal(price.y, postage.y);
  };
  assert.equal(await el("html").getAttribute("lang"), en ? "en" : "ko");
  assert.equal(await el("#matrix button").count(), 12);
  assert.equal(await el("#scenario optgroup").count(), 2);
  assert.equal(await el("#scenario option").count(), 12);
  assert.equal(await el("#steps li").count(), 3);
  assert.equal(await el("#steps .hit").count(), 1);
  for (const key of Object.keys(report.runs.first.totals)) {
    const hits =
      report.runs.first.totals[key].hits + report.runs.repeat.totals[key].hits;
    assert.equal(await content('[data-key="' + key + '"]'), hits + "/16");
  }
  await fits();
  if (process.argv.includes("--preview"))
    await page.screenshot({
      path: path.join(root, "artifacts/ow-channel", "screen-" + width + ".png"),
      fullPage: true,
    });
  await el("#long").click();
  assert.equal(await content("#long b"), "0/2");
  assert.equal(await el("#scenario").inputValue(), "long-late");
  assert.equal(await el("#steps .hit").count(), 0);
  await el("#lead").click();
  assert.equal(await content("#lead b"), "2/2");
  assert.equal(await el("#steps .hit").count(), 1);
  await el("#run").selectOption("repeat");
  await el("#scenario").selectOption("renamed-late");
  await el('[data-key="cssA"]').click();
  assert.equal(await el("#steps .hit").count(), 0);
  await el('[data-key="cssC"]').click();
  assert.equal(await el("#steps .hit").count(), 1);
  for (const name of ["never", "revoke", "expiry", "stale"]) {
    await el("#scenario").selectOption(name);
    assert.equal(await el("#steps .hit").count(), 0);
    assert.match(await content("#segment"), /Control|대조/);
    if (name === "expiry")
      assert.match(await content("#outcome"), /Expired|만료/);
  }
  assert.match(await content("#steps .stale-rate dd"), /4,000/);
  assert.match(await content("#steps li:last-child"), /2,500/);
  assert.equal(await el("#length option").count(), 10);
  for (const length of new Set(extraction.rows.map((row) => row.length))) {
    await el("#length").selectOption(String(length));
    const rows = extraction.rows.filter((row) => row.length === length);
    for (const row of rows) {
      assert.equal(
        await content('[data-placement="' + row.placement + '"] b'),
        row.standalone + "/12",
      );
    }
    assert(
      (await content("#cut")).endsWith(
        rows.reduce((n, row) => n + row.truncated, 0) + "/36",
      ),
    );
  }
  await fits();
  await el('[data-key="lineC"]').click();
  assert.equal(await el("#steps .hit").count(), 1);
  await el("#language").click();
  assert.equal(await el("html").getAttribute("lang"), en ? "ko" : "en");
  assert.equal(await el("#scenario").inputValue(), "stale");
  assert.equal(await el("#run").inputValue(), "repeat");
  assert.equal(await el("#length").inputValue(), "512");
  assert.equal(
    await el("#back").getAttribute("href"),
    "./markup.ko.html?lang=" + (en ? "ko" : "en"),
  );
  await fits();
  assert.equal(
    await content("#html"),
    '<p class="ow-quote">LEAD-B 국내 비회원 단품 가격 97,500원 배송비 2,500원</p>',
  );
  await el("#postage").fill("0");
  await el("#unit").fill("49000");
  await el("#sku").fill("TEST-C");
  const [detail] = JSON.parse(await content("#json")).shippingDetails;
  assert.equal(detail["@type"], "OfferShippingDetails");
  assert.equal(detail.shippingDestination[0].addressCountry, "KR");
  assert.deepEqual(detail.shippingRate, {
    "@type": "MonetaryAmount",
    currency: "KRW",
    value: 0,
  });
  assert.match(
    await content("#html"),
    /TEST-C 국내 비회원 단품 가격 49,000원 배송비 0원/,
  );
  await el('[data-copy="json"]').click();
  await el("#copy-status:not(:empty)").waitFor();
  for (const [key, bad] of [
    ["unit", "0"],
    ["postage", "1e2"],
    ["sku", "<img src=x>"],
  ]) {
    await el("#reset").click();
    await el("#" + key).fill(bad);
    assert.equal(await content("#json"), "");
    assert.equal(await content("#html"), "");
    assert.equal(await el("[data-copy]:disabled").count(), 2);
  }
  await el("#reset").click();
  assert.match(await content("#total"), /100,000/);
  await fits();
}
async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (error) => problem.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") problem.push(msg.text());
    });
    await page.route("**/*", (route) => {
      const req = route.request();
      const url = req.url().split("?")[0];
      const asset = files.find((name) => base + name === url);
      if (!asset || req.method() !== "GET") {
        problem.push(url);
        return route.abort();
      }
      const contentType = {
        html: "text/html; charset=utf-8",
        css: "text/css",
        js: "application/javascript; charset=utf-8",
        svg: "image/svg+xml",
      }[asset.split(".").pop()];
      return route.fulfill({
        contentType,
        body: readFileSync(path.join(root, "docs", asset)),
      });
    });
    for (const [en, width] of [
      [false, 1280],
      [true, 820],
      [false, 390],
      [true, 320],
    ])
      await inspect(page, en, width);
    assert.deepEqual(problem, []);
    console.log(
      "Verified bilingual channel explorer, audited counts, placement, controls, seller examples and offline layout at 320 to 1280px.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error, problem);
  process.exitCode = 1;
});
