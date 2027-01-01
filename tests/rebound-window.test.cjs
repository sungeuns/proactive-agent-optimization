"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { schedule, stream } = require("../tools/rebound_window.cjs");
const { schedule: depth } = require("../tools/rebound.cjs");
function oracle(values, bound) {
  const need = new Set();
  for (let n = 0; n <= bound; n++)
    for (let start = 0; start <= values.length; start++)
      for (const limit of [0, 1, 2, 3]) {
        const tick = values.findIndex(
          (v, i) => v !== null && v <= limit && (i < start || i >= start + n),
        );
        if (tick !== -1) need.add(tick);
      }
  return [...need].sort((a, b) => a - b);
}
test("Union of all first reachable offers over every eligible budget and gap", () => {
  for (let n = 0; n < 4096; n++) {
    const path = Array.from({ length: 6 }, (_, i) => [null, 0, 1, 2][(n >> (2 * i)) & 3]);
    for (let bound = 0; bound <= 3; bound++) {
      const got = schedule(path, bound);
      assert.deepEqual(got, oracle(path, bound));
      const loose = depth(path, bound + 1);
      assert(got.every((t) => loose.includes(t)));
    }
  }
});
test("Missing periods advance time, tie ordering is stable, truncation retains the right records", () => {
  assert.deepEqual(schedule([10000, null, 9999, 10000], 2), [0, 2]);
  assert.deepEqual(schedule([10000, 9999, null, 10000], 2), [0, 1, 3]);
  assert.deepEqual(
    schedule(Array(100000).fill(42), 64),
    Array.from({ length: 65 }, (_, i) => i),
  );
  assert.deepEqual(schedule([2, 1, 2, 0, 1, 0], 0), [0, 1, 3]);
  assert.deepEqual(schedule([], 0), []);
});
test("Out-of-order or malformed updates never advance the subscription", () => {
  const before = stream(1);
  assert.throws(() => before(1, 100));
  for (const v of [true, undefined, -0, 1.2, 1e12, Infinity, {}, -1])
    assert.throws(() => before(0, v));
  assert(before(0, 0));
  assert.throws(() => before(0, 0));
  assert(before(1, 0));
  assert(!before(2, 0));
  for (const n of [65, -1, 0.1, NaN, "1"]) assert.throws(() => stream(n));
  assert.throws(() => schedule([, 1], 1));
});
