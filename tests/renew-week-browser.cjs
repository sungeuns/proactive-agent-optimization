"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-week.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(
  fs.readFileSync(path.join(root, "results/measured/catch-renew-week.json")),
);
function script(id) {
  return html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  )[1];
}
assert.deepEqual(JSON.parse(script("records")), data);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:iframe|a|img|link)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|XMLHttpRequest|WebSocket|navigator\./i,
);
const api = vm.runInNewContext(
  script("model") + "\n({summary,scheduleAt})",
  Object.create(null),
  { timeout: 1000 },
);
const tests = [];
const f = (x) => x.toLocaleString("ko-KR"),
  q = (x) => f(x) + "건";
let appointments = 0;
for (const store of ["coles22", "wool_prior"]) {
  const sample = data.samples[store];
  for (const [raw, budget] of Object.entries(sample.budgets)) {
    const k = Number(raw);
    assert.equal(budget.visits, k * sample.counts.lists);
    for (const [rule, arms] of Object.entries(budget.schedules)) {
      const dates = (store === "coles22" ? data.plans : data.rolling)[k][rule];
      for (const [index, schedule] of dates.entries()) {
        assert.deepEqual(api.scheduleAt(data, store, k, rule, index), schedule);
        if (store === "wool_prior") {
          const prior = data.history[index];
          assert.ok(!prior.last || prior.last < prior.day);
        }
        appointments++;
      }
      for (const [arm, row] of Object.entries(arms)) {
        const source = arm.split("_")[0],
          single = arm.endsWith("_one") || source === "lowest";
        const summary = api.summary(data, store, k, rule, source, single);
        assert.deepEqual(summary.result, row);
        assert.equal(summary.rows.filter((r) => r.active).length, 1);
        assert.deepEqual(summary.rows.find((r) => r.active).values, row);
        assert.equal(row.hit, row.final + row.closed + row.open);
        assert.equal(
          row.hit - row.gain + row.loss,
          budget.schedules.uniform[arm].hit,
        );
        assert.equal(row.hit + row.miss, sample.counts.events);
        tests.push({
          store,
          k,
          rule,
          source,
          single,
          fields: {
            main: q(row.hit),
            timely: q(row.timely),
            miss: q(row.miss),
            visits: f(budget.visits) + "회",
            checks: f(budget.visits * 16) + "회",
            errors: f(row.outside) + " · " + f(row.duplicate),
          },
          cells: [row.hit, row.timely, row.closed, row.miss].map(f),
        });
      }
    }
  }
}
assert.equal(tests.length, 160);
assert.equal(appointments, 304);
console.log("PASS 160 evidence and budget combinations and 304 schedules");
async function main() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1080, 1360]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 860 },
        locale: "ko-KR",
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      page.setDefaultTimeout(4500);
      const requests = [],
        errors = [];
      page.on("request", (r) => requests.push(r.url()));
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.textContent("#main"), "17,723건");
      if (process.env.RENEW_WEEK)
        await page.screenshot({
          path: process.env.RENEW_WEEK + width + ".png",
          fullPage: true,
        });
      await page.selectOption("#store", "wool_prior");
      assert.equal(await page.textContent("#main"), "23,514건");
      await page.selectOption("#context", "0");
      assert.match(await page.textContent("#training"), /균등/);
      await page.check("#single");
      assert.equal(await page.textContent("#main"), "7,110건");
      await page.click('#budget [data-k="10"]');
      assert.equal(await page.isDisabled("#schedule"), true);
      await page.selectOption("#source", "lowest");
      assert.equal(await page.isDisabled("#single"), true);
      await page.click("summary");
      const result = await page.evaluate((tests) => {
        const at = (id) => document.getElementById(id);
        return tests.map(({ store, k, rule, source, single, fields }) => {
          at("store").value = store;
          at("store").dispatchEvent(new Event("change"));
          at("schedule").value = rule;
          at("source").value = source;
          at("single").checked = single;
          document.querySelector('#budget [data-k="' + k + '"]').click();
          return {
            fields: Object.fromEntries(
              Object.keys(fields).map((i) => [i, at(i).textContent]),
            ),
            cells: Array.from(
              document.querySelectorAll("#compare .active td"),
              (x) => x.textContent,
            ),
            dates: document.querySelectorAll("#slots .booked").length,
            fit: document.documentElement.scrollWidth <= innerWidth,
          };
        });
      }, tests);
      for (const [i, value] of result.entries()) {
        assert.deepEqual(value.fields, tests[i].fields);
        assert.deepEqual(value.cells, tests[i].cells);
        assert.equal(value.dates, tests[i].k);
        assert.ok(value.fit, width + " / " + i);
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [pathToFileURL(file).href]);
      await page.close();
    }
    console.log(
      "PASS five browser widths, 800 interactive settings, no external requests",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
