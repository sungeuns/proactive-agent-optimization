"use strict";
// Check the published explorer against the audited totals without a live store.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const { pooled } = require("../results/markup-shape.json");
const root = path.resolve(__dirname, "..");
const base = "http://127.0.0.1:19000/proactive-agent-optimization/";
const files = [
  "markup-shape.ko.html",
  "markup.css",
  "markup-shape.css",
  "markup-shape.js",
  "markup-shape-data.js",
  "markup-theme.css",
  "markup-theme-data.js",
  "markup-wire.css",
  "markup-wire.js",
  "markup-wire-data.js",
  "markup-theme.js",
  "pulse.svg",
];

async function replayAll(page) {
  // Exercise actual event handlers, including cards after a language switch.
  const results = await page.evaluate(() => {
    const $ = (id) => document.getElementById(id);
    const select = (field, value) => {
      $(field).value = value;
      $(field).dispatchEvent(new Event("change"));
    };
    const entries = {};
    for (const cell of document.querySelectorAll("[data-key]")) {
      const key = cell.dataset.key;
      entries[key] = {};
      cell.click();
      for (const option of $("scenario").options) {
        select("scenario", option.value);
        let n = 0;
        for (const run of ["first", "repeat"]) {
          select("run", run);
          if (!$("verdict").textContent || $("steps").children.length !== 3)
            throw Error("Incomplete replay");
          n += document.querySelectorAll("#steps .hit").length;
        }
        entries[key][option.value] = n;
      }
    }
    return entries;
  });
  for (const [key, cases] of Object.entries(results)) {
    for (const [name, hits] of Object.entries(cases))
      assert.equal(
        hits,
        (pooled.cases[name] ?? pooled.controls[name])[key].hits,
        key + " " + name,
      );
  }
}

async function inspect(page, width, en) {
  const el = (selector) => page.locator(selector);
  await page.setViewportSize({ width, height: 920 });
  await page.goto(base + files[0] + (en ? "?lang=en" : ""));
  const fits = async () =>
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth === innerWidth,
      ),
      String(width),
    );
  assert.equal(await el("html").getAttribute("lang"), en ? "en" : "ko");
  assert.equal(await el("#scenario option").count(), 17);
  assert.equal(await el("#matrix button").count(), 12);
  assert.equal(await el("#scenario optgroup").count(), 2);
  for (const [key, counts] of Object.entries(pooled.totals))
    assert.equal(
      await el('[data-key="' + key + '"]').textContent(),
      counts.hits + "/20",
    );
  await fits();
  if (process.argv.includes("--preview"))
    await page.screenshot({
      fullPage: true,
      path: path.join(root, "artifacts/ow-shape", "shape-" + width + ".png"),
    });
  await el('[data-key="textE"]').click();
  await el("#run").selectOption("repeat");
  await el("#counterexample").press("Enter");
  assert.equal(await el("#scenario").inputValue(), "shift");
  assert.equal(await el("#steps .hit").count(), 0);
  assert.match(await el("#heading").textContent(), /E → [BC]/);
  const setup = await page.evaluate(
    () => window.OfferShape.runs.repeat.shift.preflightBytes,
  );
  assert(
    (await el("#cost").textContent()).endsWith(
      setup.toLocaleString("en-US") + " B",
    ),
  );
  await el("#language").click();
  assert.equal(await el("#scenario").inputValue(), "shift");
  assert.equal(await el("#run").inputValue(), "repeat");
  assert.equal(
    await el('[data-key="textE"]').getAttribute("aria-pressed"),
    "true",
  );
  for (const key of ["check", "seller"]) {
    const url = await el("#" + key).getAttribute("href");
    assert.equal(
      new URL(url, base).href,
      base + "markup-channel.ko.html?lang=" + (en ? "ko" : "en") + "#" + key,
    );
  }
  await fits();
  await el('[data-key="markdownD"]').click();
  await el("#counterexample").click();
  assert.equal(await el("#scenario").inputValue(), "stale");
  const full = await page.evaluate(() =>
    window.OfferShape.runs.repeat.stale.phases.reduce(
      (n, p) => n + p.lanes.markdownB.bytes,
      0,
    ),
  );
  assert(
    (await el("#cost").textContent()).endsWith(
      full.toLocaleString("en-US") + " B",
    ),
  );
  for (const key of ["never", "phantom", "stale", "revoke", "expiry"]) {
    await el("#scenario").selectOption(key);
    assert.match(await el("#segment").textContent(), /Control|대조/);
    assert.equal(await el("#steps .hit").count(), 0);
    if (key === "phantom" || key === "stale") {
      const warning = await el("#steps .warn").textContent();
      assert.match(warning, /4,000/);
      assert.match(warning, /2,500/);
    }
  }
  await el('[data-key="textF"]').click();
  await el("#counterexample").click();
  assert.equal(await el("#scenario").inputValue(), "cut");
  assert.equal(await el("#steps .warn").count(), 3);
  await fits();
  if (width === 1280) await replayAll(page);
}
async function main() {
  const errors = [];
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(5000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url().split("?")[0];
      const name = files.find((f) => base + f === url);
      if (!name || route.request().method() !== "GET") {
        errors.push(url);
        return route.abort();
      }
      const contentType = {
        css: "text/css",
        html: "text/html; charset=utf-8",
        js: "application/javascript; charset=utf-8",
        svg: "image/svg+xml",
      }[name.split(".").pop()];
      return route.fulfill({
        contentType,
        body: readFileSync(path.join(root, "docs", name)),
      });
    });
    for (const width of [1280, 820, 390, 320])
      await inspect(page, width, width === 820 || width === 320);
    assert.deepEqual(errors, []);
    console.log(
      "Verified all 408 layout replays against paired records, costs, warnings, links and mobile views.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
