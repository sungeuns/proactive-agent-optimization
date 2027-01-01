"use strict";
// The measured archive is the oracle, not the page's model. No browser needed with --data-only.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const vm = require("node:vm");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-fallback.ko.html");
const pageSource = fs.readFileSync(file, "utf8");
const measured = JSON.parse(
  fs.readFileSync(
    path.join(root, "results/measured/catch-renew-fallback.json"),
    "utf8",
  ),
).groups;
const stores = ["earlier", "holdout", "extension"];
const modes = ["mixed", "0", "1", "2", "3", "4", "lost"];
const methods = ["hybrid", "periodic", "signal", "unbounded"];
const columns = ["hit", "gain", "loss", "checks", "moved", "partial"];
const fmt = (n) => new Intl.NumberFormat("ko-KR").format(n);
const sign = (n) => (n > 0 ? "+" : "") + fmt(n);
function embedded(id) {
  const match = pageSource.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(match, id);
  return match[1];
}
assert.match(pageSource, /connect-src 'none'/);
assert.doesNotMatch(pageSource, /<(?:a|iframe|img|link)\s|<script[^>]*\ssrc=/i);
const embeddedData = JSON.parse(embedded("samples"));
assert.deepEqual(
  embeddedData,
  Object.fromEntries(stores.map((s) => [s, measured[s]])),
);
const compare = vm.runInNewContext(
  embedded("model") + "\ncompare",
  Object.create(null),
  { timeout: 1000 },
);
const cases = [];
for (const store of stores)
  for (const period of [7, 14])
    for (const mode of modes) {
      const source = measured[store][period],
        timings = mode === "mixed" ? 4 : 1;
      const total = timings * source.eligible;
      const result = JSON.parse(
        JSON.stringify(compare(embeddedData, store, mode, period)),
      );
      const reference = source.cases[mode];
      const { hybrid, periodic, signal } = reference;
      const { summary, rows } = result;
      assert.equal(source.eligible % period, 0);
      assert.equal(summary.gain, fmt(hybrid.gain));
      assert.equal(summary.loss, fmt(hybrid.loss));
      assert.equal(summary.vsSignal, sign(hybrid.hit - signal.hit));
      assert.ok(summary.scenario.includes(fmt(source.profiles) + "개"));
      assert.equal(
        summary.budget,
        "방식별 배정 한도 " + fmt(source.allocated * timings) + "회",
      );
      assert.ok(
        summary.extra.includes(fmt(source.partial_events * timings) + "건"),
      );
      assert.ok(
        summary.extra.includes(sign(hybrid.checks - periodic.checks) + "회"),
      );
      assert.equal(
        summary.basis,
        fmt(source.eligible / period) +
          "구간 × 첫 확인 위치 " +
          period +
          "개" +
          (timings === 4 ? " × 지연 시작 위치 4개" : "") +
          " = " +
          fmt(total) +
          "건",
      );
      if (hybrid.hit === periodic.hit)
        assert.equal(summary.headline, "정기와 적중 수가 같아요");
      else
        assert.ok(
          summary.headline.includes(fmt(hybrid.gain - hybrid.loss) + "건 더"),
        );
      if (mode === "lost" || mode === "3" || mode === "4")
        assert.deepEqual(hybrid, periodic);
      if (mode === "lost") assert.equal(signal.checks, 0);
      for (const method of methods) {
        const r = reference[method];
        assert.equal(r.hit, periodic.hit + r.gain - r.loss);
        assert.ok(r.checks <= source.allocated * timings);
        assert.ok(r.moved <= r.checks && r.hit + r.partial <= r.checks);
        assert.deepEqual(
          rows[method].values,
          columns.map((n) => fmt(r[n])),
        );
        const rate = (r.hit / total) * 100;
        assert.ok(Math.abs(rows[method].rate - rate) < 1e-10);
        assert.equal(
          rows[method].score,
          fmt(r.hit) + "건 · " + rate.toFixed(3) + "%",
        );
      }
      cases.push({ store, mode, period, summary, rows });
    }
assert.equal(cases.length, 42);
assert.equal(cases[0].summary.headline, "정기보다 21,575건 더 찾았어요");
assert.equal(cases[0].summary.loss, "1");
assert.equal(
  cases[0].summary.trade,
  "신호만 쓰면 23,930건 덜 찾아요. 지연 제한을 풀면 117건 덜 찾아요.",
);
assert.equal(cases[0].summary.budget, "방식별 배정 한도 1,653,232회");
assert.deepEqual(cases[0].rows.hybrid.values, [
  "74,099",
  "21,576",
  "1",
  "412,529",
  "51,049",
  "28,346",
]);
console.log(
  "PASS 42 retail scenarios, 168 policy rows and mixed-offset accounting",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true });
    page.setDefaultTimeout(8000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(
      await page.locator("#headline").textContent(),
      cases[0].summary.headline,
    );
    assert.equal(await page.locator("#store").inputValue(), "earlier");
    assert.equal(await page.locator("#mode").inputValue(), "mixed");
    assert.equal(await page.locator("#period").inputValue(), "7");
    for (const [id, mode, period] of [
      ["late", "4", 7],
      ["sparse", "0", 14],
      ["mix", "mixed", 7],
    ]) {
      await page.locator("#" + id).click();
      assert.equal(
        await page.locator("#" + id).getAttribute("aria-pressed"),
        "true",
      );
      assert.equal(await page.locator("#mode").inputValue(), mode);
      assert.equal(await page.locator("#period").inputValue(), String(period));
      const values = cases.find(
        (x) => x.store === "earlier" && x.mode === mode && x.period === period,
      );
      assert.equal(
        await page.locator("#trade").textContent(),
        values.summary.trade,
      );
    }
    for (const width of [320, 390, 768, 1060, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const failures = await page.evaluate((items) => {
        const node = (id) => document.getElementById(id);
        const issues = [];
        for (const c of items) {
          for (const key of ["store", "mode", "period"]) {
            const input = node(key);
            input.value = String(c[key]);
            input.dispatchEvent(new Event("change"));
            if (input.value !== String(c[key])) issues.push(key);
          }
          for (const [key, value] of Object.entries(c.summary))
            if (node(key).textContent !== value) issues.push(key);
          for (const [method, row] of Object.entries(c.rows)) {
            if (node("score-" + method).textContent !== row.score)
              issues.push(method + " score");
            if (
              Math.abs(
                parseFloat(node("bar-" + method).style.width) - row.rate,
              ) > 0.001
            )
              issues.push(method + " bar");
            const cells = Array.from(node("row-" + method).cells)
              .slice(1)
              .map((td) => td.textContent);
            if (JSON.stringify(cells) !== JSON.stringify(row.values))
              issues.push(method + " cells");
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            issues.push("overflow");
        }
        return issues;
      }, cases);
      assert.deepEqual(
        failures,
        [],
        "viewport " + width + ": " + failures.slice(0, 8).join(", "),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "42 scenarios × 5 viewports and all three shortcuts",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
