"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { inflateSync, deflateSync } = require("node:zlib");
const p = require("../optional/patience_target.cjs");
const saved = () => JSON.parse(fs.readFileSync(p.out));

test("integer MYR bounds include exact equality and reject a one-sen excess", () => {
  assert.deepEqual(p.terms(1010, 10), { ceiling: 909, charge: 51 });
  assert.deepEqual(p.terms(1009, 10), { ceiling: 908, charge: 50 });
  assert.deepEqual(p.terms(1011, 20), { ceiling: 808, charge: 51 });
  const flags = p.encode([1010, 910, 909, 859, 858, ...Array(10).fill(0)]);
  assert.deepEqual(flags.slice(0, 2), [15, 15]);
  assert.deepEqual(flags.slice(4, 6), [14, 8]);
});

test("waiver on rechecks 3/6/9/12 changes eligibility without any item price change", () => {
  const flags = p.encode([1000, ...Array(14).fill(900)]);
  const waiver = p.scenario(flags, 10, "waiver");
  assert.equal(waiver.current, 4 + 32 + 256 + 2048);
  assert.equal(waiver.estimate, 0);
  assert.equal(waiver.zero, 16383);
  assert.equal(p.scenario(flags, 10, "free").actual, 16383);
  assert.equal(p.scenario(flags, 10, "fixed").actual, 0);
  const { counts, runs } = p.study([waiver], [1]);
  assert.equal(counts.one, 1);
  assert.equal(runs.drop.checks, 3);
  assert.equal(runs.zero.failed, 2);
  assert.equal(runs.current.checks, 1);
  assert.equal(runs.current.one, 1);
  assert.equal(runs.estimate.hiddenOne, 1);
  assert.equal(runs.estimate.checks, 0);
});

test("all eligible rows count as seen, and an unsuccessful check keeps the request pending", () => {
  const rows = [
    { drop: 15, actual: 8 },
    { drop: 15, actual: 4 },
    { drop: 2, actual: 2 },
  ];
  const { found, checks } = p.run(rows, [1, 2, 3], "drop", 1);
  assert.deepEqual([...found], [3, 2, 1]);
  assert.equal(checks, 4);
});

test("a first target starts at the requested total and never at a merely lower price", () => {
  const row = p.scenario(
    p.encode([1000, 990, 930, 900, 901, 850, ...Array(9).fill(0)]),
    10,
    "free",
  );
  assert.equal(row.start, 2);
  assert.equal(row.end, 3);
  assert.equal(p.metrics(row, 2).one, true);
  assert.equal(p.metrics(row, 4).any, true);
  assert.equal(p.metrics(row, 4).within, false);
});

test("prior gaps are separate from missing returns, no event, and the last day", () => {
  const gap = p.event(0b110, 0b010);
  assert.equal(gap.loose, true);
  assert.equal(gap.strict, false);
  assert.equal(p.metrics(gap, 1).oneWithGaps, true);
  for (const row of [p.event(5, 1), p.event(1, 0), p.event(16383, 8192)]) {
    assert.equal(row.loose, false);
    assert.equal(row.strict, false);
  }
  assert.throws(() => p.event(1, 2));
});

test("digest rejects even a structurally valid change of anonymised registration order", () => {
  const { panels } = saved();
  const m = "2026-11";
  const raw = inflateSync(Buffer.from(panels[m], "base64"));
  const first = raw.subarray(0, 16);
  let j = 16;
  while (first.equals(raw.subarray(j, j + 16))) j += 16;
  const replaced = Buffer.from(raw.subarray(j, j + 16));
  first.copy(raw, j);
  replaced.copy(raw, 0);
  panels[m] = deflateSync(raw).toString("base64");
  assert.throws(() => p.unpack(panels));
});

test("rebuild all spending targets, fee conditions, monthly limits and paired contrasts", () => {
  const data = saved();
  const replay = p.build(data.panels);
  assert.deepEqual({ ...replay, panels: null }, { ...data, panels: null });
  assert.equal(data.seeds.length, 8);
  assert.deepEqual(data.totals[10].waiver.counts, {
    any: 7123,
    within: 2814,
    one: 1680,
    withGaps: 3801,
    oneWithGaps: 2406,
  });
  assert.equal(data.totals[10].waiver.runs.estimate.hiddenOne, 1119);
  for (const byMonth of Object.values(data.monthly)) {
    for (const { runs, counts, againstZero } of Object.values(byMonth)) {
      for (const [mode, run] of Object.entries(runs)) {
        assert.ok(run.checks <= 1400 && run.checks === run.any + run.failed);
        for (const k of Object.keys(counts)) assert.ok(run[k] <= counts[k]);
        for (const k of Object.keys(run.gain)) {
          assert.equal(run[k] - runs.drop[k], run.gain[k] - run.loss[k]);
          const pair = againstZero[mode];
          if (pair) assert.equal(run[k] - runs.zero[k], pair.gain[k] - pair.loss[k]);
        }
      }
    }
  }
});
