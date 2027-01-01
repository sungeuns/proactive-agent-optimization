"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const script = require.resolve("../tools/refill_demo.cjs");
const frames = require("../examples/rejoin/offers.json");
function launch(...args) {
  const p = spawnSync(process.execPath, [script, ...args], {
    timeout: 15000,
    encoding: "utf8",
    cwd: __dirname,
  });
  assert.ifError(p.error);
  return p;
}
test("The replay opens a loopback port only with explicit local approval", () => {
  for (const args of [
    [],
    ["--json"],
    ["--allow-local", "--bad"],
    ["--allow-local", "--json", "extra"],
  ]) {
    const p = launch(...args);
    assert.equal(p.status, 1);
    assert.equal(p.stdout, "");
    assert.match(p.stderr, /--allow-local/);
  }
});

test("Grouped agents use one fresh cart per eligible attempt and no repeated reports", () => {
  const p = launch("--allow-local", "--json");
  assert.equal(p.status, 0, p.stderr);
  const { source, transport, items, runs } = JSON.parse(p.stdout);
  assert.deepEqual([source, transport, items], ["recorded-carts", "loopback-sse", 5]);
  assert.deepEqual(
    runs.map((r) => [r.mode, r.maxChecks, r.opens, r.cartCount, r.reportCount]),
    [
      ["once", 1, 1, 4, 2],
      ["reopen", 2, 2, 6, 4],
      ["repeat", 2, 1, 6, 4],
    ],
  );
  for (const r of runs) {
    const seen = new Set(),
      checks = [],
      reports = [];
    for (let step = 1; step <= r.maxChecks; step++) {
      for (const c of Object.values(frames[step].carts)) {
        const item = c.sku;
        if (
          seen.has(item) ||
          c.status !== "ready" ||
          c.total - c.shipping > 97000 ||
          c.total > 100000
        )
          continue;
        const fault = step === 1 ? ({ A0: "lost", A2: "unbound" }[item] ?? null) : null;
        checks.push({ step, item, fault });
        if (fault) continue;
        reports.push({ step, item, total: c.total });
        seen.add(item);
      }
    }
    assert.deepEqual(r.checks, checks);
    assert.deepEqual(r.reports, reports);
    assert.equal(
      r.jsonBytes,
      r.bodyBytes.reduce((a, b) => a + b, 0),
    );
  }
  const [first, reopen, repeat] = runs;
  assert.equal(first.bodyBytes.length, 1);
  assert.deepEqual(reopen.bodyBytes, [...first.bodyBytes, ...first.bodyBytes]);
  assert.equal(repeat.bodyBytes.length, 2);
  assert.equal(repeat.bodyBytes[0], first.jsonBytes);
  assert(repeat.bodyBytes[1] > 0 && repeat.jsonBytes < reopen.jsonBytes);
});

test("Korean CLI distinguishes recorded carts, first-round faults and the three host callbacks", () => {
  const p = launch("--allow-local");
  assert.equal(p.status, 0, p.stderr);
  assert.match(p.stdout, /기록된 비회원 카트/);
  assert.match(p.stdout, /A0.*누락.*A2/);
  assert.match(p.stdout, /재접속.*연결 2회.*후보 4건/);
  assert.match(p.stdout, /반복.*연결 1회.*후보 4건/);
  assert.match(p.stdout, /A0 100,000원\(2회차\)/);
  assert.match(p.stdout, /quote.*save.*report/);
});
