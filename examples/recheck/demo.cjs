"use strict";
const assert = require("node:assert/strict");
const R = require("../../tools/recheck_rank.cjs");
const { sample } = require("../allowance/demo.cjs");
function fixture(now = 1800000000) {
  const { receipt, ...first } = sample(now);
  const label = "LAB-LIGHTS";
  first.label = receipt.label = label;
  first.items[0].sku = "L-BULK006";
  first.items[0].url = "https://offerwatch.invalid/product/light-006/";
  first.items[0].id = 25;
  const row = first.reply.rows[0];
  Object.assign(row, {
    sku: first.items[0].sku,
    permalink: first.items[0].url,
    id: 25,
  });
  row.prices.price = "104200";
  Object.assign(row.extensions["offerwatch-allowance"], {
    sku: row.sku,
    id: 25,
    unit: 104200,
  });
  function tag(x, check, read, all) {
    x.check = check;
    x.reply.url = R.plan(x.items, check);
    for (const r of x.reply.rows) {
      const { id, sku } = r,
        until = read + 60;
      Object.assign(r.extensions["offerwatch-allowance"], {
        check,
        read,
        until,
        through: Number(r.prices.price) - 94200,
      });
      r.extensions["offerwatch-coverage"] = {
        id,
        sku,
        label,
        check,
        read,
        until,
        profile: "KR-one-public-1",
        applies: all || id === 31,
        amount: 10000,
      };
    }
    return x;
  }
  tag(first, first.check, now, false);
  const next = tag(structuredClone(first), "d".repeat(32), now + 1, true);
  const updated = {
    label,
    id: 25,
    check: next.check,
    checked: now + 1,
    cart: { ...receipt.cart, sku: row.sku, total: 94200 },
  };
  return { first, receipt, next, updated };
}
module.exports = { fixture };
if (require.main === module) {
  const now = Math.floor(Date.now() / 1000),
    { first, receipt, next, updated } = fixture(now);
  const original = R.confirm(first, receipt, now);
  const choice = R.recheck(first, receipt, next, now + 1);
  const result = R.confirm(next, updated, now + 1);
  assert.deepEqual(
    [original.total, choice.state, choice.id, result.state, result.total],
    [99000, "verify", 25, "matched", 94200],
  );
  console.log({ original, choice, result });
}
