"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-roster.ko.html");
const html = fs.readFileSync(file, "utf8");
const rows = JSON.parse(html.match(/const raw = (.+);/)[1]).rows;
const zip = Buffer.from(
  html.match(/const zip = "([a-z0-9+/=]+)";/i)[1],
  "base64",
);
const sha = (b) => createHash("sha256").update(b).digest("hex");
const archive = path.join(root, "OfferWatch-CartChecks.zip");
if (fs.existsSync(archive)) assert.deepEqual(fs.readFileSync(archive), zip);
const data = (n) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-roster-" + n + ".json"),
    ),
  );
const groups = [
  ["wake", ["slow", "tick", "signal"]],
  ["retry", ["tight", "loss", "signal"]],
];
let i = 0;
for (const [name, types] of groups) {
  const doc = data(name + "-guard");
  for (const type of types) {
    const margin = [];
    let calls = 0,
      files = 0,
      total = 0;
    for (const t of doc.tests) {
      const seen = new Set();
      calls += t.holds.filter((x) => x[0] === type).length;
      for (const [start, done, items] of t.samples[type]) {
        assert(start <= done);
        calls++;
        for (const [id, rev, cost, end] of items) {
          const idx = Number(id.slice(1));
          const row = t.edits.find((x) => x[1] === idx);
          assert(
            idx < 6 &&
              rev === 3 &&
              cost === 100000 &&
              row[4] === end &&
              row[3] <= done &&
              end > done + 1000,
          );
          if (!seen.has(id)) margin.push(end - done - 1000);
          seen.add(id);
        }
      }
      const bytes = t.reads[type].concat(
        ["signal", "loss"].includes(type) ? t.reads.watch : [],
      );
      files += bytes.length;
      total += bytes.reduce((x, y) => x + y, 0);
    }
    assert.deepEqual(rows[i++], [calls, files, total, margin]);
  }
}
assert.deepEqual(
  rows.map((r) => r[3].length),
  [6, 12, 12, 12, 8, 12],
);
console.log("Cart checks · 6 delay curves, ZIP", sha(zip));
async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 680, 768, 1120]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 930 },
        acceptDownloads: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.setDefaultTimeout(6000);
      await page.goto(pathToFileURL(file).href);
      const layout = async (section) => {
        assert(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        );
        if (process.env.OW_PREVIEW)
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "cart" + width + section + ".png",
            ),
            fullPage: true,
          });
      };
      await layout("clock");
      for (const delay of [0, 120, 200, 380, 500]) {
        const actual = await page.evaluate((delay) => {
          const slider = document.getElementById("delay");
          slider.value = delay;
          slider.dispatchEvent(new Event("input"));
          return Array.from(
            document.querySelectorAll("#rows strong"),
            (x) => +x.textContent,
          );
        }, delay);
        assert.deepEqual(
          actual,
          rows.map((r) => r[3].filter((x) => x > delay).length),
        );
      }
      await page.locator("#volume").press("Enter");
      assert.match(await page.locator("#costs").innerText(), /23,322/);
      await page.click("#busy");
      assert.match(await page.locator("#costs").innerText(), /1,542/);
      await layout("cost");
      await page.click("#retail");
      await page.locator("#both").press("Space");
      assert.match(await page.locator("#examples").innerText(), /품절/);
      await layout("case");
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.click("#get"),
      ]);
      assert.equal(download.suggestedFilename(), "OfferWatch-CartChecks.zip");
      assert.deepEqual(fs.readFileSync(await download.path()), zip);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log("Cart checks · 5 widths, 150 scores, cost, evidence and ZIP OK");
}
if (!process.argv.includes("--data-only"))
  run().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
