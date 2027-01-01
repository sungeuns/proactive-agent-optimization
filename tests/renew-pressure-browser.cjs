"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const file = path.resolve(__dirname, "../docs/renew-pressure.ko.html"),
  html = fs.readFileSync(file, "utf8");
const source = JSON.parse(
  fs.readFileSync(
    path.resolve(__dirname, "../results/measured/catch-renew-pressure.json"),
    "utf8",
  ),
);
const script = (id) =>
  html.match(
    new RegExp('<script[^>]*id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
assert.match(html, /connect-src 'none'/);
assert.match(html, /CC BY-NC-SA 4.0/);
assert.doesNotMatch(
  html,
  /<(?:a|img|link|iframe)\s|<script[^>]*\ssrc=|localStorage|navigator\.|fetch\(|WebSocket|XMLHttpRequest/i,
);
const data = JSON.parse(script("records"));
const api = vm.runInNewContext(
  script("model") + "\n({summary,scenarios,modes})",
  Object.create(null),
  { timeout: 1000 },
);
const copy = (x) => JSON.parse(JSON.stringify(x));
const fmt = (n) => n.toLocaleString("ko-KR");
let count = 0;
const fixtures = [];
for (const period of ["markets", "earlier"]) {
  for (const [market, sample] of Object.entries(source[period])) {
    assert.deepEqual(
      Object.keys(api.scenarios).sort(),
      Object.keys(sample.cases).sort(),
    );
    for (const [scenario, runs] of Object.entries(sample.cases)) {
      for (const [seed, r] of runs.entries()) {
        assert.deepEqual(
          Object.keys(api.modes).sort(),
          Object.keys(r.effects).sort(),
        );
        for (const [mode, row] of Object.entries(r.effects)) {
          const v = api.summary(data, market, period, scenario, seed, mode);
          if (mode === "blast") {
            assert.deepEqual(copy(v.counts), r.counts);
            assert.deepEqual(copy(v.effects), r.effects);
          }
          assert.deepEqual(copy(v.selected), row);
          assert.deepEqual(copy(v.base), r.effects.retry);
          const delta = runs.map(
            (t) => t.effects[mode].served - t.effects.retry.served,
          );
          assert.equal(Math.max(...delta), v.max);
          assert.equal(Math.min(...delta), v.min);
          assert.equal(
            row.served,
            r.effects.blast.served + row.gain - row.loss,
          );
          count++;
          if (seed === Object.keys(api.modes).indexOf(mode) % 8) {
            fixtures.push({
              market,
              period,
              scenario,
              seed,
              mode,
              fields: [
                fmt(r.effects.retry.alerts),
                fmt(row.alerts),
                fmt(r.effects.retry.served) + " → " + fmt(row.served),
                fmt(r.effects.retry.denied) + " → " + fmt(row.denied),
                fmt(row.back) + " / " + fmt(r.counts.active - r.counts.front),
              ],
              cells: [
                "alerts",
                "attempts",
                "denied",
                "served",
                "other",
                "reads",
                "back",
              ].map((k) => fmt(row[k])),
            });
          }
        }
      }
    }
  }
}
assert.equal(count, 4480);
assert.equal(fixtures.length, 560);
console.log("PASS 4480 aggregate cross-checks");
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        viewport: { width, height: 850 },
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      page.setDefaultTimeout(4000);
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.textContent("#to"), "2,625");
      await page.click("#shock");
      assert.equal(await page.textContent("#served"), "534 → 433");
      await page.click('[data-store="br"]');
      assert.equal(await page.textContent("#served"), "342 → 274");
      await page.selectOption("#period", "earlier");
      await page.selectOption("#scenario", "base");
      assert.equal(await page.textContent("#served"), "234 → 234");
      await page.click("#reset");
      await page.click("tbody tr:first-child button");
      assert.equal(await page.textContent("#to"), "5,478");
      await page.click("summary");
      const actual = await page.evaluate(
        (cases) =>
          cases.map(({ market, period, scenario, seed, mode }) => {
            const by = (id) => document.getElementById(id);
            by("period").value = period;
            by("scenario").value = scenario;
            by("seed").value = seed;
            by("method").value = mode;
            document.querySelector('[data-store="' + market + '"]').click();
            return {
              fields: ["from", "to", "served", "denied", "back"].map(
                (id) => by(id).textContent,
              ),
              cells: Array.from(
                document.querySelectorAll("tr.active td"),
                (t) => t.textContent,
              ),
              fits: document.documentElement.scrollWidth <= innerWidth,
            };
          }),
        fixtures,
      );
      for (const [i, q] of actual.entries()) {
        assert.ok(q.fits, width + " " + i);
        assert.deepEqual(q.fields, fixtures[i].fields);
        assert.deepEqual(q.cells, fixtures[i].cells);
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [pathToFileURL(file).href]);
      await page.close();
    }
    console.log("PASS 2800 settings over 5 widths, no external requests");
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
