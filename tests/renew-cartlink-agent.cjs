"use strict";
const path = require("node:path"),
  fs = require("node:fs"),
  vm = require("node:vm"),
  assert = require("node:assert/strict");
const root = path.resolve(__dirname, ".."),
  read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const src = read("examples/renew-cartlink/extension/check.js");
const measured = (tag) =>
  JSON.parse(read("results/measured/catch-renew-cartlink-" + tag + ".json"));
const site = "https://offerwatch.invalid",
  cart = measured("native").cases,
  basket = measured("native-basket").cases,
  shop = measured("seller").samples;
const context = { location: new URL(site), AbortSignal, TextDecoder, Date };
const m = vm.createContext(context);
vm.runInContext(src, m);
const at = shop.active.extensions["offerwatch-cartlink"].start * 1000 + 80;
let calls = 0;
async function parse(data, id = null, age = 0) {
  m.fetch = async (url, args) => {
    assert.equal(
      url,
      site +
        "/wp-json/wc/store/v1/" +
        (id === null ? "cart" : "products/" + id),
    );
    assert.equal(args.method, "GET");
    assert.equal(args.redirect, "error");
    assert.equal(args.credentials, "same-origin");
    assert.equal(args.cache, "no-store");
    calls++;
    const r = new Response(JSON.stringify(data), {
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        Date: new Date().toUTCString(),
        Age: String(age),
      },
    });
    Object.defineProperty(r, "url", { value: url });
    return r;
  };
  return (await m.cartlinkRead(site, id))?.out || null;
}
async function run() {
  const all = {};
  for (const [name, entry] of Object.entries(cart))
    all[name] = await parse(entry.cart);
  for (const key of [
    "draft",
    "draftAgain",
    "republished",
    "coupon",
    "expiredCoupon",
    "out",
    "outAgain",
    "taxed",
    "backorder",
    "free",
  ])
    assert.equal(all[key], null, key);
  for (const key of [
    "active",
    "lastUnit",
    "pricePlusOne",
    "before",
    "after",
    "virtual",
    "restored",
  ])
    assert.ok(all[key], key);
  assert.equal(await parse(cart.active.cart, null, 12), null);
  const cases = {};
  for (const [k, v] of Object.entries(basket)) cases[k] = await parse(v.cart);
  assert.equal(cases.otherGone, null);
  assert.equal(cases.otherRestored, null);
  const details = {};
  for (const [k, p] of Object.entries(shop)) {
    if (p?.id === 10) details[k] = await parse(p, 10);
  }
  const active = details.active;
  assert(active?.deal);
  assert.equal(details.edge?.deal ?? null, null);
  for (const key of [
    "cancel",
    "ended",
    "missingStart",
    "missingEnd",
    "backorders",
    "uninstalled",
    "badShipping",
  ])
    assert.equal(details[key]?.deal ?? null, null, key);
  // Distinct isolated stores. Join only in this replay by remapping the numeric ID.
  const choice = {
    id: 11,
    issued: at - 10000,
    until: at + 10000,
    limit: 100000,
  };
  const item = { ...active, id: 11 };
  const check = (base, current, lim = 100000, now = at + 1000, last = item) => {
    if (!current) return null;
    return m.prove(
      base,
      { ...choice, limit: lim },
      { begin: at, out: item },
      { begin: at + 200, out: current },
      { begin: at + 400, out: last },
      now,
    );
  };
  assert.equal(check(all.before, all.active).saved, 25000);
  assert.equal(check(all.before, all.active, 99999), null);
  assert.equal(check(all.before, all.active, 100000, at + 2500), null);
  assert.equal(check(all.before, all.active, 100000, at - 1), null);
  assert.equal(
    check(all.before, all.active, 100000, at + 500, {
      ...item,
      deal: { ...item.deal, end: item.deal.end - 1 },
    }),
    null,
  );
  assert.equal(check(all.before, all.pricePlusOne, 200000), null);
  assert.equal(check(all.before, all.shippingPlusOne, 200000), null);
  assert.equal(check(all.before, all.priceLower), null);
  assert.equal(check(all.active, all.active), null);
  assert.equal(check(cases.regular, cases.sale, 110000).saved, 25000);
  assert.equal(check(cases.regular, cases.otherChanged, 120000), null);
  assert.equal(check(cases.regular, all.active, 120000), null);
  assert.equal(check(all.before, cases.sale, 120000), null);
  const bads = [
    (v) => (v.items[0].quantity = true),
    (v) => (v.items[0].quantity_limits.maximum = 0),
    (v) => (v.items[0].low_stock_remaining = 0),
    (v) => v.items[0].variation.push({}),
    (v) => (v.totals.total_discount = "1"),
    (v) => (v.shipping_address.country = "US"),
    (v) => (v.shipping_rates[0].items[0].key = "wrong"),
    (v) => (v.shipping_rates[0].shipping_rates[0].selected = false),
    (v) => (v.items[0].prices.price = "95000.0"),
    (v) => (v.items[0].sku = "<svg>"),
    (v) => (v.totals.currency_code = "USD"),
    (v) => (v.totals.currency_minor_unit = false),
    (v) => (v.items[0].parent_item_key = "another"),
    (v) => (v.items[0].totals.line_total_tax = "1"),
    (v) => (v.errors = [{}]),
    (v) => v.items.push(v.items[0]),
    (v) => (v.fees = [{}]),
    (v) => (v.items[0].id = 0),
    (v) => (v.totals.total_price = "0"),
    (v) => (v.items[0].backorders_allowed = true),
    (v) => (v.items[0].prices.price = null),
  ];
  for (const alter of bads) {
    let d = structuredClone(cart.active.cart);
    alter(d);
    assert.equal(await parse(d), null);
  }
  for (let n = 1; n <= 21; n++) {
    const d = structuredClone(cart.active.cart);
    const extra = d.shipping_rates[0].items;
    for (let j = 1; j < n; j++) {
      const line = structuredClone(d.items[0]);
      line.key = "K" + j;
      line.id += j;
      line.sku = "Z" + j;
      extra.push({ key: line.key, quantity: 1 });
      d.items.unshift(line);
    }
    d.items_count = n;
    d.totals.total_items = String(n * 95000);
    d.totals.total_price = String(n * 95000 + 5000);
    const x = await parse(d);
    if (n === 21) {
      assert.equal(x, null);
      break;
    }
    assert.equal(x.lines.length, n);
    const original = structuredClone(x);
    original.total += 25000;
    original.lines[0].unit += 25000;
    assert.equal(check(original, x, x.total).saved, 25000);
    for (const line of x.lines) {
      line.unit++;
      assert.equal(check(original, x, x.total), null);
      line.unit--;
    }
  }
  const before = calls;
  assert.equal(await m.cartlinkRead("https://elsewhere.invalid", 11), null);
  assert.equal(await m.cartlinkRead(site, "../cart"), null);
  assert.equal(calls, before);
  console.log(
    JSON.stringify({
      native: Object.keys(all).length,
      basket: Object.keys(cases).length,
      seller: Object.keys(details).length,
      cartFaults: bads.length,
      capacities: 21,
      priceMutations: 210,
      reads: calls,
    }),
  );
}
run().catch((e) => {
  console.error(e);
  process.exit(1);
});
