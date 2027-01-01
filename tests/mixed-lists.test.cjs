"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { simulate, forecast } = require("../optional/mixed_lists.cjs");
const measured = require("../results/mixed-lists.json"),
  run = require("../optional/mixed_live.cjs");
test("each four-read scenario keeps the same watch denominator and charges every private quote", () => {
  for (const n of [99999, 100000, 101000]) {
    for (const [key, r] of Object.entries(measured[n])) {
      assert.equal(r.valid, n === 99999 ? 0 : 9 * 16);
      assert.equal(r.watches, 160);
      assert.equal(r.requests, r.reads + r.notices + r.checks);
      assert.equal(r.shared, r.origin + r.sharedNotices + r.checks);
      assert(r.first <= r.hits && r.hits <= r.valid && r.hits <= r.checks);
      if (key.endsWith("4")) assert(r.reads <= 62 * 4);
      assert(!r.ten && !r.tenShared);
    }
  }
  const r = measured[100000];
  assert.deepEqual(
    ["currentHtml10", "pricedHtml10", "projected4", "once4", "tooHigh4"].map((k) => [
      r[k].requests,
      r[k].shared,
      r[k].first,
    ]),
    [
      [676, 211, 144],
      [628, 163, 144],
      [350, 154, 144],
      [318, 137, 128],
      [62, 2, 0],
    ],
  );
});
test("B3 out of stock on its first affordable attempt can be retried in the next window", () => {
  for (const runIndex of [0, 1]) {
    const series = run.load(runIndex).scenes.B,
      items = ["B3"],
      notice = run.input("B").text;
    const trial = (budget, shift, once) =>
      simulate(
        series,
        items,
        100000,
        "projected",
        forecast("B", notice, items, budget, 100000, shift, once, false),
      );
    assert.deepEqual(trial(2, 0, false), { first: 1, valid: 1, hits: 1, checks: 1, used: [8, 9] });
    assert.deepEqual(trial(1, 0, false), trial(4, 0, true));
    assert.deepEqual(trial(4, 0, true), { first: 0, valid: 1, hits: 0, checks: 0, used: [8] });
    assert.deepEqual(trial(4, 1000, false).used, []);
    assert.deepEqual(trial(4, -1000, false).used, [7, 8, 9]);
  }
});
test("a tenfold result against price only disappears with current shipping included", () => {
  for (const p of [1, 10, 50, 100]) {
    const a = measured.mixtures[p];
    assert.deepEqual(a.projected4, a.predictedHtml4);
    assert.equal(a.projected4.first, 144 * p);
    assert.equal(a.projected4.requests, 6200 + 288 * p);
    assert.equal(a.projected4.shared, 200 + 152 * p);
    assert.equal(a.pricedHtml10.shared, 2000 + 143 * p);
    assert.equal(a.pricedHtml10.requests, 62000 + 8 * p);
    for (const k of ["shared", "requests"]) {
      assert(a.pricedHtml10[k] < 10 * a.projected4[k]);
      assert.equal(a.currentHtml10[k] >= 10 * a.projected4[k], p <= 10);
    }
  }
});
