"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const rank = require("../optional/patience_rank.cjs");
const display = require("../optional/patience_display.cjs");
const read = () => JSON.parse(fs.readFileSync(display.file));
const inputs = rank.trials(),
  spec = display.manifest(inputs);

test("selected shipping, item identity and final amount must agree", () => {
  const data = rank.data();
  assert.equal(display.answer(data.cases.no_rate, 2), "");
  assert.equal(display.answer(data.cases.cent, 0), "");
  assert.equal(display.answer(data.cases.cent, 1), "11   100,000 KRW");
  for (const patch of [
    { item: 10 },
    { shipping: 2499 },
    { shown: 99999 },
    { calculated: false },
    { rates: [["flat_rate", 2500, false]] },
    { unit: 97499 },
    { total: 99999 },
  ]) {
    const c = structuredClone(data.cases.cent);
    Object.assign(c.receipts[1], patch);
    assert.throws(() => display.answer(c, 1));
  }
});
test("all permutations, both channels and all amounts are checked before rendering", () => {
  for (const patch of [
    { scene: "none" },
    { policy: "price" },
    { accepted: false },
    { picked: 2 },
    { opportunity: false },
    { total: 100000 },
    { order: ["1", 2, 3] },
  ]) {
    const a = inputs.slice();
    a[0] = { ...a[0], ...patch };
    assert.throws(() => display.manifest(a));
  }
  assert.throws(() => display.manifest(inputs.slice(1)));
});
test("calibrated pixels separate the 3 items, exact ceiling, lower amount and over by one", () => {
  const data = read(),
    decode = display.decode(data.calibration);
  const tokens = decode({ png: data.calibration });
  assert.equal(new Set(tokens).size, 10);
  assert.deepEqual(tokens.slice(0, 10), display.palette);
  assert.ok(tokens.includes("12   100,001 KRW"));
  assert.ok(tokens.includes("10   99,500 KRW"));
});
test("visible cells match both snapshots, cancellation and independent late attempt", () => {
  const data = read(),
    summary = display.inspect(data, spec);
  assert.deepEqual([summary.visible, summary.hidden], [224, 208]);
  assert.ok(summary.minGap >= 500 && summary.minSlack > 0);
  assert.deepEqual(
    Object.values(summary.perSource).map((x) => x.show),
    [24, 36, 18, 44, 56, 46],
  );
  const decode = display.decode(data.calibration);
  const { revoked, late } = data.scenes.all;
  for (const cell of [...decode(revoked).slice(0, 72), ...decode(late).slice(0, 72)])
    assert.equal(cell, "");
  assert.deepEqual(decode(revoked).slice(72, 74), ["10   99,500 KRW", ""]);
  assert.deepEqual(decode(late).slice(74, 76), ["11   100,000 KRW", ""]);
});
test("a stale frame, skipped cancellation, missing scene, invalid deadlines or requests fail verification", () => {
  for (const mutate of [
    (t) => (t.first.png = t.revoked.png),
    (t) => (t.second.start = t.first.finish + 499),
    (t) => (t.cancel = t.second.finish - 1),
    (t) => (t.revoked.finish = 1600),
    (t) => (t.late.png = t.first.png),
    (t) => (t.arrival = 1599),
    (_, d) => delete d.scenes.none,
    (_, d) => d.requests++,
    (_, d) => (d.plan = ""),
  ]) {
    const d = read();
    mutate(d.scenes.price_a, d);
    assert.throws(() => display.inspect(d, spec));
  }
});

test("refresh gains use the same scene, source and approval order in the rendered frame", () => {
  const d = read(),
    fromPixels = display.decode(d.calibration);
  for (const offset of [0, 36]) {
    const stats = Array.from({ length: 6 }, () => [0, 0]);
    for (const log of Object.values(d.scenes)) {
      const view = fromPixels(log.second);
      for (let order = 0; order < 6; order++) {
        const target = view[offset + 4 * 6 + order];
        for (let p = 0; p < 6; p++) {
          const other = view[offset + p * 6 + order];
          if (target && !other) stats[p][0]++;
          if (!target && other) stats[p][1]++;
          if (target && other) assert.equal(target, other);
        }
      }
    }
    assert.deepEqual(stats, [
      [32, 0],
      [20, 0],
      [38, 0],
      [12, 0],
      [0, 0],
      [10, 0],
    ]);
  }
});
