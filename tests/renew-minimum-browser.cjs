"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-minimum.ko.html");
const html = fs.readFileSync(file, "utf8");
const read = (id) =>
  html.match(new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'))[1];
const original = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-minimum.json"),
    "utf8",
  ),
);
assert.deepEqual(JSON.parse(read("records")), original);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:iframe|a|img|link)\s|<script[^>]*\ssrc=|\bfetch\(|localStorage|XMLHttpRequest|new WebSocket|navigator\./i,
);
const model = vm.runInNewContext(
  read("model") + "\n({compare,methods})",
  Object.create(null),
  { timeout: 1000 },
);
function expected(t, gap, goal, include) {
  const k = Array.from({ length: gap }, (_, i) => i + 1).filter((i) => {
    const x = t.arms[i],
      loss = t.target - x.hit;
    return (
      100 * loss <= t.target * (100 - goal) &&
      100 * x.outside <= (x.hit + x.outside) * (100 - goal)
    );
  })[0];
  assert.ok(k);
  const r = t.arms[k],
    direct = k + Number(include),
    summary = 1 + Number(include);
  const total =
    t.cases.same + t.cases.different + t.cases.first + t.cases.multiple;
  return {
    direct,
    summary,
    uniform: k,
    miss: total - r.hit,
    outside: r.outside,
    hit: r.hit,
    recall: r.hit / total,
    precision: r.hit / (r.hit + r.outside),
    spend: direct * (t.counts.complete + t.counts.unknown),
    reduced: summary * t.counts.enrolled,
    timely: t.timely,
    later: total - t.timely,
    gone: t.events - total,
    events: t.events,
    total,
    possible: total / t.events,
  };
}
const tests = [];
const fmt = (n) => n.toLocaleString("ko-KR");
for (const [sample, s] of Object.entries(original.samples)) {
  for (const [key, t] of Object.entries(s.gaps)) {
    for (const same of [true, false]) {
      const rows = model.methods(t, same);
      assert.equal(rows.length, 11);
      assert.equal(new Set(rows.map((r) => r.id)).size, rows.length);
      for (const row of rows) {
        const v = t.arms[row.id];
        assert.equal(row.hit, same ? v.same : v.hit);
        assert.equal(row.miss + row.hit, same ? t.cases.same : t.target);
        assert.equal(row.outside, v.outside);
        assert.equal(row.continued, same ? v.ongoing_same : v.outside - v.weak);
      }
    }
    const gap = Number(key);
    for (const goal of [95, 99, 100])
      for (const include of [true, false]) {
        const result = expected(t, gap, goal, include);
        const actual = model.compare(t, gap, goal, include);
        assert.deepEqual({ ...actual }, result);
        const fields = {
          before: result.direct + "회",
          after: result.summary + "회",
          seller: fmt(result.total) + "건",
          timely: fmt(result.timely) + "건",
          gone: fmt(result.gone) + "건",
          later: fmt(result.later) + "건",
          rates:
            (100 * result.recall).toFixed(2) +
            "% · " +
            (100 * result.precision).toFixed(2) +
            "%",
        };
        tests.push({ sample, gap, goal, include, fields });
      }
  }
}
assert.equal(tests.length, 78);
console.log(
  "PASS 78 cost and quality settings, 286 evidence rows, offline content",
);
async function browserCheck() {
  if (process.argv.includes("--data-only")) return;
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 768, 1024, 1360]) {
      const page = await browser.newPage({
        offline: true,
        locale: "ko-KR",
        viewport: { width, height: 860 },
        isMobile: width < 600,
        hasTouch: width < 600,
      });
      const errors = [],
        requests = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => requests.push(r.url()));
      page.setDefaultTimeout(4000);
      await page.goto(pathToFileURL(file).href);
      assert.equal(await page.textContent("#before"), "2회");
      if (process.env.RENEW_MINIMUM)
        await page.screenshot({
          path: process.env.RENEW_MINIMUM + width + ".png",
          fullPage: true,
        });
      await page.selectOption("#sample", "wool6");
      assert.equal(await page.isDisabled('#gaps [data-v="10"]'), true);
      assert.equal(
        await page.getAttribute('#gaps [data-v="4"]', "aria-pressed"),
        "true",
      );
      await page.selectOption("#sample", "wool22");
      await page.click('#gaps [data-v="10"]');
      await page.click('#goals [data-v="100"]');
      assert.equal(await page.textContent("#before"), "10회");
      const wrong = page.locator('#methods tr[data-key="date"] .detailCell');
      assert.equal(await wrong.isVisible(), true);
      assert.equal(await wrong.textContent(), "33");
      await page.check("#include");
      assert.equal(await page.textContent("#before"), "11회");
      await page.selectOption("#methodSelect", "same");
      assert.equal(await wrong.isVisible(), false);
      assert.equal(
        await page.textContent('#methods tr[data-key="age4"] td'),
        "6,572",
      );
      assert.equal(
        await page.textContent('#methods tr[data-key="all"] td:last-child'),
        "2,826",
      );
      await page.click('#examples [data-v="3"]');
      assert.match(await page.textContent("#explain"), /비쌉니다/);
      await page.click('#examples [data-v="4"]');
      assert.match(await page.textContent("#explain"), /근거가 없습니다/);
      await page.click('#examples [data-v="8"]');
      assert.match(await page.textContent("#explain"), /재할인입니다/);
      await page.click("#details summary");
      const all = await page.evaluate((tests) => {
        const id = (k) => document.getElementById(k);
        return tests.map(({ sample, gap, goal, include, fields }, index) => {
          id("sample").value = sample;
          id("include").checked = include;
          id("methodSelect").value = index % 2 ? "all" : "same";
          id("sample").dispatchEvent(new Event("change"));
          document.querySelector('#gaps [data-v="' + gap + '"]').click();
          document.querySelector('#goals [data-v="' + goal + '"]').click();
          return {
            fields: Object.fromEntries(
              Object.keys(fields).map((k) => [k, id(k).textContent]),
            ),
            fit: document.documentElement.scrollWidth <= innerWidth,
            active: document.querySelector("#stores .active").dataset.key,
          };
        });
      }, tests);
      for (const [index, row] of all.entries()) {
        assert.deepEqual(row.fields, tests[index].fields);
        assert.equal(row.active, tests[index].sample);
        assert.equal(row.fit, true, "Layout " + width + " / " + index);
      }
      assert.deepEqual(requests, [pathToFileURL(file).href]);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log(
      "PASS Chromium, five widths, 390 interactive settings, no external requests",
    );
  } finally {
    await browser.close();
  }
}
browserCheck().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
