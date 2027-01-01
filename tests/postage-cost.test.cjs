"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const model = require("../optional/postage_cost.cjs");
const z = model.build();

test("pinned empirical payloads reproduce the complete report", () => {
  assert.deepEqual(z, JSON.parse(fs.readFileSync(model.out)));
  assert.equal(z.units.n, 24);
  assert.deepEqual([z.units.price.three, z.units.full.three, z.units.added.three], [99, 214, 115]);
  assert.equal(z.units.cart, 4884.5833);
});
test("strict break-even excludes equality and nonpositive budgets", () => {
  const unit = { header: 10, three: 40 };
  assert.equal(model.maxRows(unit, 40, 0), 2);
  assert.equal(model.maxRows(unit, 40, 10), 1);
  assert.equal(model.maxRows(unit, -1, 0), 0);
  assert.equal(model.perFile(unit, 3, 10), 50);
});
test("a three-row inline update saves bytes, a full file does not", () => {
  const { joined, separate, separate300, separate1000 } = z.combinations[3];
  assert.ok(joined.current.bytes < joined.price.bytes);
  assert.ok(separate.current.bytes > separate.price.bytes);
  assert.ok(joined.current.perFirst < joined.shared.perFirst);
  assert.ok(separate.current.perFirst > separate.shared.perFirst);
  for (const [extra, data] of [
    [300, separate300],
    [1000, separate1000],
  ])
    assert.ok(
      Math.abs(data.current.bytes - separate.current.bytes - extra * z.runs.current.reads) < 0.001,
    );
});
test("the day-level fixed-count threshold changes between five and six rows", () => {
  assert.equal(z.totalShare, 3.9404);
  assert.equal(z.thresholds.priceCurrent.total.maxRowsAdded, 5);
  assert.equal(z.thresholds.priceCurrent.total.maxRowsFull, 2);
  for (const n of [5, 6]) {
    const t = z.combinations[n].joined;
    assert.equal(t.current.bytes < t.price.bytes, n === 5);
  }
});
test("request count differs from registered shop-days and eligible rows", () => {
  assert.equal(z.broadcast.reads, 81326);
  assert.equal(z.activeRows.current.files, 25657);
  assert.equal(z.activeRows.current.rows, 38127);
  assert.ok(z.activeRows.current.full.bytes < z.combinations[3].separate.price.bytes);
  assert.ok(z.broadcast.bytes > z.combinations[3].joined.price.bytes);
});
