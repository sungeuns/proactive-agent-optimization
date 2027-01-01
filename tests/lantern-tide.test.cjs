"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { products, quote, compare, swap } = require("../docs/lantern-tide.js");

const trial = (options = {}) =>
  compare({
    order: products,
    price: 104200,
    cap: 105000,
    timing: "after",
    intent: "save",
    ...options,
  });

test("the coupon removes free shipping on the first SKU, not on the exact threshold", () => {
  assert.deepEqual(quote(104200, "after"), {
    price: 104200,
    subtotal: 94200,
    basis: 94200,
    plainFee: 0,
    couponFee: 15000,
    plain: 104200,
    total: 109200,
    saving: -5000,
  });
  assert.equal(quote(104200, "before").total, 94200);
  assert.equal(quote(110000, "after").couponFee, 0);
  assert.equal(quote(109999, "after").couponFee, 15000);
  assert.equal(quote(100000, "before").couponFee, 0);
  assert.equal(quote(99999, "before").couponFee, 15000);
  assert.equal(quote(99999, "after").plain, 114999);
  assert.equal(quote(99999, "after").total, 104999);
});

test("missing timing spends the only cart on the earliest possibility, without a retry", () => {
  const { known, unknown, rows } = trial();
  assert.deepEqual(known, { checked: "TEA-52", winner: "TEA-52", carts: 1 });
  assert.deepEqual(unknown, { checked: "TEA-51", winner: null, carts: 1 });
  assert.deepEqual(
    rows.map((row) => row.reason),
    ["both", "eligible", "both", "eligible"],
  );
  assert.equal(trial({ timing: "before" }).known.winner, "TEA-51");
  assert.equal(trial({ timing: "before" }).unknown.winner, "TEA-51");
});

test("the current no-code cart is the savings baseline, even after a price increase", () => {
  const r = trial({ price: 110001 });
  assert.deepEqual(
    [r.rows[0].actual.plain, r.rows[0].actual.total, r.rows[0].actual.saving],
    [110001, 100001, 10000],
  );
  assert.equal(r.known.winner, "TEA-51");
  assert.equal(r.unknown.winner, "TEA-51");
  assert.equal(trial({ cap: 120000, intent: "coupon" }).known.winner, "TEA-51");
  assert.equal(trial({ cap: 120000, intent: "save" }).known.winner, "TEA-52");
  assert.equal(trial({ cap: 105000, intent: "coupon" }).known.winner, "TEA-52");
});

test("publishing timing may allow zero carts when no offer meets the conditions", () => {
  const r = trial({ order: ["TEA-51", "TEA-53"] });
  assert.deepEqual(r.known, { checked: null, winner: null, carts: 0 });
  assert.deepEqual(r.unknown, { checked: "TEA-51", winner: null, carts: 1 });
  const reverse = trial({ order: ["TEA-54", "TEA-52"] });
  assert.equal(reverse.known.winner, "TEA-54");
  assert.equal(reverse.unknown.winner, "TEA-54");
});

function* orders(prefix = []) {
  if (prefix.length >= 2) yield prefix;
  for (const id of products)
    if (!prefix.includes(id)) yield* orders([...prefix, id]);
}

test("all 960 configurations agree with an independent table of cart totals", () => {
  let tested = 0;
  for (const order of orders())
    for (const price of [104200, 110001])
      for (const cap of [105000, 120000])
        for (const intent of ["coupon", "save"])
          for (const timing of ["before", "after"]) {
            // Columns are without code, code with pre-discount threshold, code with post-discount threshold.
            const truth = {
              "TEA-51":
                price === 104200
                  ? [104200, 94200, 109200]
                  : [110001, 100001, 100001],
              "TEA-52": [110000, 100000, 100000],
              "TEA-53": [109999, 99999, 114999],
              "TEA-54": [114999, 104999, 104999],
            };
            const column = timing === "before" ? 1 : 2;
            const eligible = (id, index) =>
              truth[id][index] <= cap &&
              (intent === "coupon" || truth[id][index] < truth[id][0]);
            const actual = order.find((id) => eligible(id, column)) ?? null;
            const possible =
              order.find((id) => eligible(id, 1) || eligible(id, 2)) ?? null;
            const result = compare({ order, price, cap, intent, timing });
            assert.deepEqual(result.known, {
              carts: actual ? 1 : 0,
              checked: actual,
              winner: actual,
            });
            assert.deepEqual(result.unknown, {
              carts: possible ? 1 : 0,
              checked: possible,
              winner: possible && eligible(possible, column) ? possible : null,
            });
            assert.deepEqual(
              result.rows.map((row) => row.id),
              order,
            );
            for (const { id, actual: bill } of result.rows) {
              assert.equal(bill.total, truth[id][column]);
              assert.equal(bill.saving, truth[id][0] - truth[id][column]);
            }
            tested++;
          }
  assert.equal(tested, 960);
});

test("a changed priority swaps two items without changing the input", () => {
  let tested = 0;
  for (const order of orders()) {
    if (order.length !== 4) continue;
    for (const id of products)
      for (let rank = 1; rank <= 4; rank++) {
        const changed = swap(order, rank, id);
        assert.equal(changed[rank - 1], id);
        assert.deepEqual([...changed].sort(), products);
        assert.deepEqual(swap(changed, rank, order[rank - 1]), order);
        tested++;
      }
  }
  assert.equal(tested, 384);
});

test("malformed conditions cannot silently change the price or user intent", () => {
  for (const order of [
    [],
    ["TEA-51"],
    ["TEA-51", "TEA-51"],
    ["TEA-52", "TEA-55"],
    null,
    Array(2),
  ])
    assert.throws(() => trial({ order }), RangeError);
  for (const invalid of [
    { cap: "105000" },
    { price: 110000 },
    { intent: "any" },
    { timing: null },
  ])
    assert.throws(() => trial(invalid), RangeError);
  assert.throws(() => swap(products, 0, "TEA-52"), RangeError);
  assert.throws(() => swap(products, 1, "outside"), RangeError);
  assert.throws(() => quote(NaN, "before"), RangeError);
  assert.throws(() => quote(105000, "unknown"), RangeError);
});

test("only local resources are linked and there is no delivery, network access or persistent state", () => {
  const read = (ext) =>
    fs.readFileSync(
      path.join(__dirname, "../docs/lantern-tide." + ext),
      "utf8",
    );
  const html = read("ko.html");
  assert.match(html, /connect-src 'none'/);
  assert.deepEqual(
    [...html.matchAll(/(?:src|href)="([^"]+)"/g)].map((m) => m[1]),
    ["lantern-tide.js", "lantern-flock.ko.html"],
  );
  assert.doesNotMatch(
    read("js"),
    /\b(?:fetch|Notification|XMLHttpRequest|localStorage|sessionStorage|indexedDB|innerHTML|WebSocket|sendBeacon)\b/,
  );
  for (const id of [
    "intent",
    "price",
    "count",
    "timing",
    "cap",
    "known",
    "unknown",
    "summary",
    "reset",
  ])
    assert.equal(html.split('id="' + id + '"').length, 2);
});
