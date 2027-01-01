"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const p = require("../optional/patience_replica.cjs");
const saved = () => JSON.parse(fs.readFileSync(p.out, "utf8"));

test("a 10x claim requires measured volume and every absolute count in the same comparison", () => {
  const before = { checks: 1000, within: 50, one: 20, any: 80 };
  const after = { ...before, checks: 100 };
  assert.ok(p.decision(before, after).pass);
  assert.ok(!p.decision(before, { ...after, checks: 101 }).pass);
  assert.ok(!p.decision(before, { ...after, checks: 0 }).pass);
  for (const k of ["one", "within", "any"])
    assert.ok(!p.decision(before, { ...after, [k]: before[k] - 1 }).pass);
});

test("unchanged aggregate counts can hide a paired loss", () => {
  const make = (ids) => Object.fromEntries(["any", "within", "one"].map((k) => [k, new Set(ids)]));
  const pairs = p.pair(make([1, 2]), make([2, 3]));
  assert.deepEqual(pairs.any, { both: 1, gained: 1, lost: 1 });
});

test("a hit outside the first interval counts only toward any", () => {
  const rows = [{ actual: 5, strict: true, loose: true, start: 0, end: 1 }];
  const sets = p.outcomes(rows, [2]);
  assert.deepEqual([sets.within.size, sets.one.size, sets.any.size], [0, 0, 1]);
  assert.throws(() => p.outcomes(rows, [1]));
});

test("a crowded single day and free fallback cannot bypass caps", () => {
  const rows = Array.from({ length: 110 }, () => ({
    drop: 1,
    zero: 1,
    current: 1,
    actual: 1,
    start: 0,
    end: 1,
    strict: true,
    loose: true,
  }));
  const t = p.compare(
    rows,
    rows.map((_, i) => i + 1),
  );
  assert.equal(t.scores.current100.one, 100);
  assert.equal(t.scores.current1000.one, 110);
  assert.equal(t.paired.drop1000.current100.one.lost, 10);
  assert.equal(t.paired.drop1000.zero1000.one.lost, 0);
});

test("other months and changed input provenance are rejected", () => {
  const { panels } = saved();
  assert.throws(() => p.unpack({ ...panels, "2026-06": panels["2026-07"] }));
  assert.throws(() => p.unpack({ ...panels, "2025-01": panels["2026-07"] }));
});

test("all conditions retain their original months, limits and paired denominators", () => {
  const data = saved();
  const replay = p.build(data.panels);
  assert.deepEqual({ ...replay, panels: null }, { ...data, panels: null });
  assert.equal(Object.keys(data.cells).length, 6);
  for (const [k, v] of Object.entries(data.cells)) {
    assert.equal(v.bothMonths, false);
    assert.equal(v.bothAt1000, k === "20_fixed");
    assert.deepEqual(Object.keys(v.monthly), ["2025-01", "2026-07"]);
    for (const m of Object.values(v.monthly)) {
      for (const [cap, usage] of Object.entries(m.dailyCurrent)) {
        assert.ok(usage.length === 14 && usage.every((n) => n <= Number(cap)));
        assert.equal(
          usage.reduce((a, b) => a + b, 0),
          m.scores["current" + cap].checks,
        );
      }
      for (const metric of ["within", "one", "any"])
        assert.equal(m.scores.current1000[metric], m.counts[metric]);
    }
  }
  const main = data.cells["20_fixed"];
  assert.deepEqual(main.pooled.scores.current1000, {
    checks: 1396,
    within: 588,
    one: 188,
    any: 1396,
  });
  assert.deepEqual(main.pooled.scores.drop1000, {
    checks: 18566,
    within: 576,
    one: 176,
    any: 1372,
  });
  assert.deepEqual(main.monthly["2026-07"].paired.drop1000.current100.one, {
    both: 136,
    gained: 12,
    lost: 22,
  });
});
