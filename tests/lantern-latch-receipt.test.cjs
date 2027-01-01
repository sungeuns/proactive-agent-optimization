"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-receipt.ko.html");
const html = readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script>(.*?)<\/script>/gs)];
assert.equal(scripts.length, 1);
const simulate = vm.runInNewContext(
  scripts[0][1] + "\nsimulate",
  {},
  {
    timeout: 2000,
  },
);
const columns = ["first", "late", "missed", "duplicates", "displays"];

test("the offline calculator has no secondary scripts, remote calls or storage", () => {
  assert.equal(html.match(/<script\b/gi).length, 1);
  assert.doesNotMatch(
    html,
    /localStorage|sessionStorage|indexedDB|document\.cookie|XMLHttpRequest|\.sendBeacon|\bfetch\s*\(|<iframe\b|innerHTML|insertAdjacentHTML/i,
  );
  const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
  assert.equal(ids.length, new Set(ids).size);
});

function paths() {
  const rows = [
    Array(22).fill(100001),
    [100001, ...Array(21).fill(95000)],
    [
      100001,
      ...Array(21)
        .fill(0)
        .map((_, i) => (i % 2 ? 95001 : 94999)),
    ],
  ];
  // Fixed seed. Include plateaus, one-unit changes either side of the
  // inclusive threshold, repeated totals, and entirely hidden crossings.
  let state = 421;
  function next() {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state >>> 16;
  }
  for (let i = 0; i < 256; ++i) {
    const first = 100000 + next();
    const cap = Math.floor((95 * first) / 100);
    const prices = [first];
    while (prices.length < 22) {
      prices.push(next() % 5 === 0 ? prices.at(-1) : cap + (next() % 5) - 2);
    }
    rows.push(prices);
  }
  return rows;
}

test("259 paths × three visit schedules × three retry counts agree with Python for all eight policies", () => {
  const rows = paths();
  assert.equal(new Set(rows.map((row) => row.join(","))).size, 259);
  const oracle = `
import json, sys
from optional import lantern_latch_receipt_field as field

for i, values in enumerate(json.loads(sys.argv[1])):
    for stride in field.STRIDES:
        counts, events = field.observe([(price, 0) for price in values], stride)
        arrivals = {day: new for day, _, new, _ in events}
        visits = [dict(day=d, active=d in arrivals, fresh=arrivals.get(d, False))
                  for d in range(stride, len(values), stride)]
        for retries in field.RETRIES:
            expected = dict(visits=visits, started=counts["started"], expired=counts["expired"],
                            open=counts["open_at_visit"], policies={
                                k: field.receipt(events, retries, k) for k in field.POLICIES
                            })
            print(json.dumps([i, stride, retries, expected]))
`;
  const result = spawnSync(
    "python3",
    ["-B", "-c", oracle, JSON.stringify(rows)],
    {
      cwd: root,
      stdio: ["ignore", "pipe", "pipe"],
      encoding: "utf8",
      timeout: 30000,
      maxBuffer: 4 * 1024 * 1024,
    },
  );
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr);
  const lines = result.stdout.trim().split("\n");
  assert.equal(lines.length, rows.length * 9);
  for (const line of lines) {
    const [index, stride, retries, expected] = JSON.parse(line);
    const prices = rows[index];
    const cap = Math.floor((prices[0] * 95) / 100);
    const actual = simulate(prices.slice(), cap, stride, retries);
    assert.deepEqual(
      structuredClone(actual),
      expected,
      JSON.stringify({ prices, cap, stride, retries }),
    );
  }
});

test("a custom cap can hide a full episode and separate two visits with identical totals", () => {
  const values = [120, 80, 110, 80, 81, 79, 80];
  const { started, expired, open, policies } = simulate(values, 80, 3, 4);
  assert.deepEqual([started, expired, open], [3, 1, 2]);
  const stats = (key) => columns.map((col) => policies[key][col]);
  assert.deepEqual(stats("none"), [2, 0, 0, 8, 10]);
  for (const key of ["prior", "two", "amount", "sku"]) {
    assert.deepEqual(stats(key), [1, 0, 1, 0, 1]);
  }
  assert.deepEqual(stats("origin"), [2, 0, 0, 0, 2]);
});

test("the last day is checked even between visits and bounds are enforced", () => {
  const result = simulate([120, 80, 130, 120, 80], 80, 3, 0);
  assert.deepEqual(structuredClone(result.visits), [
    { day: 3, active: false, fresh: false },
    { day: 4, active: true, fresh: true },
  ]);
  assert.deepEqual([result.started, result.expired, result.open], [2, 1, 1]);
  for (const prices of [
    [120],
    [80, 70],
    [120, 0],
    [120, -1],
    [120, NaN],
    [120, 1.5],
    [120, 1e12],
    Array(34).fill(120),
  ]) {
    assert.throws(() => simulate(prices, 80, 3, 0));
  }
  for (const opts of [
    [0, 1, 0],
    [80, 2, 1],
    [80, 1, -1],
  ]) {
    assert.throws(() => simulate([120, 80], ...opts));
  }
});

const compareSignals = vm.runInNewContext(
  scripts[0][1] + "\ncompareSignals",
  {},
  { timeout: 2000 },
);

test("candidate checks and delays agree with independent Python wake schedules", () => {
  const values = paths();
  const source = `
import sys,json
from optional import lantern_latch_receipt_wake as w
for v in json.loads(sys.argv[1]):
    doc = w.empty()
    w.record(doc, [(x,0) for x in v])
    for name in ("perfect","lost_8_14"):
        group = doc["scenarios"][name]
        print(json.dumps([[group[k][q] for q in ("visits","first","delayed","missed")]
           for k in ("daily","weekly","change","fall","fall_weekly","five")]))
`;
  const p = spawnSync("python3", ["-B", "-c", source, JSON.stringify(values)], {
    cwd: root,
    encoding: "utf8",
    timeout: 30000,
  });
  assert.ifError(p.error);
  assert.equal(p.status, 0, p.stderr);
  const expected = p.stdout
    .trim()
    .split("\n")
    .map((x) => JSON.parse(x));
  assert.equal(expected.length, values.length * 2);
  for (const v of values) {
    const cap = Math.floor((v[0] * 95) / 100);
    for (const gap of [false, true]) {
      const rows = compareSignals(v, cap, 7, gap);
      const scores = Array.from(rows, (r) => [
        r.visits,
        r.same,
        r.delayed,
        r.missed,
      ]);
      assert.deepEqual(scores, expected.shift());
    }
  }
});

if (process.env.LANTERN_FEED_BROWSER === "1") {
  test(
    "offline mobile and desktop edits, invalid data, bounds, reset and rendered scores",
    { timeout: 60000 },
    async () => {
      const { chromium } = require("playwright");
      const browser = await chromium.launch();
      const url = pathToFileURL(file).href;
      try {
        for (const width of [360, 1280]) {
          const page = await browser.newPage({
            locale: "ko-KR",
            viewport: { width, height: 800 },
            isMobile: width < 600,
            hasTouch: width < 600,
            offline: true,
            serviceWorkers: "block",
          });
          const unexpected = [];
          page.on("request", (request) => {
            if (request.url() !== url) unexpected.push(request.url());
          });
          page.on("pageerror", (e) => unexpected.push(e.message));
          page.on("console", (m) => {
            if (m.type() === "error") unexpected.push(m.text());
          });
          page.setDefaultTimeout(4500);
          await page.goto(url);
          const by = (id) => page.locator("#" + id);
          const fits = async () =>
            assert.ok(
              await page.evaluate(
                () => document.documentElement.scrollWidth <= window.innerWidth,
              ),
              "unexpected horizontal page scroll at width " + width,
            );
          async function check() {
            const values = (await by("prices").inputValue())
              .trim()
              .split("\n")
              .map(Number);
            const [cap, stride, retries] = await Promise.all(
              ["cap", "stride", "retries"].map(async (id) =>
                Number(await by(id).inputValue()),
              ),
            );
            const expected = simulate(values, cap, stride, retries);
            await by("report").waitFor();
            assert.equal(
              await page.locator("#chart circle").count(),
              values.length,
            );
            for (const id of ["started", "open", "expired"]) {
              assert.equal(
                (await by(id).textContent()).trim(),
                String(expected[id]),
              );
            }
            const rows = await page
              .locator("tbody tr[data-key]")
              .evaluateAll((items) =>
                items.map((tr) => [
                  tr.dataset.key,
                  ...Array.from(tr.cells)
                    .slice(1)
                    .map((cell) => cell.textContent.trim()),
                ]),
              );
            assert.equal(new Set(rows.map(([key]) => key)).size, 8);
            assert.equal(rows.length, 8);
            for (const [key, ...scores] of rows) {
              assert.deepEqual(
                scores,
                columns.map((col) => String(expected.policies[key][col])),
                key,
              );
            }
            await fits();
          }
          await by("reset").click();
          const demo = await by("prices").inputValue();
          assert.equal(await page.locator("#signals tr").count(), 6);
          const baseline = await by("signals").innerText();
          await by("lost").check();
          assert.notEqual(await by("signals").innerText(), baseline);
          await by("reset").click();
          assert.equal(await by("signals").innerText(), baseline);
          assert.equal(demo.trim().split("\n").length, 22);
          await by("run").click();
          await check();
          await by("cap").fill("80");
          for (const [prices, stride, retries] of [
            [[120, 80, 110, 80, 81, 79, 80], "3", "4"],
            [[120, 80, 79, 120, 80, 78], "1", "0"],
            [[120, 80], "7", "1"],
            [[120, ...Array(32).fill(80)], "7", "4"],
          ]) {
            await by("prices").fill(prices.join("\n"));
            await by("stride").selectOption(stride);
            await by("retries").selectOption(retries);
            await by("run").press("Enter");
            await check();
          }
          for (const [prices, cap] of [
            ["120", "80"],
            ["120\n80", "120"],
            ["120\n80", ""],
            ["120\n79.5", "80"],
            ["120\n-1", "80"],
            ["120\n9007199254740993", "80"],
            ["120\n<img src=x>", "80"],
            [Array(34).fill(120).join("\n"), "80"],
          ]) {
            await by("prices").fill(prices);
            await by("cap").fill(cap);
            await by("run").click();
            await by("error").waitFor();
            assert.ok((await by("error").textContent()).trim(), prices);
            assert.ok(await by("report").isHidden(), prices);
            await fits();
          }
          await by("reset").click();
          assert.equal(await by("prices").inputValue(), demo);
          await by("run").click();
          await check();
          assert.ok(
            (await by("error").isHidden()) ||
              !(await by("error").textContent()).trim(),
          );
          await page.close();
          assert.deepEqual(unexpected, []);
        }
      } finally {
        await browser.close();
      }
    },
  );
}
