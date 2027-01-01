"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { compare } = require("../tools/twin.js");
const { trial, csv } = require("../optional/twin_queue.cjs");

const header =
  "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity";
const base = "milk,TRUE,active,001,종류,기본,10000,,shopify,8";
const sale = "milk,TRUE,active,001,종류,기본,8000,10000,shopify,8";
const input = (...rows) => [header, ...rows].join("\r\n");
const run = (a, b, currency = "KRW") => compare(a, b, currency);
const single = (a, b, currency) => run(input(a), input(b), currency).rows[0];
test("quoted newlines, emojis, escaped quotes, BOM, aliasing and product reordering", () => {
  const old =
    "\ufeff" +
    header.replace("Price", "Variant Price") +
    ",Description\r\n" +
    base +
    ',"🎈 ""우유"",\r\n한국어"\r\n' +
    base.replace("milk", "p").replace("001", "9") +
    ",text";
  const now = input(sale.replace("milk", "p").replace("001", "9"), sale);
  assert.deepEqual(
    run(old, now).rows.map((r) => r.before),
    [2, 1],
  );
  assert.equal(run(old, now).summary.candidates, 2);
  assert.equal(run(now.replace(/\r/g, ""), old).summary.counts.up, 2);
});
test("reject malformed records, conflicting aliases and unknown option dimensions", () => {
  for (const broken of [
    input(base + ",x"),
    input(base.slice(0, -3)),
    input('"' + base),
    input('"milk"bad' + base.slice(4)),
    input(base.replace("milk", 'm"ilk')),
    input(base).replace("Price,", "Variant Price,Price,"),
    input(base).replace("SKU", ""),
    input(base).replace("Handle", "Option4 name"),
    input(base).replace("Status", "Option2 choices"),
    input(base).replace("Status", "\ufffd"),
    input(""),
    "",
    null,
  ]) {
    assert.throws(() => run(input(base), broken));
  }
  assert.throws(() => run(input(base), input(sale), "ZZZ"));
});
test("guard inventory, previous coverage and product status", () => {
  for (const [field, to] of [
    ["active", "draft"],
    ["active", ""],
    ["TRUE", "FALSE"],
    ["shopify", ""],
    ["shopify", "manual"],
    [",8", ",0"],
    [",8", ",-1"],
    [",8", ",1.5"],
  ]) {
    const mutate = (row) => (field === ",8" ? row.slice(0, -2) + to : row.replace(field, to));
    assert.equal(single(base, mutate(sale)).kind, "hold");
    assert.equal(single(mutate(base), sale).kind, "unknown");
  }
  assert.equal(run(input(base), input(sale).replace("Status", "Other")).summary.counts.hold, 1);
});
test("compare-at only, upward movement, no reference, and prior compare-at", () => {
  assert.equal(single(base, base.replace(",,", ",15000,")).kind, "badge");
  assert.equal(single(base, sale.replace("8000,10000", "11000,12000")).kind, "up");
  assert.equal(single(base, sale.replace(",10000,", ",,")).kind, "drop");
  assert.equal(single(base.replace(",,", ",15000,"), base).kind, "same");
  assert.equal(single(base, sale.replace(",10000,", ",bad,")).kind, "bad");
});
test("fixed-point totals for zero, one and two fractional digits", () => {
  const old = (p) => base.replace("10000", p);
  for (const code of ["USD", "MYR", "EUR"]) {
    assert.equal(single(old("1.2"), old("1.10"), code).from, "1.20");
    assert.equal(single(old("999999999999999.01"), old("999999999999999"), code).kind, "drop");
    assert.equal(single(old("1"), old("0.01"), code).to, "0.01");
  }
  for (const code of ["JPY", "KRW"]) {
    assert.equal(single(old("1.00"), old("1.0"), code).from, "1");
    for (const bad of [
      "9999999999999999",
      "01",
      "1.01",
      "1.000",
      "0",
      "1e6",
      "-3",
      " 8",
      "NaN",
      "",
      "'4",
      "=1+1",
    ]) {
      assert.equal(single(base, old(bad), code).kind, "bad");
    }
  }
});
test("image records count toward logical index but never carry another product's fields", () => {
  const h = header + ",Image Src\n";
  const image = "milk,,,,,,,,,,img\n";
  const first = base.replace("001", "002").replace("기본", "다른") + ",\n";
  const last = "milk,,,001,,기본,8000,10000,shopify,8,";
  const joined = run(input(base), h + first + image + last);
  assert.equal(joined.summary.ignored, 1);
  assert.equal(joined.rows[1].after, 3);
  assert.equal(joined.rows[1].kind, "sale");
  assert.equal(
    run(input(base), h + first + image.replace("milk", "other") + last).summary.candidates,
    0,
  );
  assert.equal(
    run(input(base), h + first + image + last.replace("milk,,,", "milk,FALSE,,")).summary.candidates,
    0,
  );
  assert.equal(run(input(base), h + first + last.replace("shopify,8", ",")).rows[1].kind, "hold");
});
test("barcode, linked dimensions, weight, shrinkflation, and nonstandard option spacing", () => {
  for (const [extra, a, b] of [
    ["Unit price total measure,Unit price total measure unit", "1000,g", "500,g"],
    ["Variant Barcodes", "a", "b"],
    ["Variant Grams", "250", "220"],
    ["Option1 LinkedTo", "first", "second"],
    ["Option 2 name,Option 2 value", "용량,1000g", "용량,500g"],
    ["Option2 name,Option2 value,Option3 name,Option3 value", "크기,M,색,녹", "크기,M,색,청"],
  ]) {
    const fixture = (record, value) => header + "," + extra + "\n" + record + "," + value;
    assert.equal(run(fixture(base, a), fixture(sale, b)).rows[0].kind, "identity");
    assert.equal(run(fixture(base, a), fixture(sale, a)).summary.candidates, 1);
  }
});
test("ambiguous rows are all accounted for, price changes alone cannot establish identity", () => {
  for (const twin of ["001", " 001", "001\u200b", "００１"]) {
    const other = sale.replace("milk", "different").replace("001", twin);
    const r = run(input(base), input(sale, other));
    assert.equal(r.summary.counts.identity, 3);
    assert.equal(r.summary.candidates, 0);
    assert.equal(run(input(sale, other), input(base)).summary.counts.identity, 3);
  }
  for (const variant of ["기본", "기본 ", "기본\u200b"]) {
    const r = run(input(base), input(sale, sale.replace("001", "002").replace("기본", variant)));
    assert.equal(r.summary.counts.identity, 2);
    assert.equal(r.summary.candidates, 0);
  }
  const noSKU = (r) => r.replace("001", "");
  assert.equal(run(input(noSKU(base)), input(noSKU(sale))).summary.counts.identity, 2);
  assert.equal(single(base, sale.replace("milk", "oat")).kind, "identity");
});
test("arbitrary product text is inert and absent from outputs and diagnostics", () => {
  for (const marker of ["__proto__", "constructor", "<svg onload=alert()>", "=unsafe", "'secret'"]) {
    const set = (r) => r.replace("001", marker);
    const outcome = single(set(base), set(sale));
    assert.equal(outcome.kind, "sale");
    assert.ok(!JSON.stringify(outcome).includes(marker));
    assert.throws(
      () => run(input(base), input(set(sale) + "xx,")),
      (e) => !e.message.includes(marker),
    );
  }
});
test("bounded work for excessive columns, records and multibyte files", () => {
  const tooMany = Array(50002).join(",,,,,,,,,\n");
  assert.throws(() => run(input(base), input(tooMany)), /50,000/);
  assert.throws(() => run(input(base), "가".repeat(5600000)), /16 MiB/);
  assert.throws(() => run(input(base), ",".repeat(512)), /512/);
});
test("a later decline after the first rebound does not count as timely", () => {
  const r = trial(
    [
      { seen: 15, lower: 13, down: 5, start: 0, end: 1, closed: true },
      { seen: 15, lower: 0, down: 0, start: 14, end: 14, closed: false },
    ],
    1,
    "late",
  );
  assert.equal(r.any, 1);
  assert.equal(r.within, 0);
  assert.equal(r.one, 0);
  const shown = run(
    csv(
      [
        [300, 200],
        [100, 0],
      ],
      0,
    ),
    csv(
      [
        [300, 200],
        [100, 0],
      ],
      1,
    ),
    "MYR",
  );
  assert.equal(shown.summary.counts.drop, 1);
  assert.equal(shown.summary.counts.missing, 1);
});
