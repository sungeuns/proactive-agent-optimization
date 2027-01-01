"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const dir =
  process.argv[2] && process.argv[2] !== "--data-only"
    ? path.resolve(process.argv[2])
    : root;
const file = path.join(dir, "docs/renew-rebound.ko.html");
const html = fs.readFileSync(file, "utf8");
const db = JSON.parse(html.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const entries = Object.entries(db.totals);
assert.equal(db.cases.length, 32);
assert.deepEqual(
  entries.map(([, r]) => r.hit),
  [8, 8, 12, 12, 10, 12, 18, 18],
);
assert.deepEqual(
  entries.map(([, r]) => r.clean),
  [4, 4, 10, 10, 4, 8, 14, 14],
);
for (const [k, r] of entries) {
  for (const m of [
    "hit",
    "calls",
    "samples",
    "stock",
    "stock_ms",
    "shows",
    "gaps",
    "clean",
  ]) {
    assert.equal(
      db.cases.reduce((s, x) => s + Number(x.rows[k][m]), 0),
      r[m],
    );
  }
}
const run = require("node:child_process").spawnSync(
  "python3",
  [
    "-B",
    "-S",
    "tools/offerwatch_renew_interval.py",
    "examples/renew-rebound/sample.json",
  ],
  { cwd: dir, encoding: "utf8" },
);
assert.equal(run.status, 0, run.stderr);
const sample = JSON.parse(run.stdout);
assert.deepEqual(sample.runs, db.cases[11].rows.watch.runs);
assert.deepEqual(
  [sample.hit, sample.clean, sample.stock_ms, sample.best_ms],
  [true, false, 295, 1314],
);
const reader = require(path.join(dir, "tools/offerwatch_renew_interval.cjs"));
assert.deepEqual(reader(JSON.stringify(db.sample)), sample);
const raw = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-rebound.json"),
    "utf8",
  ),
).main;
for (const c of db.cases) {
  const r = raw.cases[c.j];
  const [good, alt, wrong] = raw.references[c.sku];
  for (const [k] of entries) {
    const pixels = r.samples[k].flatMap(([digest, ts]) =>
      ts.map((t) => [
        t,
        digest === raw.blank
          ? "blank"
          : digest === good
            ? "match"
            : digest === alt || digest === wrong
              ? "wrong"
              : "unknown",
      ]),
    );
    const result = reader(
      JSON.stringify({ states: c.states, pixels, until: c.until }),
    );
    for (const [field, value] of Object.entries(result)) {
      assert.deepEqual(value, c.rows[k][field], c.j + " " + k + " " + field);
    }
  }
}
for (const bad of [
  "{}",
  '{"a":1,"a":2}',
  JSON.stringify({ ...db.sample, until: true }),
  JSON.stringify({ ...db.sample, user: "unsafe" }),
  JSON.stringify({
    ...db.sample,
    pixels: [
      [0, "blank"],
      [0, "match"],
    ],
  }),
])
  assert.throws(() => reader(bad));
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 768, 1100, 1440]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
      });
      const issues = [];
      page.on("pageerror", (e) => issues.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) issues.push(r.url());
      });
      await page.goto(pathToFileURL(file).href);
      const fit = async () =>
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
      await fit();
      assert.ok((await page.locator("#lanes").innerText()).includes("295ms"));
      for (const c of db.cases) {
        await page.selectOption("#repeat", String(Math.floor(c.j / 16)));
        await page.selectOption("#scenario", String(c.j % 16));
        assert.ok((await page.locator("#sku").innerText()).includes(c.sku));
        assert.equal(await page.locator(".lane").count(), 9);
        assert.deepEqual(
          await page
            .locator(".track")
            .evaluateAll((rows) =>
              rows
                .slice(1)
                .map((r) =>
                  [...r.querySelectorAll("span")].map((s) => s.className),
                ),
            ),
          entries.map(([k]) => c.rows[k].runs.map((z) => z[0])),
        );
        await fit();
      }
      for (const rule of ["hit", "clean"]) {
        await page.selectOption("#rule", rule);
        assert.deepEqual(
          await page.locator("#totals td:nth-child(2)").allTextContents(),
          entries.map(([, r]) => r[rule] + " / 18"),
        );
        await fit();
      }
      for (const lag of ["direct", "slow", "late", "lost"]) {
        await page.selectOption("#lag", lag);
        assert.deepEqual(
          await page.locator(".speed b").allTextContents(),
          ["tick", "verify", "rescue"].map(
            (a) => db.veto[a][lag][1].toLocaleString("ko-KR") + " ms",
          ),
        );
        await fit();
      }
      await page.click("#own summary");
      await page.click("#load");
      await page.click("#grade");
      const result = page.locator("#assessment");
      assert.match(await result.innerText(), /1,314ms.*295ms/);
      await page.fill("#input", '{"until":1}');
      assert.equal(await result.textContent(), "");
      await page.click("#grade");
      assert.match(await result.innerText(), /확인하세요/);
      await page.click("#clear");
      assert.equal(await page.inputValue("#input"), "");
      await fit();
      assert.deepEqual(issues, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
}
main()
  .then(() =>
    console.log(
      "PASS 256 graded traces, 32 timelines, both criteria, 4 callback conditions, local sample",
    ),
  )
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
