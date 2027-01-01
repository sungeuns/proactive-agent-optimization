"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const cache = require("../optional/patience_cache.cjs");
const target = require("../optional/patience_target.cjs");
const record = require("../results/patience-cache.json");
const row = (zero, estimate, actual = estimate) => ({ zero, estimate, actual });
test("failure only teaches this watch after the check, even if adjacent offers look identical", () => {
  const rows = [row(7, 0, 4), row(7, 0, 4)];
  const result = cache.replay(rows, [1, 2], 1, 1);
  assert.equal(result.checks, 3);
  assert.deepEqual([...result.found], [2, -1]);
  assert.deepEqual([...result.suppressed], [2, 4]);
});
test("the queue cannot access a fee estimate before its own failure or read an unpicked quote", () => {
  const rows = [
    row(1, 1),
    {
      zero: 1,
      get estimate() {
        throw Error("unseen fee");
      },
      get actual() {
        throw Error("unpicked cart");
      },
    },
  ];
  assert.equal(cache.replay(rows, [1, 2], 1, 14).checks, 1);
});
test("calendar expiry includes missing dates, blocked days do not extend past observations", () => {
  const rows = [row(1 + 128 + 256, 0, 128 + 256)];
  for (const [life, found] of [
    [1, 7],
    [7, 8],
    [14, -1],
  ])
    assert.equal(cache.replay(rows, [1], 1, life).found[0], found);
});
test("a deeper price cut still passes the cached fee", () => {
  const result = cache.replay([row(7, 4)], [1], 1, 14);
  assert.equal(result.checks, 2);
  assert.equal(result.found[0], 2);
});
test("zero lifetime matches the reference queue after retries, missed eligibility and retirement", () => {
  const rows = [row(23, 16), row(1, 1), row(14, 8)];
  const a = cache.replay(rows, [1, 3, 2], 1, 0),
    b = target.run(rows, [1, 3, 2], "zero", 1);
  assert.deepEqual(a.found, b.found);
  assert.equal(a.checks, b.checks);
});
test("paired outcomes separate waived days from a fixed fee", () => {
  const fixed = record.cells["20_fixed_1000"].total;
  assert.deepEqual(fixed.rest.toCurrent.any, { gain: 0, loss: 0 });
  assert.equal(fixed.rest.checks - fixed.current.checks, 2494);
  const waiver = record.cells["20_waiver_1000"].total;
  assert.equal(waiver.rest.staleMiss, 793);
  assert.deepEqual(waiver.rest.toCurrent.one, { gain: 590, loss: 0 });
});
