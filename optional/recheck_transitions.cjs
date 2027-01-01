"use strict";
// Enumerate all eligibility transitions with a valid first quote. Ground
// truth follows increasing fixed totals, independent of the reader's sort.
const { fixture } = require("../examples/recheck/demo.cjs"),
  R = require("../tools/recheck_rank.cjs");
const assert = require("node:assert/strict"),
  t = 1800000000;
function record(mask, offset) {
  const { first: x, receipt } = fixture(t + offset);
  x.check = (offset ? "f" : "e").repeat(32);
  const row = x.reply.rows[0],
    item = x.items[0];
  x.reply.rows = [];
  x.items = [];
  for (let j = 0; j < 7; j++) {
    const n = j + 6,
      id = n + 19,
      sku = "L-BULK" + String(n).padStart(3, "0"),
      url = item.url.replace("006", String(n).padStart(3, "0"));
    x.items.push({ ...item, id, sku, url });
    const r = structuredClone(row),
      unit = 104200 + 800 * j;
    Object.assign(r, { id, sku, permalink: url });
    r.prices.price = String(unit);
    for (const v of Object.values(r.extensions))
      Object.assign(v, { check: x.check, id, sku });
    Object.assign(r.extensions["offerwatch-allowance"], {
      unit,
      through: unit - 94200,
    });
    r.extensions["offerwatch-coverage"].applies = !!(mask & (1 << j));
    x.reply.rows.push(r);
  }
  x.rule.end = t + 60;
  x.reply.url = R.plan(x.items, x.check);
  const idx = x.items.findIndex((v, j) => mask & (1 << j));
  if (idx < 0) return { x };
  const { sku, id } = x.items[idx];
  Object.assign(receipt, { id, check: x.check });
  Object.assign(receipt.cart, { sku, total: 94200 + idx * 800 });
  assert.equal(R.confirm(x, receipt, t + offset).state, "matched");
  return { x, receipt, id };
}
const all = Array.from({ length: 128 }, (_, m) => record(m, 1)),
  counts = { outside: 0, reused: 0, verify: 0 };
for (let m = 1; m < 128; m++) {
  const before = record(m, 0);
  for (const after of all) {
    const r = R.recheck(before.x, before.receipt, after.x, t + 1);
    const expected =
      after.id === undefined
        ? "outside"
        : after.id === before.id
          ? "reused"
          : "verify";
    assert.equal(r.state, expected);
    assert.equal(r.id, after.id);
    counts[expected]++;
    if (after.id) assert.equal(r.total ?? r.minimum, after.receipt.cart.total);
  }
}
assert.deepEqual(counts, { outside: 127, reused: 5461, verify: 10668 });
console.log(
  counts,
  Object.values(counts).reduce((a, b) => a + b, 0),
);
