"use strict";
// Recompute all cells from archived wire counts. --data-only also works without Playwright.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const filename = path.join(root, "docs/renew-cohort.ko.html");
const html = fs.readFileSync(filename, "utf8");
function embedded(id) {
  const match = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(match, id);
  return match[1];
}
const input = JSON.parse(embedded("cohort-data"));
const compute = vm.runInNewContext(
  embedded("model") + "\ncompare",
  Object.create(null),
  { timeout: 1000 },
);
const measured = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results", "measured", "catch-renew-" + name + ".json"),
      "utf8",
    ),
  ).panels;
const ids = measured("ids");
const archive = measured("cohort");
const source = measured("signal-cost");
const prompt = measured("prompt");
const rows = Object.entries(archive).flatMap(([season, panel]) =>
  Object.entries(panel.regions).map(([cc, region]) => {
    const body = source[season].feeds[cc];
    return {
      lists: region.lists,
      series: ids[season][cc],
      fee: body.bodies * 512 + body.gzip,
      method: prompt[season].regions[cc],
    };
  }),
);
const widths = [4, 16, 64, 256],
  sizes = [1, 4, 16, 64],
  periods = [7, 14],
  delays = [1, 2, 4, 7, 14],
  modes = ["pool", "feed_only"];
const sum = (fn) => rows.reduce((acc, row) => acc + fn(row), 0);
assert.equal(rows.length, 16);
function measure(w, n, k, signal, mode, format = "old") {
  const duration = signal ? String(k) : "periodic";
  const slices = rows.map(({ lists, fee, series }) => {
    const batch = lists[w].hosts[mode === "pool" ? n : 1][duration];
    const charge = batch.request + batch.gzip + 512 * batch.calls;
    const subtotal =
      signal && format === "delta"
        ? series[k].delta.gzip + 512 * series[k].calls
        : fee * k;
    return {
      charge,
      total: charge + (signal ? (64 / n) * subtotal : 0),
      calls: batch.calls,
      items: batch.items,
    };
  });
  const add = (name) => slices.reduce((acc, s) => acc + s[name], 0);
  const wins = {};
  for (const period of periods) {
    wins[period] = slices.filter((slice, i) => {
      const base = rows[i].lists[w].hosts[mode === "pool" ? n : 1].periodic;
      return (
        slice.total * period <=
        (base.request + base.gzip + 512 * base.calls) * k
      );
    }).length;
  }
  return {
    bytes: add("total"),
    d: 1024 * k,
    calls: add("calls"),
    rows: add("items"),
    charge: add("charge"),
    wins,
  };
}
const cases = [];
for (const k of periods) {
  const thresholds = rows.map(({ fee, method }) => {
    const n = method.stats.enrolled;
    const checks = method.cases[k];
    const delta = checks.base.periodic_checks - checks.delays.p0.checks;
    return Math.ceil((fee * n * k) / (4096 * delta));
  });
  assert.deepEqual(
    [Math.min(...thresholds), Math.max(...thresholds)],
    k === 7 ? [4, 6] : [8, 11],
  );
}
for (const w of widths) {
  const reference = input[w];
  assert.equal(
    reference.count,
    sum((r) => r.lists[w].grade.counts.eligible),
  );
  for (const k of delays) {
    const key = "e" + k;
    assert.equal(
      reference.grade[key],
      sum((r) => r.lists[w].grade[key].hit),
    );
    assert.equal(
      reference.stopped[k],
      sum((r) => r.lists[w].grade[key].gap + r.lists[w].grade[key].panel),
    );
  }
  for (const k of periods)
    assert.equal(
      reference.grade["p" + k],
      sum((r) => r.lists[w].grade["p" + k].hit),
    );
  for (const n of sizes)
    for (const mode of modes)
      for (const format of ["old", "delta"])
        for (const period of periods)
          for (const delay of delays) {
            const p = measure(w, n, period, false, mode);
            const e = measure(w, n, delay, true, mode, format);
            const expected = reference[mode][n];
            assert.deepEqual(expected["p" + period], p);
            assert.deepEqual(
              format === "delta"
                ? { ...expected["e" + delay], ...expected["d" + delay] }
                : expected["e" + delay],
              e,
            );
            const result = compute(input, w, n, period, delay, mode, format);
            const a = p.bytes / p.d,
              b = e.bytes / e.d;
            assert.equal(
              result.periodic,
              Math.round(a).toLocaleString("ko-KR") + " B",
            );
            assert.equal(
              result.trigger,
              Math.round(b).toLocaleString("ko-KR") + " B",
            );
            assert.equal(
              result.ratio,
              "주기 전송량 ÷ 신호 전송량 = " + (a / b).toFixed(2) + "배",
            );
            assert.equal(
              result.winner,
              b < a ? "신호" : b > a ? "주기" : "동일",
            );
            assert.equal(
              result.percent,
              ((100 * Math.abs(a - b)) / Math.max(a, b)).toFixed(1) + "%",
            );
            assert.equal(result.periodicRows, (p.rows / p.calls).toFixed(2));
            assert.equal(result.eventRows, (e.rows / e.calls).toFixed(2));
            const pRate =
              (100 * reference.grade["p" + period]) /
              (reference.count * period);
            const eRate =
              (100 * reference.grade["e" + delay]) / (reference.count * delay);
            assert.equal(result.pRate, pRate.toFixed(3) + "%");
            assert.equal(result.eRate, eRate.toFixed(3) + "%");
            if (format === "delta") {
              assert.ok(
                result.impact.includes(
                  delay === 1 ? "모두 매 판" : "함께 달라져요",
                ),
              );
            }
            assert.equal(
              Number.parseFloat(result.difference),
              Number((eRate - pRate).toFixed(2)),
            );
            cases.push({
              w,
              n,
              mode,
              format,
              period,
              delay,
              expected: JSON.parse(JSON.stringify(result)),
            });
          }
}
assert.equal(cases.length, 640);
console.log(
  "PASS 640 independent cohort comparisons and both single-item thresholds",
);
const dense = compute(input, 256, 64, 7, 7, "pool", "delta"),
  solo = compute(input, 4, 1, 7, 7, "pool", "delta");
assert.equal(dense.ratio, "주기 전송량 ÷ 신호 전송량 = 21.08배");
assert.equal(dense.pRate, "99.736%");
assert.equal(dense.pRate, dense.eRate);
assert.equal(dense.periodic, "23,106 B");
assert.equal(dense.trigger, "1,096 B");
assert.equal(solo.trigger, "37,205 B");
assert.equal(solo.periodic, "7,603 B");
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ offline: true, locale: "ko-KR" });
    page.setDefaultTimeout(8000);
    const url = pathToFileURL(filename).href,
      errors = [],
      requests = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(await page.locator("#matrix button").count(), 16);
    assert.equal(await page.locator("#trigger").innerText(), "3,041 B");
    await page.locator("#pick-256-1").click();
    assert.equal(await page.locator("#periodic").innerText(), "24,466 B");
    assert.equal(await page.locator("#trigger").innerText(), "153,103 B");
    for (const [id, preset] of [
      ["dense", dense],
      ["solo", solo],
    ]) {
      await page.locator("#" + id).click();
      assert.equal(
        await page.locator("#" + id).getAttribute("aria-pressed"),
        "true",
      );
      for (const key of ["periodic", "trigger", "ratio", "pRate", "eRate"])
        assert.equal(await page.locator("#" + key).innerText(), preset[key]);
    }
    for (const width of [320, 390, 768, 1080, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        "horizontal overflow " + width,
      );
    }
    const report = await page.evaluate((cases) => {
      const node = (id) => document.getElementById(id);
      const failed = [];
      for (const { w, n, period, delay, mode, format, expected } of cases) {
        for (const [id, value] of [
          ["period", period],
          ["delay", delay],
          ["sharing", mode],
          ["format", format],
        ]) {
          const control = node(id);
          if (control.value !== String(value)) {
            control.value = String(value);
            control.dispatchEvent(new Event("change"));
          }
        }
        const button = node("pick-" + w + "-" + n);
        button.click();
        if (
          button.getAttribute("aria-pressed") !== "true" ||
          document.querySelectorAll("#matrix [aria-pressed=true]").length !== 1
        )
          failed.push("active cell");
        if (button.textContent !== expected.winner + expected.percent)
          failed.push("matrix");
        if (
          !node("contrast").textContent.includes(period === 14 ? "8~11" : "4~6")
        )
          failed.push("threshold");
        for (const key of [
          "periodic",
          "trigger",
          "headline",
          "selected",
          "wins",
          "parts",
          "ratio",
          "impact",
          "periodicRows",
          "eventRows",
          "pRate",
          "eRate",
          "difference",
          "wait",
          "scope",
          "periodicCalls",
          "eventCalls",
        ]) {
          if (node(key).textContent !== expected[key])
            failed.push([key, w, n, period, delay, mode]);
        }
      }
      return failed;
    }, cases);
    assert.deepEqual(report, []);
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "640 interactive decisions and 5 viewport widths",
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
