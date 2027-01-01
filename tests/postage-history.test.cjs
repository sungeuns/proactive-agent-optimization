"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const p = require("../optional/postage_history.cjs");
const row = (initial, values, shop = 0) =>
  p.encode([initial, ...values, ...Array(14 - values.length).fill(0)], {
    initial,
    shop,
    ...p.policy([1000]),
  });
const key = "10_relaxed_100";

test("day-one shop median, rounding and exact free thresholds", () => {
  assert.deepEqual(p.policy([3000, 100, 1010, 1001]), {
    mid: 1005,
    fee: 101,
    standard: 1508,
    special: 754,
  });
  assert.equal(p.policy([1]).fee, 1);
  const flags = row(1800, [1499, 1500, 749, 750]);
  assert.equal(flags.paid, 13);
  assert.equal(flags.relaxed, 4);
});

test("a stationary item qualifies through the fee change alone", () => {
  const item = row(1000, Array(14).fill(900));
  const e = p.classify(item, 10, true);
  assert.equal(e.first, 2);
  assert.ok(e.one && e.only);
  assert.equal(p.classify(item, 10, false).truth, 0);
  const result = (mode) => p.simulate([item], 10, true, 100, mode);
  assert.equal(result("current").found[0], 2);
  assert.equal(result("price").checks, 3);
  assert.equal(result("lastFailed").found[0], -1);
  assert.equal(result("itemChanged").found[0], -1);
  assert.equal(result("shopChanged").found[0], -1);
  assert.equal(result("missingZero").found[0], 2);
  assert.equal(result("missingKeep").found[0], 5);
});

test("shop coalescing refreshes stationary siblings but never another shop", () => {
  const waiting = row(1000, [900, 900, 900, 900]);
  const other = row(1000, [1000, 1000, 650, 1000]);
  const secondShop = { ...other, shop: 1 };
  const grouped = p.simulate([waiting, other], 10, true, 100, "shopChanged");
  assert.deepEqual([...grouped.found], [2, 2]);
  assert.equal(grouped.reads, 2);
  assert.equal(p.simulate([waiting, secondShop], 10, true, 100, "shopChanged").found[0], -1);
  assert.equal(p.simulate([waiting, other], 10, true, 100, "itemChanged").found[0], -1);
  assert.equal(p.simulate([waiting, other], 10, true, 100, "current").reads, 3);
});

test("a higher price can qualify when free shipping begins, even under a fixed policy", () => {
  const item = row(1700, [1499, 1500, 1499]);
  assert.equal(p.classify(item, 10, false).truth, 2);
  assert.equal(p.simulate([item], 10, false, 100, "lastFailed").found[0], -1);
  assert.equal(p.simulate([item], 10, false, 100, "itemChanged").found[0], 1);
  assert.equal(p.simulate([item], 10, false, 100, "price").found[0], 1);
});

test("prior gaps and same-day price changes do not count as observed stationary pairs", () => {
  for (const series of [
    [900, 0, 900, 900],
    [900, 901, 900, 900],
  ]) {
    const e = p.classify(row(1000, series), 10, true);
    assert.equal(e.first, 2);
    assert.equal(e.only, false);
  }
  const beforeGap = p.classify(row(1000, [0, 900, 900, 900]), 10, true);
  assert.ok(beforeGap.only && beforeGap.loose && !beforeGap.closed);
  const afterGap = p.classify(row(1000, [900, 900, 900, 0]), 10, true);
  assert.ok(afterGap.only && !afterGap.loose);
});

test("observed changes after a gap use the last known price; no future return is needed", () => {
  const a = row(1000, [900, 0, 900, 900]);
  const b = row(1000, [900, 0, 900, 890]);
  for (const mode of [
    "price",
    "lastFailed",
    "current",
    "itemChanged",
    "shopChanged",
    "missingZero",
    "missingKeep",
  ]) {
    const x = p.simulate([a], 10, true, 1, mode),
      y = p.simulate([b], 10, true, 1, mode);
    assert.equal(x.allowed[0] & 7, y.allowed[0] & 7);
  }
  assert.equal(p.simulate([a], 10, true, 1, "itemChanged").reads, 1);
  assert.equal(p.simulate([b], 10, true, 1, "itemChanged").reads, 2);
});

test("each source panel is pinned and monthly groups are not interchangeable", () => {
  const { panels } = JSON.parse(fs.readFileSync(p.out));
  assert.throws(() => p.unpack({ ...panels, "2026-07": panels["2026-08"] }));
});

test("rebuild all five months with both budgets, thresholds and paired populations", () => {
  const saved = JSON.parse(fs.readFileSync(p.out));
  const result = p.build(saved.panels);
  assert.deepEqual({ ...result, panels: null }, { ...saved, panels: null });
  const t = result.cells[key].all;
  assert.deepEqual([t.counts.onlySame, t.counts.onlyWithin, t.counts.onlyOne], [955, 601, 589]);
  assert.deepEqual(
    [t.runs.price.onlySame, t.runs.current.onlySame, t.runs.shopChanged.onlySame],
    [41, 486, 102],
  );
  assert.equal(result.sensitivity.length, 8);
  for (const [k, v] of Object.entries(result.cells)) {
    assert.equal(Object.keys(v.monthly).length, 5);
    const cap = Number(k.split("_")[2]);
    for (const { counts, runs, vsDaily } of Object.values(v.monthly)) {
      for (const [mode, s] of Object.entries(runs)) {
        assert.ok(s.checks <= 14 * cap && s.any + s.rejected === s.checks);
        assert.ok(s.unavailable <= s.reads);
        for (const label of Object.keys(counts)) {
          assert.ok(s[label] <= counts[label]);
          assert.equal(s[label] - runs.price[label], s.gain[label] - s.loss[label]);
          const direct = vsDaily[mode];
          if (direct)
            assert.equal(s[label] - runs.current[label], direct.gain[label] - direct.loss[label]);
        }
      }
    }
  }
});
