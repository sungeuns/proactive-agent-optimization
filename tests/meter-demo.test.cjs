"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test");
const { replay, compare } = require("../tools/meter_demo.cjs");
const data = require("../examples/meter/carts.json");
test("Replay both delivery schedules with a private budget and a missed observation", () => {
  const example = compare([]);
  assert.deepEqual(
    example.runs.map((r) => [r.missed, r.depth, r.checks, r.match?.total]),
    [
      [0, 1, [6], 100000],
      [0, 2, [6], 100000],
      [6, 1, [], undefined],
      [6, 2, [7], 100000],
    ],
  );
  assert.equal(compare(["A0", "97000", "100000", "3"]).runs.at(-1).match.step, 4);
  assert.throws(() => compare(["B0", "97000", "100000", "7.0"]));
  for (const [i, arg] of ["B5", "110000", "1e5", "9"].entries()) {
    const args = ["B0", "97000", "100000", "6"];
    args[i] = arg;
    assert.throws(() => compare(args));
  }
});
test("Earliest reachable cart across 810 budgets, items and losses, even after restoration", () => {
  let n = 0;
  for (const [s, rows] of Object.entries(data))
    for (const id of Object.keys(rows[0].carts))
      for (const price of [95000, 97000, 98000])
        for (const cap of [97000, 100000, 103000])
          for (let loss = 0; loss < 9; loss++) {
            const expected = rows.slice(1, 9).find(({ step, carts }) => {
              const c = carts[id];
              return (
                step !== loss &&
                c.status === "ready" &&
                c.total - c.shipping <= price &&
                c.total <= cap
              );
            });
            const r = replay(id, String(price), String(cap), loss, 2);
            assert.equal(id[0], s);
            assert.equal(r.match?.step, expected?.step);
            assert.equal(r.match?.total, expected?.carts[id].total);
            assert.deepEqual(r.checks, expected ? [expected.step] : []);
            n++;
          }
  assert.equal(n, 810);
});
test("Recheck changed cart before display and use the next observation", () => {
  for (const updates of [
    { status: "unavailable" },
    { total: 99000, shipping: 2000 },
    { count: 2 },
    { sku: "A0" },
    { currency: "USD" },
    { tax: 1 },
    { discount: 500 },
    { coupon_applied: true },
  ]) {
    const modified = structuredClone(data);
    Object.assign(modified.B[6].carts.B0, updates);
    const result = replay("B0", "97000", "100000", 0, 2, modified);
    assert.equal(result.match.step, 7);
    assert.deepEqual(result.checks, [6, 7]);
  }
});
