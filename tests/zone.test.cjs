"use strict";
// Fully synthetic seller snapshots. No destination, order or account is read.
const test = require("node:test");
const assert = require("node:assert/strict");
const { publish, project, read } = require("../tools/zone.cjs");

const formats = ["price", "flat", "html", "json"];
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const rates = (fee, threshold = 100000) => ({ fee, threshold });
const product = (sku, id, price) => ({
  id,
  sku,
  type: "simple",
  has_options: false,
  is_on_backorder: false,
  is_purchasable: true,
  is_in_stock: true,
  on_sale: price < 110000,
  prices: { price: String(price), currency_code: "KRW", currency_minor_unit: 0, price_range: null },
});
function snapshot(...prices) {
  return {
    products: prices.map((p, i) => product("A" + i, 10 + i, p)),
    zones: { default: rates(3000), 63122: rates(6000, 97000) },
  };
}
function fixture() {
  return {
    scope: { ...scope },
    approved: true,
    step: 1,
    at: 2000,
    end: 5500,
    initial: snapshot(110000, 110000, 110000),
    live: snapshot(96999, 97000, 97001),
  };
}
const cases = (change) => {
  const config = fixture();
  change(config);
  return publish(config);
};
const base =
  "<pre>zone-1 shop KR KRW winter step 1 at 2000 before 5500<br>SKU Unit<br>A0 96999<br>A1 97000<br>A2 97001";
const zone = "<br>Postcode Fee FreeFrom";
const packet = [
  "zone-1",
  ["shop", "KR", "KRW", "winter"],
  1,
  2000,
  5500,
  [
    ["A0", "96999"],
    ["A1", "97000"],
    ["A2", "97001"],
  ],
  [
    ["63122", 6000, 97000],
    ["default", 3000, 100000],
  ],
];
const totals = (s, f, z) => project(s, f, z, scope).rows.map((r) => r[2]);

test("Only the approved public prices, timing and applicable rules are encoded", () => {
  const config = fixture(),
    source = structuredClone(config);
  const docs = publish(config);
  assert.deepEqual(config, source);
  assert.deepEqual(docs, {
    price: base + "</pre>",
    flat: base + zone + "<br>default 3000 100000</pre>",
    html: base + zone + "<br>63122 6000 97000<br>default 3000 100000</pre>",
    json: JSON.stringify(packet),
  });
  for (const f of ["html", "json"]) assert.deepEqual(read(docs[f], f), packet);
  for (const body of Object.values(docs))
    assert.doesNotMatch(body, /110000|04524|is_in_stock|currency_minor_unit/);
  config.live.products.reverse();
  config.initial.products.reverse();
  assert.deepEqual(publish(config), docs);
});

test("An exact postcode can cost more or less than the default, independently of the threshold", () => {
  const d = publish(fixture());
  for (const f of ["html", "json"]) {
    assert.deepEqual(totals(d[f], f, "63122"), ["102999", "97000", "97001"]);
    for (const code of ["63121", "63123", "04524", "00000", "99999"])
      assert.deepEqual(totals(d[f], f, code), ["99999", "100000", "100001"]);
  }
  assert.deepEqual(totals(d.price, "price", "63122"), ["96999", "97000", "97001"]);
  assert.deepEqual(totals(d.flat, "flat", "63122"), ["99999", "100000", "100001"]);
});

test("Leading zeroes survive rule publication and only the selected branch can grant free shipping", () => {
  const d = cases((x) => {
    for (const panel of [x.initial, x.live])
      panel.zones = { "04524": rates(6000, 0), default: rates(6001, 97001) };
  });
  for (const f of ["json", "html"]) {
    assert.deepEqual(totals(d[f], f, "04524"), ["96999", "97000", "97001"]);
    assert.deepEqual(totals(d[f], f, "04525"), ["103000", "103001", "97001"]);
  }
});

test("Suppression excludes unavailable, full-price and dearer products without changing the SKU binding", () => {
  const d = cases((x) => {
    x.live.products[0].is_in_stock = false;
    x.live.products[1].prices.price = "110000";
  });
  assert.deepEqual(read(d.json, "json")[5], [["A2", "97001"]]);
  assert.equal(
    cases((x) => {
      x.live = snapshot(110001, 110000, 90000);
      x.live.products[2].is_in_stock = false;
    }),
    null,
  );
  for (const change of [
    (x) => (x.initial.products[0].is_in_stock = false),
    (x) => x.live.products.pop(),
    (x) => (x.live.products[2].sku = "a0"),
    (x) => (x.live.products[0].sku = "X"),
    (x) => (x.live.products[0].id = 99),
    (x) => (x.live.products[0].type = "variable"),
    (x) => (x.live.products[0].prices.currency_code = "USD"),
    (x) => (x.live.products[0].prices.currency_minor_unit = 2),
    (x) => (x.live.products[0].prices.price = "097000"),
    (x) => (x.live.products[2].email = "private"),
  ])
    assert.throws(() => cases(change));
});

test("Publishing requires approval, market, time and two complete exact zones", () => {
  for (const invalid of [0, 1, "true", null, false, undefined, {}])
    assert.throws(() => publish({ ...fixture(), approved: invalid }));
  for (const change of [
    (x) => (x.scope.country = "JP"),
    (x) => (x.scope.edition = "</pre>"),
    (x) => (x.scope.postcode = "04524"),
    (x) => (x.at = 2000.5),
    (x) => (x.at = -0),
    (x) => (x.step = 0),
    (x) => (x.end = x.at),
    (x) => (x.end = x.at + 86400001),
    (x) => (x.initial.private = "local"),
    (x) => (x.live.zones["12345"] = rates(3)),
    (x) => (x.live.zones = { default: rates(3000), 63123: rates(6000) }),
    (x) => delete x.live.zones.default,
    (x) => delete x.initial.zones["63122"],
    (x) => (x.live.zones.default.quantity = 1),
    (x) => (x.initial.zones.default = rates(0, null)),
    (x) => (x.live.zones.default = Object.create(rates(3000))),
    (x) =>
      (x.live.zones = JSON.parse(
        '{"__proto__":{"fee":1,"threshold":1},"default":{"fee":0,"threshold":0}}',
      )),
  ])
    assert.throws(() => cases(change));
  for (const fee of [-1, -0, 1.1, NaN, Infinity, 1e12, "3000", true, null, undefined]) {
    for (const k of ["fee", "threshold"])
      assert.throws(() => cases((x) => (x.live.zones["63122"][k] = fee)));
  }
  const max = cases((x) => {
    x.end = x.at + 86400000;
    x.live.zones.default = rates(999999999999 - 97001);
  });
  assert.equal(totals(max.json, "json", "04524")[2], "999999999999");
  assert.throws(() => cases((x) => (x.live.zones.default = rates(999999999999 - 97000))));
});

test("The fixed grammar never infers a missing rate or guesses the market or representation", () => {
  const docs = publish(fixture());
  for (const f of formats) {
    for (const g of [...formats, "xml", null]) if (g !== f) assert.throws(() => read(docs[f], g));
    for (const code of [
      4524,
      63122,
      null,
      undefined,
      ["63122"],
      " 63122",
      "63122\n",
      "６３１２２",
      "6312",
      "63*",
      "04524-1",
      "631220",
      "default",
    ]) {
      assert.throws(() => project(docs[f], f, code, scope));
    }
    for (const market of [
      { ...scope, store: "alt" },
      { ...scope, edition: "summer" },
      { ...scope, currency: "USD" },
    ])
      assert.throws(() => project(docs[f], f, "04524", market));
    for (const s of [
      "",
      null,
      docs[f] + "\n",
      docs[f] + " ".repeat(16385),
      docs[f].replace("A0", "a2"),
      docs[f].replace("A2", "<abc>"),
    ])
      assert.throws(() => read(s, f));
  }
  for (const change of [
    (a) => (a[0] = "zone-2"),
    (a) => a[1].push("extra"),
    (a) => (a[3] = 5500),
    (a) => (a[4] = 86402001),
    (a) => (a[5] = []),
    (a) => (a[5][0][1] = 96999),
    (a) => (a[5][1][1] = "097000"),
    (a) => a[5][2].push("0"),
    (a) => a[6].reverse(),
    (a) => (a[6][0][0] = "6312*"),
    (a) => (a[6][1][0] = "63122"),
    (a) => (a[6][1][1] = 1e12),
    (a) => (a[6][1][2] = -1),
    (a) => (a[6][1][1] = null),
    (a) => a[6][1].push("x"),
  ]) {
    const a = structuredClone(packet);
    change(a);
    assert.throws(() => read(JSON.stringify(a), "json"));
  }
  const s = docs.html;
  for (const bad of [
    s.replace("before", "until"),
    s.replace("Unit", "Total"),
    s.replace("6000", "06000"),
    s.replace("6000", "6e3"),
    s.replace("6000", "6000 0"),
    s.replace("63122", "default"),
    s.replace("default", "63122"),
    s.replace("<br>", "\n"),
    s.replace("A0", "A0<script>"),
    s.replace("<pre>", "<pre hidden>"),
  ])
    assert.throws(() => read(bad, "html"));
});

test("A full 100-SKU document round trips in each representation and row 101 is refused", () => {
  const config = fixture();
  const setup = (n) => {
    config.initial = snapshot(...Array(n).fill(110000));
    config.live = snapshot(...Array(n).fill(97000));
  };
  setup(100);
  const docs = publish(config);
  for (const f of formats) {
    const view = project(docs[f], f, "63122", scope);
    assert.equal(view.rows.length, 100);
    assert.deepEqual(view.rows.at(-1), ["A99", "97000", f === "flat" ? "100000" : "97000"]);
    view.rows[0][1] = "1";
    assert.equal(project(docs[f], f, "63122", scope).rows[0][1], "97000");
  }
  setup(101);
  assert.throws(() => publish(config));
});
