"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const v = require("../optional/voucher_source.cjs");
function row(...prices) {
  return { shop: "one", prices: [...prices, ...Array(15 - prices.length).fill(0)] };
}

test("loss is a half-open band in integer cents", () => {
  for (const t of [500, 1000, 2000]) {
    for (let p = 100; p <= t + 101; p++) assert.equal(v.quote(p, t).loss, p >= t && p < t + 100);
  }
  assert.equal(v.cents("10.2"), 1020);
  for (const s of ["0", "-1", "0.001", "NaN", "1e2"]) assert.throws(() => v.cents(s));
});
test("lowering the threshold can change which items lose even as all coupon totals fall or hold", () => {
  const pairs = [row(1000), row(900), row(999), row(800)];
  const result = v.fixImpact(pairs, 1000);
  assert.equal(result.initial.loss, 1);
  assert.deepEqual(result.threshold, {
    loss: 2,
    added: 2,
    fixed: 1,
    flat: 0,
    lowerTotal: 1,
    savedCents: 300,
  });
  assert.equal(result.fee.flat, 1);
  assert.equal(result.before.loss, 0);
  assert.equal(result.before.savedCents, result.threshold.savedCents);
});
test("one-day gap suppresses attributing a direction to the previous day", () => {
  const data = v.follow(
    [row(950, 0, 1020), row(1150, 1010), row(850, 1005), row(1000, 0, 1000)],
    1000,
  );
  assert.deepEqual([data.counts.rose, data.counts.fell, data.counts.priorGap], [1, 1, 1]);
  assert.equal(data.counts.repeated, 1);
  assert.equal(data.schedule.changed.first, 4);
  assert.equal(data.schedule.changed.scans, 7);
  assert.equal(data.schedule.daily.scans, 8);
});
test("weekly reviews can catch a loss but still miss its first day", () => {
  const data = v.follow([row(999, 1010, 0, 0, 0, 0, 0, 1010), row(1000)], 1000);
  assert.equal(data.schedule.weekly.ever, 2);
  assert.equal(data.schedule.weekly.first, 1);
  assert.equal(data.schedule.once.ever, 1);
});
test("one store's correction is not silently applied to unaffected stores", () => {
  const data = v.stress([row(1000), row(900), row(800), { ...row(700), shop: "two" }]);
  assert.equal(data.maxSteps, 3);
  assert.equal(data.newLossStores, 1);
  assert.equal(data.resolved, 1);
});
test("strictly positive thresholds may prevent completing a correction", () => {
  const data = v.stress(Array.from({ length: 10 }, (_, i) => row((i + 1) * 100)));
  assert.equal(data.blocked, 1);
  assert.equal(data.resolved, 0);
});
test("the actual voucher audit caps the discount and agrees with the independent calculation", () => {
  const rows = [row(99), row(100), row(1000), row(1010), row(1100)];
  const ref = v.fixImpact(rows, 1000);
  const data = v.crosscheck(rows, 1000, ref);
  assert.deepEqual([data.skipped, data.checked, data.loss], [1, 4, 2]);
});
test("stored aggregate relationships reject missing new harms", () => {
  const data = JSON.parse(fs.readFileSync(v.out));
  v.verify(data);
  data.panels["2025-10"].tests[1000].impact.threshold.added--;
  assert.throws(() => v.verify(data));
});
test("maximum safe threshold includes gaps, exact equality, unavailable and unchanged choices", () => {
  assert.deepEqual(v.safest([1099, 999, 1000, 880], 1000), { threshold: 899, newFree: 3 });
  assert.deepEqual(v.safest([99], 1000), { threshold: null, newFree: null });
  assert.deepEqual(v.safest([1100], 1000), { threshold: 1000, newFree: 0 });
  assert.deepEqual(v.safest([100], 100), { threshold: null, newFree: null });
});
test("a safe single-store correction at launch can fail on a later observed price", () => {
  const data = v.stress([row(1000, 900), row(850, 880)]);
  assert.equal(data.newFree, 1);
  assert.equal(data.lowerMedianCents, 900);
  assert.equal(data.laterRows, 1);
  assert.equal(data.laterStores, 1);
});
