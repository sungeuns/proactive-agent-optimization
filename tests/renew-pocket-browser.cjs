"use strict";
const fs = require("node:fs"),
  path = require("node:path");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-pocket.ko.html");
const source = fs.readFileSync(file, "utf8");
const blob = Buffer.from(
  source.match(/id="binary"[^>]*>([^]*?)<\/script>/)[1].trim(),
  "base64",
);
const db = JSON.parse(source.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
assert.equal(createHash("sha256").update(blob).digest("hex"), db.sha);
assert.equal(db.cases.length, 32);
assert.deepEqual(
  db.ticks.map((r) => r[5] > 0),
  [true, false, true, false, true, false, false],
);
for (const [mode, expected] of Object.entries(db.totals.masks)) {
  for (const [name, n] of Object.entries(expected))
    assert.equal(
      db.cases.reduce(
        (s, x) => s + x.tests.reduce((a, r) => a + r[mode][name], 0),
        0,
      ),
      n,
    );
}
assert.equal(db.totals.masks.backfill.hit, 56);
assert.equal(db.totals.masks.backfill.more, 90);
if (process.argv[2] === "--data-only") {
  console.log("Pocket data OK");
  process.exit(0);
}
async function test() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 650, 768, 1290]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:") && !r.url().startsWith("blob:"))
          errors.push("non-local request");
      });
      await page.goto(pathToFileURL(file).href);
      await page.locator("#frame").waitFor({ state: "visible", timeout: 4000 });
      assert.equal(await page.locator("#steps .card").count(), 5);
      assert.equal(await page.locator("#events li.live").count(), 3);
      assert.equal(await page.locator("#counts tr").count(), 7);
      await page.locator("#restore").click();
      assert.match(await page.locator("#verdict").innerText(), /99,000/);
      await page.locator("#reset").click();
      assert.match(await page.locator("#verdict").innerText(), /더 필요/);
      const results = await page.evaluate(() => {
        const out = [];
        const set = (k, v) => {
          const el = document.getElementById(k);
          el.value = String(v);
          el.onchange();
        };
        for (let j = 0; j < 16; j++) {
          set("scenario", j);
          for (let g = 0; g < 2; g++) {
            set("zone", g);
            for (let mask = 0; mask < 4; mask++) {
              set("lost", mask);
              const restore = document.querySelector("#restore");
              let n = 0;
              while (!restore.disabled && n < 3) {
                restore.click();
                n++;
              }
              out.push([
                document.querySelector("#verdict").innerText,
                n,
                document.documentElement.scrollWidth <= innerWidth,
              ]);
            }
          }
        }
        return out;
      });
      assert.equal(results.length, 128);
      for (let i = 0; i < 128; i++) {
        const row = db.cases[i >> 2];
        const [v, n, narrow] = results[i];
        const mode = row.tests[i % 4].backfill;
        assert.equal(v.includes("한 번만"), row.valid);
        if (row.consent) assert.equal(n, mode.more);
        assert(narrow);
      }
      await page
        .locator("details")
        .first()
        .evaluate((node) => (node.open = true));
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      const wait = page.waitForEvent("download");
      await page.locator("#download").click();
      const dl = await wait;
      assert.equal(dl.suggestedFilename(), "OfferWatch-Pocket.pyz");
      const extra = fs.readFileSync(await dl.path());
      assert.deepEqual(extra, blob);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log("Pocket · 640 replays and five offline downloads verified");
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
