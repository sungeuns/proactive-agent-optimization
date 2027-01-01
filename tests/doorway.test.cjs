"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const d = require("../tools/doorway.cjs");
const {
  root,
  now,
  record,
  link,
  description,
  data,
  quote,
  replay,
} = require("../examples/doorway/demo.cjs");
const full = { ...link, "data-prices": root + "prices" };
const hint = d.method([full]);
const make = (mode = "inline", h = hint) => new d.Reader(mode, record, h);
function take(r, body = data, time = now, status = 200) {
  const a = r.request(time);
  return r.read({ status, data: body, url: a.url }, time);
}
test("both permalink shapes are explicit and origin-bound", () => {
  assert.deepEqual(hint, { root: 1, direct: true });
  assert.deepEqual(d.method([link]), { root: 1, direct: false });
  assert.deepEqual(
    d.method([
      {
        ...link,
        href: d.origin + "/index.php?rest_route=/offerwatch/v1/doorway",
      },
    ]),
    { root: 0, direct: false },
  );
  assert.equal(
    d.method([
      {
        ...full,
        href: d.origin + "/index.php?rest_route=/offerwatch/v1/doorway",
      },
    ]),
    null,
  );
  for (const links of [
    null,
    [],
    [full, full],
    [full, link],
    [{ ...full, rel: "alternate" }],
    [{ ...full, sku: "DP01" }],
    [{ ...full, "data-prices": root + "prices?budget=1" }],
    [{ ...full, href: link.href.replace("http://", "http://other@") }],
  ])
    assert.equal(d.method(links), null);
});
test("description requires a matching root and exact representation", () => {
  assert(d.verify(1, description));
  for (const key of Object.keys(description))
    assert(!d.verify(1, { ...description, [key]: null }));
  assert(!d.verify(0, description));
  assert(!d.verify(1, { ...description, watch: true }));
  const r = make("link", d.method([link]));
  assert.equal(take(r, { ...description, endpoint: root + "redirect" }), null);
  assert.equal(r.request(now).kind, "page");
});
test("the first document consumes the same read budget", () => {
  assert.deepEqual(
    replay(true).map((x) => !!x[1]),
    [true, false],
  );
  assert.deepEqual(
    replay(false).map((x) => !!x[1]),
    [false, true],
  );
  const r = make();
  assert.equal(take(r, null, now, 404), null);
  assert.equal(take(r, null, now + 1, 404), null);
  assert.equal(r.request(now + 2), null);
});
test("consent, watch set and expiration precede service discovery", () => {
  for (const bad of [
    { approved: false },
    { approved: 1 },
    { items: [] },
    { origin: "http://unknown.invalid" },
    { coupon: -1 },
    { items: [...record.items, record.items[0]] },
    { items: [{ ...record.items[0], url: d.origin + "/?budget=1" }] },
  ])
    assert.throws(() => new d.Reader("inline", { ...record, ...bad }, hint));
  assert.equal(make().request(record.end), null);
  for (const mode of d.modes) {
    const r = make(mode);
    r.revoke();
    assert.equal(r.request(now), null);
  }
});
test("no public budget, coupon or identity on anonymous snapshot reads", () => {
  const r = make();
  const req = r.request(now);
  assert.deepEqual(req, { kind: "prices", url: root + "prices", index: null });
  assert.equal(r.request(now), null);
  assert.equal(r.read({ status: 200, url: req.url + "?", data }, now), null);
  assert.equal(r.read({ status: 200, url: req.url, data }, now), null);
});
test("missing, expired, untrusted or conflicting snapshots cannot open a cart", () => {
  for (const bad of [
    { until: now },
    { observed: now + 1 },
    { until: now + 31 },
    { market: "other" },
    { currency: "EUR" },
    { items: [] },
    { items: [data.items[0]] },
    { items: [...data.items].reverse() },
    { items: [...data.items, [12, "dp02", 90000, 1]] },
    { items: [[11, "DP02", 100000, true]] },
    { items: [[11, "DP02", 100000, 0]] },
    { items: [[11, "DP02", 100000.1, 1]] },
    { items: [[11, "OTHER", 100000, 1]] },
    { items: [[11, "DP02", 110001, 1]] },
    { extra: "1" },
  ]) {
    assert.equal(take(make(), { ...data, ...bad }), null);
  }
  assert.equal(take(make(), data, now + 30), null);
});
test("a matching new cart is required and is consumed once", () => {
  const r = make();
  assert.equal(r.confirm(quote, now), null);
  assert.equal(take(r).sku, "DP02");
  assert.equal(r.request(now), null);
  assert.deepEqual(r.confirm(quote, now + 1), { sku: "DP02", total: 90000 });
  assert.equal(r.confirm(quote, now + 2), null);
  assert.equal(take(r, data, now + 2), null);
});
test("lower item price crosses free shipping threshold", () => {
  const r = make();
  assert.equal(
    take(r, { ...data, items: [[11, "DP02", 99999, 1]] }).unit,
    99999,
  );
  assert.equal(
    r.confirm({ ...quote, total: 104999, shipping: 15000 }, now),
    null,
  );
});
test("wrong quote, stale observation, late withdrawal or currency reject the notice", () => {
  for (const change of [
    { status: "error" },
    { currency: "USD" },
    { sku: "DP01" },
    { decimals: 2 },
    { count: 2 },
    { tax: 1 },
    { total: 89999 },
    { coupon_applied: false },
    { discount: 9999 },
    { shipping: -1 },
  ]) {
    const r = make();
    take(r);
    assert.equal(r.confirm({ ...quote, ...change }, now), null);
  }
  for (const t of [now - 1, now + 30, record.end]) {
    const r = make();
    take(r);
    assert.equal(r.confirm(quote, t), null);
  }
  const r = make();
  take(r);
  r.revoke();
  assert.equal(r.confirm(quote, now), null);
});
test("ordinary page can discover a same-item route for the next check", () => {
  const r = make("learn", null);
  const s = {
    "data-offerwatch": "v1",
    "data-coverage": "item",
    "data-id": "10",
    "data-sku": "DP01",
    "data-until": String(now + 300),
    rel: "service-desc",
    type: "application/json",
    href: root + "signpost",
    "data-prices": root + "prices",
  };
  assert.equal(take(r, { links: [s], unit: 150000 }), null);
  assert.equal(take(r, data, now + 3).sku, "DP02");
  const bad = make("learn", null);
  take(bad, { links: [{ ...s, "data-id": "11" }], unit: 150000 });
  assert.equal(bad.request(now + 3).kind, "page");
});
test("strong native control checks exact identity and backorder flag", () => {
  const p = {
    id: 11,
    sku: "DP02",
    type: "simple",
    prices: {
      price: "100000",
      price_range: null,
      currency_code: "KRW",
      currency_minor_unit: 0,
    },
    is_purchasable: true,
    is_in_stock: true,
    is_on_backorder: false,
  };
  assert.equal(take(make("native"), [p]).unit, 100000);
  for (const rows of [
    [p, p],
    [{ ...p, is_on_backorder: true }],
    [{ ...p, sku: "OTHER" }],
    [{ ...p, is_in_stock: 1 }],
    [{ ...p, prices: null }],
  ])
    assert.equal(take(make("native"), rows), null);
});
