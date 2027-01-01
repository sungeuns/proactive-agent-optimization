"use strict";
// This deterministic sample uses local, synthetic observations.
const A = require("../../tools/allowance.cjs");
const { run } = require("../../tools/allowance_agent.cjs");
function sample(now = 1800000000) {
  const origin = "https://offerwatch.invalid",
    root = origin + "/wp-json/";
  const items = [
    {
      id: 20,
      sku: "L-BULK001",
      url: origin + "/product/light-001/",
      origin,
      root,
    },
    {
      id: 31,
      sku: "L-BULK012",
      url: origin + "/product/light-012/",
      origin,
      root,
    },
  ];
  const check = "c".repeat(32),
    rule = {
      discount: 10000,
      mode: "required",
      authorized: true,
      budget: 99000,
      end: now + 60,
    };
  const rows = items.map(({ id, sku, url }, i) => {
    const unit = i ? 109000 : 100200;
    return {
      id,
      sku,
      permalink: url,
      type: "simple",
      prices: {
        currency_code: "KRW",
        currency_minor_unit: 0,
        price_range: null,
        price: String(unit),
      },
      is_in_stock: true,
      is_on_backorder: false,
      is_purchasable: true,
      extensions: {
        "offerwatch-allowance": {
          id,
          sku,
          check,
          profile: "KR-one-fixed-1",
          unit,
          shipping: 0,
          flat: 15000,
          through: unit - 99000,
          read: now,
          until: now + 60,
        },
      },
    };
  });
  const reply = { url: A.plan(items, check), status: 200, rows };
  const receipt = {
    check,
    id: 31,
    checked: now,
    cart: {
      sku: items[1].sku,
      status: "ready",
      currency: "KRW",
      decimals: 0,
      count: 1,
      tax: 0,
      coupon_applied: true,
      discount: 10000,
      shipping: 0,
      total: 99000,
    },
  };
  return { items, check, rule, reply, receipt };
}
module.exports = { sample };
if (require.main === module) {
  const assert = require("node:assert/strict");
  const now = Math.floor(Date.now() / 1000);
  const { receipt, reply, ...request } = sample(now);
  const invoke = (x) => run(JSON.stringify(x), now);
  const plan = invoke(request);
  assert.equal(plan.url, reply.url);
  console.log(plan);
  const decision = invoke({ ...request, reply });
  assert.deepEqual(decision, {
    state: "verify",
    id: 31,
    minimum: 99000,
    discount: 10000,
  });
  console.log(decision);
  const result = invoke({ ...request, reply, receipt });
  assert.deepEqual(result, {
    state: "matched",
    id: 31,
    sku: "L-BULK012",
    total: 99000,
  });
  console.log(result);
}
