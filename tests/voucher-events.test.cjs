"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { inspect, verify, out } = require("../optional/voucher_events.cjs");
const sample = (...prices) =>
  inspect([[...prices, ...Array(15 - prices.length).fill(0)]], 1000, "fixed");

test("distinguish repeated price in loss band, exit/re-entry and same-price return", () => {
  const { counts: c, runs: r } = sample(1000, 1001, 999, 1000, 0, 1000);
  assert.deepEqual([c.entries, c.firstEver, c.afterGap, c.sameReturn], [3, 1, 1, 1]);
  assert.deepEqual([r.daily.checks, r.changed.checks, r.changed.hits], [5, 4, 2]);
  assert.deepEqual([r.changedRisk.checks, r.entry.checks, r.returned.hits], [4, 3, 3]);
});

test("carry-over of risk skips changed-price return inside band", () => {
  const { counts: c, runs: r } = sample(999, 1000, 0, 0, 1001);
  assert.deepEqual([c.riskReturn, c.sameReturn, r.carry.hits, r.changed.hits], [1, 0, 1, 2]);
  assert.deepEqual([r.entry.checks, r.allFirst.checks, r.entry.first], [2, 3, 1]);
});

test("coupon amount and upper boundary", () => {
  const { counts: c } = sample(100, 99, 1100, 1099);
  assert.deepEqual([c.eligible, c.observed, c.lossDays], [3, 4, 1]);
});

for (const [shock, price, day, hits] of [
  ["threshold", 900, 7, 1],
  ["fee", 1000, 8, 2],
]) {
  test(shock + " change creates a new event without any price update", () => {
    const { counts: c, runs: r, days } = inspect([Array(15).fill(price)], 1000, shock);
    assert.equal(c.policyOnly, 1);
    assert.equal(days[day].policyOnly, 1);
    assert.deepEqual(
      [r.entry.hits, r.returned.hits, r.changedRisk.hits, r.stale.hits],
      [hits, hits - 1, hits - 1, hits - 1],
    );
  });
}

test("reconcile day and whole-panel counts", () => {
  const report = verify(JSON.parse(fs.readFileSync(out)));
  report.panels["2026-10"][1000].fixed.counts.entries++;
  assert.throws(() => verify(report));
});
