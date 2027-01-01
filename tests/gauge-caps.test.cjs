"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { publish, enroll } = require("../tools/gauge_caps.cjs");
const { simulate } = require("../tools/gauge_demo.cjs");
const scope = ["shop", "offer", "region"],
  caps = [9999, 10000, 10001];
const grant = {
  scope,
  caps,
  item: "P1",
  id: "private",
  budget: 10000,
  from: 1,
  until: 400,
  approved: true,
};
const p = { scope, caps, approved: true, allowInference: true };
const emit = (amount = 10000, extra = {}, pub = p) =>
  publish(pub, { rev: 2, at: 50, end: 300, rows: [["P1", amount]], ...extra });
const start = (extra = {}) => ({ text: emit(), head: 2, now: 100, current: grant, ...extra });
const finish = (extra = {}) => ({
  current: grant,
  head: 2,
  now: 140,
  cart: { scope, item: "P1", total: 10000, checked: 130, available: true, rev: 2 },
  ...extra,
});
test("All recipients receive the same limited notice, independent grants and budgets", () => {
  assert.deepEqual(simulate(9998), []);
  for (const [i, b] of caps.entries()) assert.deepEqual(simulate(b), [{ rev: 4 - i, verified: b }]);
  const text = emit();
  assert.deepEqual(JSON.parse(text), ["gauge-krw-1", scope, caps, 2, 50, 300, [["P1", 1]]]);
  assert(!text.includes(grant.id));
  assert.equal(enroll(grant)(start())(finish()), 10000);
});
test("For each advertised threshold the first qualified receipt is chosen, no repeat after a transport loss", () => {
  for (const budget of caps)
    for (let initial = 9997; initial <= 10003; initial++)
      for (let subsequent = 9997; subsequent <= 10003; subsequent++) {
        const current = { ...grant, budget };
        const get = enroll(current);
        const request = start({ current, text: emit(initial) });
        const a = get(request);
        assert.equal(!!a, initial <= budget);
        assert.equal(get(request), null);
        const b = get(
          start({ current, head: 3, now: 162, text: emit(subsequent, { rev: 3, at: 159 }) }),
        );
        assert.equal(!!b, initial > budget && subsequent <= budget);
        if (b) {
          const receipt = finish({
            current,
            head: 3,
            now: 200,
            cart: { ...finish().cart, rev: 3, checked: 190, total: subsequent },
          });
          assert.equal(b(receipt), subsequent);
          assert.equal(b(receipt), null);
        }
      }
});
test("Withdrawn or replaced grants, past or expired offers and clock skew do not yield an amount", () => {
  for (const key of [
    { approved: false },
    { id: "next" },
    { budget: 10001 },
    { item: "P2" },
    { scope: ["shop", "x", "region"] },
    { caps: [10000] },
    { from: 2 },
    { until: 500 },
  ]) {
    const current = { ...grant, ...key };
    const reserve = enroll(grant);
    assert.equal(reserve(start({ current })), null);
    assert.equal(reserve(start()), null);
    assert.equal(enroll(grant)(start())(finish({ current })), null);
  }
  for (const v of [
    { head: 1 },
    { head: "2" },
    { now: 300 },
    { now: 49 },
    { now: 400 },
    { text: emit(null) },
    { text: emit(10001) },
    { text: emit(10002) },
  ])
    assert.equal(enroll(grant)(start(v)), null);
  for (const v of [{ head: 1 }, { now: 300 }, { now: 99 }, { now: 400 }, { now: 129 }])
    assert.equal(enroll(grant)(start())(finish(v)), null);
  const reserve = enroll(grant);
  assert.equal(reserve(start({ text: emit(10001) })), null);
  assert.throws(() => reserve(start()));
  assert.equal(reserve(start({ text: emit(9999, { rev: 1 }), head: 1 })), null);
});
test("A private confirmation cannot change seller, SKU, band, amount, scope or timing", () => {
  for (const v of [
    { total: 9999 },
    { total: 10001 },
    { total: "10000" },
    { available: false },
    { item: "p1" },
    { scope: ["shop", "offer", "other"] },
    { rev: 1 },
    { checked: 99 },
    { checked: 141 },
  ]) {
    const f = enroll(grant)(start());
    assert.equal(f(finish({ cart: { ...finish().cart, ...v } })), null);
    assert.equal(f(finish()), null);
  }
});
test("Operator opt-in, ordered caps, item identity and canonical markup required", () => {
  for (const edit of [
    { approved: false },
    { allowInference: false },
    { caps: [] },
    { caps: [2, 2] },
    { caps: [9, 5] },
    { caps: [0] },
    { caps: [NaN] },
    { scope: ["store"] },
  ])
    assert.throws(() => emit(1, {}, { ...p, ...edit }));
  for (const rows of [
    [
      ["P", 1],
      ["p", 3],
    ],
    [["A", 0.25]],
    [["X", -0]],
    [],
    [["<img>", 1]],
  ])
    assert.throws(() => emit(1, { rows }));
  for (const text of [emit() + " ", emit().replace('"P1",1', '"P1",4'), "null", "{"])
    assert.throws(() => enroll(grant)(start({ text })));
});
