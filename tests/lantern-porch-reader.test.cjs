"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const imported = require("../tools/lantern_porch.cjs");
const { decide } = imported;
const { sample, demo } = require("../examples/lantern/porch.cjs");

test("browser and Node agree on fresh receipts and do not change them", () => {
  const scope = { window: {} };
  const code = fs.readFileSync(
    require.resolve("../tools/lantern_porch.cjs"),
    "utf8",
  );
  vm.runInNewContext(code, scope);
  const client = scope.window.OfferWatchPorch;
  for (const api of [client, imported]) {
    assert.deepEqual(Object.keys(api), ["decide"]);
    assert.ok(Object.isFrozen(api));
    for (const [options, outcome] of [
      [{}, "within"],
      [{ change: -1 }, "within"],
      [{ change: 1 }, "over"],
      [{ cap: true }, "over"],
    ]) {
      const row = sample(options);
      const prior = structuredClone(row);
      assert.equal(api.decide(row), outcome);
      assert.deepEqual(row, prior);
      row.data.items.reverse();
      assert.equal(api.decide(row), outcome);
    }
  }
});

test("the host's budget is inclusive, even when a changed cap is affordable", () => {
  const s = sample({ cap: true });
  assert.equal(decide({ ...s, budget: 302699 }), "over");
  assert.equal(decide({ ...s, budget: 302700 }), "within");
  assert.equal(decide({ ...s, budget: 0 }), "over");
});

test("permission is required before any cart details are examined", () => {
  for (const permitted of [undefined, null, 1, 0, "true", false]) {
    assert.equal(
      decide({
        permitted,
        get data() {
          throw Error("cart accessed");
        },
      }),
      "withdrawn",
    );
  }
  for (const bad of [undefined, null, [], {}, ""])
    assert.equal(decide(bad), "withdrawn");
});

test("reject late, reversed and stale page observations", () => {
  const s = sample();
  for (const [delay, state] of [
    [-1, "recheck"],
    [0, "within"],
    [5000, "within"],
    [5001, "recheck"],
  ])
    assert.equal(decide({ ...s, now: s.start + delay }), state);
  for (const [slack, state] of [
    [-1, "expired"],
    [0, "expired"],
    [599, "expired"],
    [600, "within"],
  ])
    assert.equal(decide({ ...s, until: s.now + slack }), state);
  assert.equal(decide({ ...s, now: s.until }), "expired");
});

test("missing or malformed data never grants an amount", () => {
  const s = sample();
  for (const key of Object.keys(s)) {
    const r = sample();
    delete r[key];
    assert.equal(decide(r), key === "permitted" ? "withdrawn" : "recheck", key);
  }
  for (const key of Object.keys(s.data)) {
    const r = sample();
    delete r.data[key];
    assert.equal(decide(r), "recheck", key);
  }
  for (const items of [null, 7, {}, [null, null], new Array(2), [[], []]]) {
    const r = sample();
    r.data.items = items;
    assert.equal(decide(r), "recheck");
  }
});

test("stock errors and reduced quantities veto otherwise usable totals", () => {
  const s = sample();
  s.data.count = 2;
  s.data.clean = false;
  s.data.stockError = true;
  assert.equal(decide(s), "stock");
  s.data.stockError = false;
  assert.equal(decide(s), "quantity");
  for (const edit of [
    ([a]) => (a[1] = 1),
    ([a, b]) => (b[0] = a[0]),
    ([a]) => (a[0] = "TEA-53"),
    (items) => items.pop(),
    (items) => items.push(["TEA-53", 1, 5000, 0]),
  ]) {
    const r = sample();
    edit(r.data.items);
    assert.equal(decide(r), "quantity");
  }
});

test("an address and the original session must both match", () => {
  const s = sample();
  assert.equal(decide({ ...s, same: false }), "address");
  assert.equal(decide({ ...s, same: 1 }), "recheck");
  s.data.destination = false;
  assert.equal(decide(s), "address");
  s.data.destination = 1;
  assert.equal(decide(s), "recheck");
});

test("the visible total and both lines must reconcile even if the net is plausible", () => {
  const s = sample({ cap: true });
  for (const total of [null, 297700, 302699, 302701, "302700"])
    assert.equal(decide({ ...s, total }), "recheck");
  for (const edit of [
    (d) => d.items[0][2]++,
    (d) => d.items[1][3]--,
    (d) => {
      d.items[0][3] -= 5000;
      d.items[1][3] += 5000;
    },
    (d) => d.gross++,
    (d) => d.net--,
    (d) => (d.discount = 15000),
    (d) => (d.discount = 9999),
    (d) => d.items[1].push(0),
  ]) {
    const r = sample({ cap: true });
    edit(r.data);
    assert.equal(decide(r), "recheck");
  }
});

test("the coupon, KRW, free shipping, clean totals and completed calculation matter", () => {
  for (const [key, value] of [
    ["stockError", 0],
    ["free", false],
    ["ready", false],
    ["clean", false],
    ["currency", "JPY"],
    ["prec", 2],
    ["shipping", null],
    ["shipping", 1],
    ["tax", 1],
    ["fees", 1],
    ["code", "leaf24"],
  ]) {
    const r = sample();
    r.data[key] = value;
    assert.equal(decide(r), "recheck", key);
  }
  for (const value of [
    "",
    "LEAF23",
    "leaf 23",
    "leaf_23",
    "leaf23\n",
    null,
    23,
  ]) {
    const r = sample();
    r.data.code = r.expected = value;
    assert.equal(decide(r), "recheck");
  }
});

test("integer values are never inferred from text, null or booleans", () => {
  for (const bad of [
    null,
    false,
    true,
    -1,
    NaN,
    Infinity,
    0.5,
    Number.MAX_SAFE_INTEGER + 1,
    "0",
  ]) {
    const row = sample();
    for (const key of ["budget", "start", "now", "until", "total"])
      assert.equal(decide({ ...row, [key]: bad }), "recheck", key);
    for (const key of [
      "count",
      "prec",
      "discount",
      "tax",
      "shipping",
      "fees",
      "net",
      "gross",
    ])
      assert.equal(
        decide({ ...row, data: { ...row.data, [key]: bad } }),
        "recheck",
        key,
      );
    for (const index of [1, 2, 3]) {
      const r = sample();
      r.data.items[0][index] = bad;
      assert.equal(decide(r), "recheck");
    }
  }
});

test("example suppresses amounts for all unconfirmed checkouts", () => {
  assert.deepEqual(
    demo().map(({ state, krw }) => [state, krw]),
    [
      ["within", 297700],
      ["over", 302700],
      ["within", 297698],
      ["over", 297702],
      ["recheck", undefined],
      ["recheck", undefined],
      ["quantity", undefined],
      ["stock", undefined],
      ["address", undefined],
      ["expired", undefined],
      ["withdrawn", undefined],
    ],
  );
});
