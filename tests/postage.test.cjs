"use strict";

// Offline fixtures only. A known rate annotates a verified price drop.
// Unsupported rows must not remove a price-qualified cart check.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { preview, join: attach } = require("../tools/postage.js");
const Twin = require("../tools/twin.js");
const sample = (name) => readFileSync(join(__dirname, "../examples/twin", name), "utf8");
const before = sample("before.csv"),
  after = sample("after.csv"),
  timed = sample("postage.tsv");
const at = 1798329600;
const config = { at, confirmed: true, country: "KR", kind: "csv", approved: [3], ceiling: "100000" };
const row = {
  id: "AG-LAMP",
  price: "99000 KRW",
  availability: "in_stock",
  shipping: "KR:::3000 KRW",
};
function csv(...rows) {
  const cols = Object.keys(rows[0]);
  const encode = (cells) =>
    cells.map((s) => (/[",\r\n]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s)).join(",");
  return [encode(cols), ...rows.map((r) => encode(cols.map((h) => r[h] ?? "")))].join("\r\n");
}
const read = (feed, patch = {}) => attach(before, after, "KRW", { ...config, feed, ...patch });
const view = (feed, patch = {}) => preview(before, after, "KRW", { ...config, feed, ...patch });
const quoted = (patch) => view(csv({ ...row, ...patch })).rows[0];
const unknown = {
  before: 3,
  after: 3,
  to: "99000",
  minimum: "99000",
  kind: "recheck",
  basis: "unknown",
  minFee: "0",
};

test("bundled timed TSV preserves independent drops, adds the fee once and exposes no product text", () => {
  const opts = { kind: "tsv", approved: [1, 2, 3] };
  const { costs, priorities, ...comparison } = read(timed, opts);
  assert.deepEqual(comparison, Twin.compare(before, after, "KRW"));
  assert.deepEqual(priorities, [
    { before: 3, after: 3, end: at + 600 },
    { before: 1, after: 1, end: at + 7200 },
  ]);
  assert.deepEqual(costs, [
    { before: 1, price: "99500", minFee: "0", basis: "free" },
    { before: 3, price: "99000", minFee: "3000", basis: "flat" },
  ]);
  const res = view(timed, opts);
  assert.deepEqual(res, {
    eligible: 3,
    recheck: 1,
    over: 1,
    other: 1,
    rows: [
      {
        before: 1,
        after: 1,
        to: "99500",
        minimum: "99500",
        kind: "recheck",
        basis: "free",
        minFee: "0",
      },
      { before: 2, after: 2, to: null, minimum: null, kind: "other", basis: "other", minFee: "0" },
      { ...unknown, minimum: "102000", kind: "over", basis: "flat", minFee: "3000" },
    ],
  });
  assert.doesNotMatch(JSON.stringify(res), /AG-|이불|LAMP|KRW/);
  assert.deepEqual(view("\uFEFF" + timed.replaceAll("\t", ","), { approved: opts.approved }), res);
  assert.deepEqual(view(timed, { kind: "tsv" }).rows, [res.rows[2]]);
  assert.throws(() => view(timed, { ...opts, approved: [1, 1] }));
  assert.throws(() => view(timed, { ...opts, approved: [1, 5] }));
});

test("free threshold compares the discounted unit price and includes equality", () => {
  for (const [min, basis] of [
    ["0", "free"],
    ["98999", "free"],
    ["99000", "free"],
    ["99001", "flat"],
    ["132000", "flat"],
  ]) {
    const t = quoted({ free_shipping_threshold: "KR:" + min + " KRW" });
    assert.equal(t.basis, basis);
    assert.equal(t.minimum, basis === "free" ? "99000" : "102000");
  }
  for (const [fee, expected] of [
    [0, "free"],
    [1000, "flat"],
    [1001, "flat"],
    [100000, "flat"],
  ]) {
    const t = quoted({ shipping: "KR::택배:" + fee + ".00 KRW" });
    assert.equal(t.basis, expected);
    assert.equal(t.kind, fee <= 1000 ? "recheck" : "over");
    assert.equal(t.minimum, String(99000 + fee));
  }
  assert.deepEqual(quoted({ shipping: "", free_shipping_threshold: "KR:90000 KRW" }), unknown);
  const over = view(csv(row), { country: "JP", ceiling: "98000" });
  assert.equal(over.rows[0].basis, "unknown");
  assert.deepEqual([over.over, over.recheck], [1, 0]);
});

test("canonical short and named subfields agree and multiline descriptions stay data", () => {
  const { shipping, ...head } = row;
  const data = { ...head, description: 'a,"b"\r\nprice,shipping', shipping_weight: "2 kg" };
  const expected = quoted({});
  for (const [key, value] of [
    ["shipping", shipping],
    ["shipping (country:region:service:price)", "KR::standard:3000 KRW"],
    ["shipping(country:price)", "KR:3000 KRW"],
    ["shipping (country:price)", "KR:3000 KRW"],
  ]) {
    assert.deepEqual(view(csv({ ...data, [key]: value })).rows[0], expected);
    assert.equal(
      view(
        csv({
          ...data,
          [key]: value,
          "free_shipping_threshold(country:price_threshold)": "KR:99000 KRW",
        }),
      ).rows[0].basis,
      "free",
    );
  }
});

test("row fees and prices obey each currency's precision without rounding to Number", () => {
  for (const unit of ["KRW", "JPY", "USD", "EUR", "MYR"]) {
    const whole = ["KRW", "JPY"].includes(unit);
    const result = (price, fee, threshold = "") =>
      preview(before, after, unit, {
        ...config,
        feed: csv({ ...row, price, shipping: "KR:::" + fee, free_shipping_threshold: threshold }),
      }).rows[0];
    assert.equal(result("99000.0 " + unit, "1000 " + unit).minimum, whole ? "100000" : "100000.00");
    assert.equal(result("99000 " + unit, "1000.01 " + unit).basis, whole ? "unknown" : "flat");
    assert.equal(result("99000 " + unit, "1000.01 " + unit).kind, whole ? "recheck" : "over");
    for (const value of [
      "0.001",
      "-1",
      "-0",
      "+1000",
      "０",
      "00",
      "1e3",
      "1,000",
      "9999999999999999",
      "1 ",
      " 1",
    ]) {
      assert.equal(result("99000 " + unit, value + " " + unit).basis, "unknown");
      assert.equal(result("99000 " + unit, "1 " + unit, "KR:" + value + " " + unit).basis, "unknown");
    }
    for (const invalid of [
      "99000",
      "99000.001 " + unit,
      "99001 " + unit,
      "99000 " + unit.toLowerCase(),
      "99000  " + unit,
    ])
      assert.equal(result(invalid, "1 " + unit).basis, "unknown");
  }
  const old = before.replace("132000", "999999999999999.99");
  const newer = after.replace("99000", "999999999999999.98");
  const exact = (fee, threshold) =>
    preview(old, newer, "USD", {
      ...config,
      ceiling: "999999999999999.99",
      feed: csv({
        ...row,
        price: "999999999999999.98 USD",
        shipping: "KR:::" + fee + " USD",
        free_shipping_threshold: "KR:999999999999999." + threshold + " USD",
      }),
    }).rows[0];
  assert.equal(exact("0.01", "99").minimum, "999999999999999.99");
  assert.equal(exact("0.02", "99").minimum, "1000000000000000.00");
  assert.equal(exact("0.02", "99").kind, "over");
  assert.equal(exact("0.02", "98").basis, "free");
});

test("regional, multi-service, other-country or mismatched rates keep the original price check", () => {
  for (const shipping of [
    "",
    "US:::3000 KRW",
    "kr:::3000 KRW",
    "KR:서울:일반:3000 KRW",
    "KR:3000 KRW",
    "KR:::3000 USD",
    "KR:::",
    "KR:: standard:3000 KRW",
    "KR::one|two:3000 KRW",
    "KR::one;two:3000 KRW",
    "KR::one,two:3000 KRW",
    "KR:::0 KRW,KR:::2000 KRW",
    "KR:::3000 KRW\n",
  ]) {
    assert.deepEqual(quoted({ shipping }), unknown, shipping);
  }
  for (const free_shipping_threshold of [
    "US:0 KRW",
    "KR:0 USD",
    "KR:0",
    "KR::90000 KRW",
    "KR:0 KRW,KR:1 KRW",
  ])
    assert.deepEqual(quoted({ free_shipping_threshold }), unknown);
  for (const attr of [
    "shipping_label",
    "promotion_id",
    "pickup_method",
    "loyalty_program",
    "disclosure_date",
  ])
    assert.deepEqual(quoted({ [attr]: "policy" }), unknown);
  assert.deepEqual(view(csv(row), { country: "US" }).rows, [unknown]);
});

test("duplicate and visually equivalent merchant IDs invalidate only their own fee", () => {
  const second = { ...row, id: "AG-QUILT-O", price: "99500 KRW" };
  for (const id of ["AG-LAMP", "ag-lamp", "ＡＧ-LAMP", "AG-\u200BLAMP", " AG-LAMP "]) {
    const bad = { ...row, id, availability: "out_of_stock", shipping: "" };
    for (const rows of [
      [row, bad, second],
      [second, bad, row],
    ]) {
      assert.deepEqual(
        read(csv(...rows)).costs.map((c) => c.before),
        [1],
      );
      assert.deepEqual(view(csv(...rows)).rows, [unknown]);
    }
  }
  for (const id of ["ag-lamp", "AG-LAMP ", "AG-QUILT-O", "", "x".repeat(51)])
    assert.deepEqual(quoted({ id }), unknown);
  assert.deepEqual(view(csv(row, row)).rows, [unknown]);
});

test("timed feeds require both prices and the live sale interval with an explicit offset", () => {
  const sale = {
    ...row,
    price: "132000 KRW",
    sale_price: "99000 KRW",
    sale_price_effective_date: "2026-12-27T09:00+0900/2026-12-27T00:01Z",
  };
  for (const [delta, n] of [
    [-1, 0],
    [0, 1],
    [59, 1],
    [60, 0],
  ]) {
    const r = read(csv(sale), { at: at + delta });
    assert.equal(r.costs.length, n);
    assert.equal(r.priorities.length, n);
  }
  for (const patch of [
    { price: "131999 KRW" },
    { price: "132000 USD" },
    { sale_price: "99001 KRW" },
    { sale_price: "99000 USD" },
    { sale_price_effective_date: "" },
    { sale_price_effective_date: "2026-12-26T22:00/2026-12-27T00:10Z" },
    { availability: "preorder" },
    { disclosure_date: "2026-12-28T00:00Z" },
  ]) {
    const text = csv({ ...sale, ...patch });
    assert.deepEqual(view(text).rows, [unknown]);
    assert.deepEqual(read(text).priorities, []);
  }
  assert.deepEqual(view(csv(sale, sale)).rows, [unknown]);
});

test("option color, exact seller SKU and physical stock are independent gates, even after reordering", () => {
  const header =
    "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity";
  const base = header + "\ncoat,TRUE,active,A,색,검정,130,,shopify,3\ncoat,,,B,,남색,160,,shopify,3";
  const live =
    header + "\ncoat,TRUE,active,B,색,남색,110,,shopify,4\ncoat,,,A,,검정,90,130,shopify,1";
  const feed = csv(
    { ...row, id: "A", price: "90 KRW", shipping: "KR:::5 KRW" },
    { ...row, id: "B", price: "110 KRW", shipping: "KR:::11 KRW" },
  );
  const opts = { ...config, approved: [1, 2], ceiling: "120", feed };
  const res = preview(base, live, "KRW", opts);
  assert.deepEqual(
    res.rows.map((r) => [r.before, r.after, r.minimum, r.kind]),
    [
      [1, 2, "95", "recheck"],
      [2, 1, "121", "over"],
    ],
  );
  for (const bad of [
    live.replace("남색", "흰색"),
    live.replace("active,B", "active,C"),
    live.replace("shopify,4", "shopify,0"),
    live.replace("shopify,4", ",4"),
  ]) {
    assert.deepEqual(
      attach(base, bad, "KRW", opts).costs.map((c) => c.before),
      [1],
    );
    assert.equal(preview(base, bad, "KRW", opts).rows[1].kind, "other");
  }
  assert.deepEqual(attach(base, live.replace("TRUE", "FALSE"), "KRW", opts).costs, []);
  assert.deepEqual(attach(base, live.replace("active,B", "active,A"), "KRW", opts).costs, []);
  assert.equal(preview(base, live.replace("110,,", "109,,"), "KRW", opts).rows[1].basis, "unknown");
  for (const availability of ["", "out_of_stock", "preorder", "in_stock ", "backorder"])
    assert.deepEqual(quoted({ availability }), unknown);
});

test("conditional subfields cannot bypass a row hold via a compound header", () => {
  for (const attr of [
    "loyalty_program",
    "pickup_method",
    "promotion_id",
    "availability_date",
    "shipping_label",
    "disclosure_date",
  ]) {
    assert.deepEqual(quoted({ [attr]: "2027-01-01T00:00Z" }), unknown);
    assert.equal(quoted({ [attr]: "" }).basis, "flat");
    for (const suffix of ["(program_label:tier_label:price)", " (price)"])
      assert.throws(() => read(csv({ ...row, [attr + suffix]: "club:gold:97000 KRW" })));
  }
});

test("reject conflicting or malformed files before selecting any row", () => {
  const body = csv(row);
  for (const feed of [
    "",
    "id,price,availability,shipping",
    body.replace("id,", ""),
    body.replace("shipping", "shipping_label"),
    body.replace("id,", " id,"),
    body.replace("shipping", "shipping(region:price)"),
    body.replace("shipping", "Shipping"),
    body.replace("id,", "id,id,"),
    body.replace("AG-LAMP", "AG-LAMP\0"),
    body.replace("AG-LAMP", "AG-LAMP\ufffd"),
    body.replace("AG-LAMP", '"AG-LAMP'),
    body.replace("AG-LAMP", "AG,LAMP"),
    body.replace("AG-LAMP", "AG-LAMP,unexpected"),
    csv({ ...row, sale_price: "99000 KRW" }),
    csv({ ...row, sale_price_effective_date: "" }),
    csv({ ...row, "shipping(country:price)": "KR:0 KRW" }),
    csv({ ...row, "shipping(country:region:service:price)": "KR:::0 KRW" }),
    csv({
      ...row,
      free_shipping_threshold: "",
      "free_shipping_threshold(country:price_threshold)": "",
    }),
    csv({ ...row, feed_label: "X" }, { ...row, id: "B", feed_label: "Y" }),
    csv({ ...row, content_language: "ko" }, { ...row, id: "B", content_language: "en" }),
    csv({ ...row, "sale price": "1 KRW" }),
    csv({ ...row, Availability: "out_of_stock" }),
    csv({ ...row, "disclosure\ndate": "" }),
    csv({ ...row, "shipping_\u200blabel": "one" }),
    csv({ ...row, ｐｒｉｃｅ: "1 KRW" }),
    csv({ ...row, shipping_mode: "premium" }),
    timed,
  ])
    assert.throws(() => read(feed));
  for (const patch of [
    { at: -1 },
    { at: "0" },
    { at: 1.5 },
    { at: Number.MAX_SAFE_INTEGER + 1 },
    { country: "KOR" },
    { country: "kr" },
    { country: " KR" },
    { country: 42 },
    { kind: "json" },
    { kind: "tsv" },
    { confirmed: false },
    { confirmed: 1 },
    { confirmed: null },
  ])
    assert.throws(() => read(body, patch));
  assert.throws(() => view(body, { ceiling: "0" }));
  assert.throws(() => attach(before, after, "GBP", { ...config, feed: body }));
});

test("CSV honors the exact byte, column and logical row limits", () => {
  const records = Array.from({ length: 2000 }, (_, i) => ({ ...row, id: i ? "other-" + i : row.id }));
  assert.equal(read(csv(...records)).costs.length, 1);
  assert.throws(() => read(csv(...records, row)));
  const padded = { ...row };
  for (let i = 0; i < 252; i++) padded["aux" + i] = "";
  assert.equal(read(csv(padded)).costs.length, 1);
  assert.throws(() => read(csv({ ...padded, extra: "" })));
  const head = csv({ ...row, description: "한글" });
  const exact = head + "a".repeat(4 * 1024 * 1024 - Buffer.byteLength(head));
  assert.equal(read(exact).costs.length, 1);
  assert.throws(() => read(exact + "a"));
});

const { build } = require("../tools/postage.js");
const policy = { country: "KR", fee: "3000", threshold: "99500", confirmed: true };
test("seller worksheet is a reusable current-price subset unrelated to the shopper", () => {
  const report = build(after, "KRW", policy);
  const { text, reasons, ...counts } = report;
  assert.deepEqual(reasons, {
    identity: 0,
    unlisted: 0,
    inventory: 1,
    shipping: 0,
    price: 0,
    sku: 0,
  });
  assert.deepEqual(counts, { total: 9, included: 8, excluded: 1, free: 2 });
  assert.doesNotMatch(text, /AG-FLASK|quilt|이불|ceiling|before|119000|approved/);
  assert.deepEqual(build(after, "KRW", { ...policy, ceiling: "1", approved: [7] }), report);
  const same = { kind: "tsv", approved: [1, 2, 3], ceiling: "101500" };
  assert.deepEqual(view(text, same), view(timed, same));
  const out = view(build(after, "KRW", { ...policy, threshold: "" }).text, same);
  assert.equal(out.recheck, 0);
  assert.equal(out.over, 2);
});
test("drops private, out of stock, digital, ambiguous and spreadsheet-active SKU rows", () => {
  const header =
    "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity,Variant Requires Shipping";
  const entry = (id, i) => "item-" + i + ",true,active," + id + ",kind,item,500,,shopify,1,true";
  const rows = ["=E2", "+221", "-42", "@CALL", "NEW", "new", "NO", "GIFT", "SKIP", "DRAFT", "OK"].map(
    entry,
  );
  rows[6] = rows[6].replace("1,true", "1,false");
  rows[7] = rows[7].replace("true,active", "false,active");
  rows[8] = rows[8].replace(",1,true", ",0,true");
  rows[9] = rows[9].replace("active", "draft");
  const info = build([header, ...rows].join("\n"), "KRW", policy);
  assert.equal(info.included, 1);
  assert.equal(info.excluded, 10);
  assert.deepEqual(info.reasons, {
    identity: 2,
    unlisted: 2,
    inventory: 1,
    shipping: 1,
    price: 0,
    sku: 4,
  });
  assert.equal(info.text.split("\n")[1], "OK\t500 KRW\tin_stock\tKR:::3000 KRW\tKR:99500 KRW");
  assert.equal(build([header, ...rows.slice(0, 10)].join("\n"), "KRW", policy).text, "");
});
test("seller input requires explicit approval, exact amounts and a complete, bounded export", () => {
  for (const p of [
    { confirmed: false },
    { confirmed: 1 },
    { country: "kR" },
    { threshold: "0" },
    { fee: "-1" },
    { fee: "3.25" },
    { threshold: "99000 KRW" },
    { threshold: null },
    { fee: 99 },
  ]) {
    assert.throws(() => build(after, "KRW", { ...policy, ...p }));
  }
  const us = build(after, "USD", { ...policy, country: "US", fee: "2.5", threshold: "" });
  assert.match(us.text, /US:::2.50 USD/);
  assert.doesNotMatch(us.text, /free_shipping_threshold/);
  const lines = after.trim().split("\n");
  const make = (n) =>
    [
      lines[0],
      ...Array.from({ length: n }, (_, i) =>
        lines[3].replace("lamp,", "lamp-" + i + ",").replace("AG-LAMP", "SKU" + i),
      ),
    ].join("\n");
  assert.equal(build(make(2000), "KRW", policy).included, 2000);
  assert.throws(() => build(make(2001), "KRW", policy));
});
