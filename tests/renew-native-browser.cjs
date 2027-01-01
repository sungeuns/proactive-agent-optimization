"use strict";
// Check the explorer against individual HTTP, callback, SQL and CPU observations.
// --data-only never imports Playwright and requires only the archived results.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-native.ko.html");
const html = fs.readFileSync(file, "utf8");
const read = (name) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured", "catch-renew-" + name + ".json"),
      "utf8",
    ),
  );
const measured = read("native"),
  earlier = read("quote");
function embedded(id) {
  const part = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(part, id);
  return part[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|img|iframe|link)\s|<script[^>]*\ssrc=|\bfetch\(|\bWebSocket\(/i,
);
const data = JSON.parse(embedded("observed"));
const { compare, chart } = vm.runInNewContext(
  embedded("model") + "\n({compare,chart})",
  Object.create(null),
  { timeout: 1000 },
);
const sum = (rows, fn = (x) => x) =>
  rows.reduce((total, row) => total + fn(row), 0);
const arms = { prior: measured.baseline, single: measured.native };
const checks = 168;
assert.equal(data.rows.length, checks);
assert.equal(earlier.rows.length, checks);
assert.deepEqual(data.meta.original, {
  cpu: sum(
    earlier.rows.flatMap((r) => r[11]),
    (c) => c[7],
  ),
  sql: sum(
    earlier.rows.flatMap((r) => r[11]),
    (c) => c[6],
  ),
});
const actual = earlier.rows.map((r) => ({
  kind: r[0],
  step: r[1],
  free: r[5] === 0,
  match: true,
}));
for (const [arm, source] of Object.entries(arms)) {
  const { rows, summary, controls } = source;
  assert.equal(rows.length, checks);
  const width = arm === "prior" ? 3 : 1;
  const requests = rows.flatMap((r) => r[11]);
  assert.equal(requests.length, width * checks);
  assert.equal(summary.internal_requests, requests.length);
  assert.equal(summary.connections, 30);
  assert.equal(summary.success, checks);
  assert.equal(summary.orders, 0);
  assert.equal(summary.errors, 0);
  assert.equal(summary.callbacks, checks * 3);
  assert.equal(
    summary.bootstrap_sql,
    sum(requests, (c) => c[5]),
  );
  assert.equal(
    summary.handler_sql,
    sum(requests, (c) => c[6] - c[5]),
  );
  assert.equal(
    summary.sql,
    sum(requests, (c) => c[6]),
  );
  assert.equal(
    summary.php_cpu_us,
    sum(requests, (c) => c[7]),
  );
  assert.equal(
    summary.handler_writes,
    sum(requests, (c) => c[10]),
  );
  assert.equal(
    summary.internal_bytes,
    sum(requests, (c) => sum(c.slice(0, 4))),
  );
  assert.deepEqual(data.meta[arm], {
    expired: controls.expired.held,
    stock: controls.sold_out.held,
    total:
      sum(rows, (r) => sum(r[8]) + sum(r[9].slice(4))) + earlier.summary.public,
    session_upserts: sum(requests, (c) => c[12][0]),
    session_deletes: sum(requests, (c) => c[12][1]),
    orders: source.after,
    sessions: requests.at(-1)[8],
    session_bytes: requests.at(-1)[9],
    peak_sessions: Math.max(...requests.map((c) => c[8])),
    peak_session_bytes: Math.max(...requests.map((c) => c[9])),
  });
  assert.ok(data.meta[arm].expired && data.meta[arm].stock);
  assert.equal(controls.expired.status, 408);
  assert.equal(controls.expired.internal_requests, 0);
  assert.equal(controls.sold_out.status, 502);
  assert.equal(controls.sold_out.internal_requests, width);
  assert.deepEqual(controls.sold_out.controller_statuses, [200, 200, 400]);
  assert.equal(data.meta[arm].total, earlier.summary.total);
  assert.equal(data.meta[arm].session_upserts, summary.session_upserts);
  assert.equal(data.meta[arm].session_deletes, summary.session_deletes);
  for (const key of [
    "sessions",
    "session_bytes",
    "peak_sessions",
    "peak_session_bytes",
  ])
    assert.equal(summary[key], data.meta[arm][key]);
  rows.forEach((r, index) => {
    assert.deepEqual(r.slice(0, 7), earlier.rows[index].slice(0, 7));
    assert.equal(r[7], 200);
    assert.deepEqual(r.slice(8, 10), earlier.rows[index].slice(8, 10));
    assert.equal(r[4] + r[5], r[6]);
    const trace = r[11];
    assert.equal(trace.length, width);
    assert.deepEqual(
      trace.flatMap((c) => c[11]),
      [200, 200, 201],
    );
    assert.ok(trace.every((c) => c[7] > 0 && c[5] <= c[6] && c[6] >= c[10]));
    actual[index][arm] = {
      cpu: sum(trace, (c) => c[7]),
      sql: sum(trace, (c) => c[6]),
      boot: sum(trace, (c) => c[5]),
      writes: sum(trace, (c) => c[10]),
      calls: trace.length,
      bytes: sum(trace, (c) => c[0] + c[1] + c[2] + c[3]),
      callbacks: sum(trace, (c) => c[4]),
    };
  });
}
assert.deepEqual(data.rows, actual);
assert.equal(actual.filter((r) => r.free).length, 12);
const groups = {
  all: actual,
  skip: actual.slice(1),
  A: actual.slice(0, 51),
  B: actual.slice(51, 111),
  fare: actual.slice(111),
};
const metrics = ["cpu", "sql", "calls", "writes", "bytes", "callbacks"];
const fmt = (n) => n.toLocaleString("ko-KR");
const decimal = new Intl.NumberFormat("ko-KR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
function quantity(key, value, by) {
  const cost = value / (by * (key === "cpu" ? 1000 : 1));
  const text =
    key === "cpu" || !Number.isInteger(cost) ? decimal.format(cost) : fmt(cost);
  return text + (key === "cpu" ? " ms" : key === "bytes" ? " B" : "회");
}
const jobs = [];
let count = 0;
for (const [group, records] of Object.entries(groups)) {
  const n = records.length;
  if (["A", "B", "fare"].includes(group))
    assert.ok(records.every((r) => r.kind === group));
  const sums = { prior: {}, single: {} };
  for (const arm of Object.keys(arms))
    for (const key of [...metrics, "boot"]) {
      let total = 0;
      sums[arm][key] = [0, ...records.map((r) => (total += r[arm][key]))];
    }
  for (const metric of metrics) {
    const draw = chart(data, group, metric);
    const highest = Math.max(1, sums.prior[metric][n], sums.single[metric][n]);
    assert.equal(draw.max, highest);
    for (const arm of Object.keys(arms)) {
      assert.equal(draw[arm].length, n + 1);
      draw[arm].forEach(([x, y], index) => {
        assert.ok(Math.abs(x / 500 - index / n) < 1e-9);
        assert.ok(
          Math.abs(y / 180 - 1 + sums[arm][metric][index] / highest) < 1e-9,
        );
      });
    }
    for (const mode of ["one", "sum"]) {
      const probes = [],
        values = [];
      const points = new Set([1, 10, Math.ceil(n / 2), n]);
      for (let k = 1; k <= n; k++) {
        const model = compare(data, group, metric, mode, k);
        const { fields, totals, higher, bar } = model;
        const unit = mode === "one" ? k : 1;
        for (const key of metrics) {
          const a = sums.prior[key][k],
            b = sums.single[key][k];
          assert.equal(totals[key][0], quantity(key, a, unit));
          assert.equal(totals[key][1], quantity(key, b, unit));
          assert.equal(
            totals[key][2],
            b ? (a / b).toFixed(2) + "배" : "계산 불가",
          );
          assert.equal(
            totals[key][3],
            a
              ? (b > a ? "+" : "") + (((b - a) * 100) / a).toFixed(1) + "%"
              : "계산 불가",
          );
        }
        const base = sums.prior[metric][k],
          trial = sums.single[metric][k];
        assert.equal(fields.prior, totals[metric][0]);
        assert.equal(fields.single, totals[metric][1]);
        assert.equal(fields.priorSum, quantity(metric, base, 1));
        assert.equal(fields.singleSum, quantity(metric, trial, 1));
        assert.equal(fields.correct, k + " / " + k + "건");
        assert.equal(fields.selectedN, k + " / " + n + "건");
        assert.equal(
          fields.free,
          records.slice(0, k).filter((r) => r.free).length + "건",
        );
        assert.equal(
          fields.steps,
          [0, 1, 2]
            .map((s) => records.slice(0, k).filter((r) => r.step === s).length)
            .join(" / ") + "건",
        );
        assert.ok(
          fields.headline.includes(
            base === trial ? "동일" : base > trial ? "감소" : "증가",
          ),
        );
        assert.equal(higher, trial > base);
        assert.ok(Math.abs(bar[0] - base / Math.max(1, base, trial)) < 1e-9);
        assert.ok(Math.abs(bar[1] - trial / Math.max(1, base, trial)) < 1e-9);
        for (const arm of Object.keys(arms)) {
          const boot = sums[arm].boot[k];
          const after = sums[arm].sql[k] - boot;
          assert.ok(
            fields.split.includes(
              quantity("sql", boot, unit) +
                " + " +
                quantity("sql", after, unit),
            ),
          );
        }
        assert.ok(!JSON.stringify(fields).match(/undefined|NaN|Infinity/));
        if (points.has(k)) probes.push({ k, ...model });
        values.push([
          fields.prior,
          fields.single,
          fields.headline,
          fields.correct,
        ]);
        count++;
      }
      jobs.push({ group, metric, mode, n, values, probes, points: draw });
    }
  }
}
assert.equal(count, 6036);
assert.equal(jobs.length, 60);
assert.throws(() => compare(data, "all", "cpu", "one", 169), /실측 범위 밖/);
assert.throws(() => compare(data, "all", "cpu", "sum", 0), /실측 범위 밖/);
assert.throws(() => compare(data, "A", "sql", "sum", 52), /실측 범위 밖/);
console.log(
  "PASS two matched 168-check traces, six metrics, 60 cumulative graphs and",
  count,
  "observed prefixes",
);
if (process.argv.includes("--data-only")) process.exit(0);
async function main() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true });
    page.setDefaultTimeout(10000);
    const errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(await page.locator("#group").inputValue(), "all");
    assert.equal(await page.locator("#metric").inputValue(), "cpu");
    assert.equal(await page.locator("#mode").inputValue(), "one");
    assert.equal(await page.locator("#count").inputValue(), "168");
    assert.match(
      await page.locator("#boundary").textContent(),
      /10\.69배.*235,951 B/,
    );
    assert.match(
      await page.locator("#sessions").textContent(),
      /168행.*394,248 B.*0행.*0 B/,
    );
    assert.match(
      await page.locator("#changes").textContent(),
      /336회.*0회.*0회.*168회/,
    );
    for (const [id, n] of [
      ["first", 1],
      ["ten", 10],
      ["half", 84],
      ["full", 168],
    ]) {
      await page.locator("#" + id).click();
      assert.equal(
        await page.locator("#" + id).getAttribute("aria-pressed"),
        "true",
      );
      assert.equal(await page.locator("#count").inputValue(), String(n));
    }
    for (const id of ["expired", "stock"])
      assert.ok(
        (await page.locator("#" + id).textContent()).includes(
          "두 방식 모두 보류",
        ),
      );
    await page.locator("#plot").click();
    assert.equal(await page.locator("#count").inputValue(), "84");
    for (const width of [320, 390, 768, 1080, 1440]) {
      await page.setViewportSize({ width, height: 940 });
      const issues = await page.evaluate(
        ({ runs, full, metrics }) => {
          const el = (id) => document.getElementById(id),
            issues = [];
          const slider = el("count");
          function set(k) {
            slider.value = String(k);
            slider.dispatchEvent(new Event("input"));
          }
          for (const job of runs) {
            const fail = (reason) => {
              if (issues.length < 8)
                issues.push([
                  job.group,
                  job.metric,
                  job.mode,
                  slider.value,
                  reason,
                ]);
            };
            for (const id of ["group", "metric", "mode"]) {
              const node = el(id);
              node.value = job[id];
              node.dispatchEvent(new Event("change"));
              if (node.value !== job[id]) fail(id);
            }
            el("pick-" + job.metric).click();
            if (
              el("pick-" + job.metric).getAttribute("aria-pressed") !== "true"
            )
              fail("active");
            if (document.querySelectorAll("#totals tr.active").length !== 1)
              fail("highlight");
            if (slider.max !== String(job.n)) fail("max");
            for (const arm of ["prior", "single"]) {
              const d = el(arm + "Curve").getAttribute("d");
              const expected = job.points[arm]
                .map(
                  ([x, y], i) =>
                    (i ? "L" : "M") + x.toFixed(3) + " " + y.toFixed(3),
                )
                .join(" ");
              if (d !== expected) fail("curve");
            }
            if (full)
              for (let k = 1; k <= job.n; k++) {
                set(k);
                ["prior", "single", "headline", "correct"].forEach((id, j) => {
                  if (el(id).textContent !== job.values[k - 1][j]) fail(id);
                });
              }
            for (const probe of job.probes) {
              set(probe.k);
              for (const [key, value] of Object.entries(probe.fields))
                if (el(key).textContent !== value) fail(key);
              metrics.forEach((metric, i) => {
                const cells = Array.from(el("totals").rows[i].cells)
                  .slice(1)
                  .map((td) => td.textContent);
                if (
                  JSON.stringify(cells) !== JSON.stringify(probe.totals[metric])
                )
                  fail("metric " + metric);
              });
              for (const [i, arm] of ["prior", "single"].entries()) {
                const [x, y] = job.points[arm][probe.k];
                const point = el(arm + "Point");
                if (
                  Math.abs(Number(point.getAttribute("cx")) - x) > 1e-4 ||
                  Math.abs(Number(point.getAttribute("cy")) - y) > 1e-4
                )
                  fail("marker");
                if (
                  Math.abs(
                    parseFloat(el(arm + "Bar").style.width) -
                      100 * probe.bar[i],
                  ) > 0.001
                )
                  fail("bar");
              }
              if (document.documentElement.scrollWidth > window.innerWidth)
                fail("overflow");
            }
          }
          return issues;
        },
        { runs: jobs, full: width === 1440, metrics },
      );
      assert.deepEqual(
        issues,
        [],
        "viewport " + width + " " + JSON.stringify(issues),
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "five widths, stock controls, 6,036 scale selections",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
