"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const order = require("../optional/twin_order.cjs");
const report = JSON.parse(fs.readFileSync(order.out, "utf8"));
const { panels, recorded } = order.load();

test("reproduce original enrollment order and the first and last fixed permutations", () => {
  assert.equal(report.cap, 100);
  assert.equal(report.failed, 0);
  assert.equal(report.per_month * report.months.length, 30000);
  assert.equal(report.closed, 3003);
  assert.equal(report.one, 1015);
  assert.equal(report.seeds.length, 32);
  assert.equal(report.trials.length, 32);
  assert.deepEqual(order.pool(order.run(panels, 0, recorded)), report.original);
  assert.equal(report.original.fresh.same, 30 * report.original.round.same);
  for (const i of [0, 31]) {
    assert.deepEqual(order.run(panels, report.seeds[i]), report.trials[i]);
  }
});

test("each permutation is reproducible, lossless and independent of price flags", () => {
  const sample = Array.from({ length: 100 }, (_, i) => i);
  const signatures = new Set();
  for (const seed of report.seeds) {
    const one = order.ordered(sample, "2026-08", seed);
    const changed = order.ordered(
      sample.map((i) => ({ i, lower: 1 })),
      "2026-08",
      seed,
    );
    assert.deepEqual(
      changed.map((r) => r.i),
      one,
    );
    assert.deepEqual(
      one.slice().sort((a, b) => a - b),
      sample,
    );
    assert.notDeepEqual(order.ordered(sample, "2026-11", seed), one);
    signatures.add(one.join(","));
  }
  assert.equal(signatures.size, report.seeds.length);
});

test("budget, paired ratio thresholds, and first-period tradeoff follow the monthly counts", () => {
  assert.deepEqual(report.fields, ["checks", "missing", "same", "within", "one"]);
  const totals = report.trials.map((trial) => {
    const pool = {};
    for (const [i, mode] of report.modes.entries()) {
      pool[mode] = [0, 0, 0, 0, 0];
      for (const month of report.months) {
        const values = trial[month][i];
        const [checks, missing, same, within, one] = values;
        assert.ok(values.every((v) => Number.isSafeInteger(v) && v >= 0));
        assert.ok(checks <= 1400 && missing <= checks && one <= same && same <= within);
        assert.ok(within <= recorded[month].closed && within <= checks - missing);
        if (mode !== "round") assert.equal(missing, 0);
        if (mode !== "yesterday") assert.equal(checks, 1400);
        values.forEach((v, j) => (pool[mode][j] += v));
      }
    }
    return pool;
  });
  for (const [mode, ratios] of Object.entries(report.ratios)) {
    for (const [base, measures] of Object.entries(ratios)) {
      for (const [metric, stats] of Object.entries(measures)) {
        const i = report.fields.indexOf(metric);
        const values = totals.map((t) => t[mode][i] / t[base][i]).sort((a, b) => a - b);
        assert.equal(stats.no_denominator, 0);
        assert.equal(stats.at_least_30, values.filter((x) => x >= 30).length);
        assert.equal(stats.at_least_10, values.filter((x) => x >= 10).length);
        assert.equal(stats.wins, values.filter((x) => x > 1).length);
        assert.ok(Math.abs(stats.quantiles[2] - (values[15] + values[16]) / 2) < 0.000006);
      }
    }
  }
  const fresh = report.ratios.fresh;
  assert.equal(fresh.round.same.at_least_30, 17);
  assert.equal(fresh.seen.same.at_least_30, 8);
  assert.equal(fresh.round.within.at_least_10, 16);
  assert.equal(fresh.registration.same.wins, 32);
  assert.equal(fresh.registration.one.wins, 32);
  assert.equal(fresh.registration.within.wins, 2);
});

test("a denominator of zero never counts as a 30-fold improvement", () => {
  const zero = structuredClone(report.original);
  zero.round.same = 0;
  const x = order.summary([zero]).ratios.fresh.round.same;
  assert.equal(x.quantiles, null);
  assert.equal(x.at_least_30, 0);
  assert.equal(x.no_denominator, 1);
  assert.deepEqual(order.stats([9, 0, 3, 6]), [0, 2.25, 4.5, 6.75, 9]);
});
