"use strict";
const { run } = require("../../tools/bookmark_agent.cjs");
const origin = "https://offerwatch.invalid";
const item = {
  origin,
  root: origin + "/wp-json/",
  url: origin + "/product/light-001/",
  id: 20,
  sku: "L-BULK001",
};
const items = [item];
const request = run(JSON.stringify({ items }));
const row = {
  id: item.id,
  sku: item.sku,
  permalink: item.url,
  type: "simple",
  prices: {
    price: "99999",
    currency_code: "KRW",
    currency_minor_unit: 0,
    price_range: null,
  },
  is_purchasable: true,
  is_in_stock: true,
  is_on_backorder: false,
};
const reply = { url: request.url, status: 200, rows: [row] };
module.exports = { item, reply };
if (require.main === module) {
  const assert = require("node:assert/strict");
  const check = () => run(JSON.stringify({ items, reply })).review[0];
  assert.deepEqual(check(), { id: item.id, state: "cart_needed", unit: 99999 });
  console.log(request, check());
  row.sku = "REPLACEMENT";
  assert.equal(check().state, "review");
  console.log(check());
}
