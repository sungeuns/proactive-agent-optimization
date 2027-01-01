"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { group } = require("../tools/basis_groups.cjs");

const scope = () => ["store", "sale", "west"];
function offer(patch = {}) {
  return {
    scope: scope(),
    approved: true,
    complete: true,
    revision: 2,
    now: 50,
    until: 100,
    items: [
      ["X00", 9700, "S0", "F0"],
      ["X01", 9701, "S0", "F0"],
      ["X02", 9702, "S1", "F0"],
    ],
    ...patch,
  };
}
function batch(patch = {}) {
  return {
    scope: scope(),
    approved: true,
    revision: 2,
    now: 51,
    rows: [
      ["X02", 9702, 9943],
      ["X00", 9700, 10001],
    ],
    ...patch,
  };
}
const expected = [
  ["X00", 10001],
  ["X01", 10002],
  ["X02", 9943],
];

test("A fee cut affecting one of 48 SKUs gets its own lead and crosses the budget", () => {
  for (const discounted of [0, 14, 23, 24, 47]) {
    const cut = discounted === 23 || discounted === 24 ? 35 : 60;
    const items = Array.from({ length: 48 }, (_, i) => [
      "X" + String(i).padStart(2, "0"),
      9700 + i,
      i === discounted ? "S1" : "S0",
      "F0",
    ]);
    const task = group(offer({ items }));
    const second = discounted === 0 ? 1 : discounted;
    assert.deepEqual(task.select, ["X00", items[second][0]]);
    const rows = [second, 0].map((i) => [
      items[i][0],
      9700 + i,
      10001 + i - (i === discounted ? cut : 0),
    ]);
    const totals = task.expand(batch({ rows }));
    assert.deepEqual(
      totals,
      items.map(([id], i) => [id, 10001 + i - (i === discounted ? cut : 0)]),
    );
    assert.deepEqual(
      totals.filter(([, v]) => v <= 10000).map(([id]) => id),
      [items[discounted][0]],
    );
  }
});

test("Both delivery and packing keys must match; a null in either slot isolates the SKU", () => {
  const items = [];
  const heads = [];
  const expected = [];
  // Every label pair repeats twice. Only the four fully known pairs can share.
  for (const shipping of [null, "S0", "S1"]) {
    for (const packing of [null, "F0", "F1"]) {
      for (let copy = 0; copy < 2; copy++) {
        const n = items.length;
        const known = shipping !== null && packing !== null;
        const charge = known ? (shipping === "S1" ? 31 : 0) + (packing === "F1" ? 5 : 0) : 100 + n;
        const id = "K" + n;
        items.push([id, n, shipping, packing]);
        expected.push([id, n + charge]);
        if (!known || copy === 0) heads.push([id, n, n + charge]);
      }
    }
  }
  const reduced = group(offer({ items }));
  assert.equal(reduced.select.length, 14);
  assert.deepEqual(
    reduced.select,
    heads.map(([id]) => id),
  );
  assert.deepEqual(reduced.expand(batch({ rows: heads.reverse() })), expected);
  const full = group(offer({ items, complete: false }));
  assert.deepEqual(
    full.select,
    items.map(([id]) => id),
  );
  const rows = expected.map(([id, total], i) => [id, i, total]);
  assert.deepEqual(full.expand(batch({ rows })), expected);
});

test("Two thousand unique SKUs fit, and fee pairs with embedded dots remain distinct", () => {
  const items = Array.from({ length: 2000 }, (_, i) => [
    "Q" + i,
    1 + i,
    i % 2 ? "S.0" : "S",
    i % 2 ? "F" : "0.F",
  ]);
  const plan = group(offer({ items }));
  assert.deepEqual(plan.select, ["Q0", "Q1"]);
  assert.deepEqual(
    plan.expand(
      batch({
        rows: [
          ["Q0", 1, 1],
          ["Q1", 2, 3],
        ],
      }),
    ),
    items.map(([id, unit], i) => [id, unit + (i % 2)]),
  );
  assert.throws(() => group(offer({ items: [...items, ["Q2000", 1, "S", "P"]] })));
});

test("Unknown policy, malformed flags, consent, duplicate and invalid identities fail at selection", () => {
  for (const patch of [
    { approved: false },
    { approved: 1 },
    { complete: undefined },
    { complete: "true" },
    { revision: 0 },
    { revision: 2.5 },
    { revision: Number.MAX_SAFE_INTEGER + 1 },
    { scope: null },
    { scope: ["store", "west"] },
    { scope: ["store", "sale", ""] },
    { scope: ["store", , "west"] },
    { scope: ["store", "sale", "a".repeat(65)] },
    { now: -1 },
    { now: 50.5 },
    { now: 100 },
    { until: 49 },
    { until: Infinity },
    { items: [] },
    { items: Array(2001).fill(["sku", 1, "s", "p"]) },
  ])
    assert.throws(() => group(offer(patch)));
  for (const bad of [
    undefined,
    [],
    ["B", 0, "S0"],
    ["B", 0, "S0", "F1", 0],
    ["A", 3, "X", "X"],
    ["a", 4, null, null],
    ["bad id", 1, null, null],
    ["B", undefined, null, null],
    ["B", -0, null, null],
    ["B", 1.5, null, null],
    ["B", 1e12, null, null],
    ["B", 0, undefined, "F0"],
    ["B", 0, "", "F0"],
    ["B", 0, "S0", false],
    ["B", 0, {}, null],
    ["B", 0, null, []],
  ]) {
    assert.throws(() => group(offer({ items: [["A", 0, "S0", "F0"], bad] })));
  }
});

test("Batch revision, current approval, exact three-part scope and half-open window are bound", () => {
  for (const now of [50, 99]) assert.deepEqual(group(offer()).expand(batch({ now })), expected);
  for (const patch of [
    { revision: 1 },
    { revision: 3 },
    { revision: "2" },
    { approved: false },
    { approved: 1 },
    { scope: ["other", "sale", "west"] },
    { scope: ["store", "other", "west"] },
    { scope: ["store", "sale", "other"] },
    { scope: [...scope(), "other"] },
    { scope: { toJSON: scope } },
    { scope: Object.assign(["other", "sale", "west"], { toJSON: scope }) },
    { now: 49 },
    { now: 100 },
    { now: 101 },
    { now: "51" },
    { now: 51.5 },
    { now: NaN },
  ]) {
    const plan = group(offer());
    assert.throws(() => plan.expand(batch(patch)));
    assert.throws(() => plan.expand(batch()));
  }
});

test("No partial output for missing, extra, malformed, duplicated, or substituted receipts", () => {
  const [a, b] = batch().rows;
  for (const rows of [
    undefined,
    null,
    [],
    [a],
    [a, b, b],
    [a, a],
    [a, undefined],
    [a, b.slice(0, 2)],
    [a, [...b, 5]],
    [a, ["X01", 9701, 10002]],
    [a, ["x00", 9700, 10001]],
    [a, ["X00", 9701, 10001]],
    [a, ["X00", "9700", 10001]],
    [a, ["X00", 9700, 9699]],
    [a, ["X00", 9700, 9700.1]],
    [a, ["X00", 9700, 1e12]],
  ]) {
    const plan = group(offer());
    assert.throws(() => plan.expand(batch({ rows })));
    assert.throws(() => plan.expand(batch()));
  }
});

test("Zero price and free shipping work; reject signed zero or overflow in inferred totals", () => {
  const max = 999999999999;
  const items = [
    ["free", 0, "S", "P"],
    ["costly", max, "S", "P"],
  ];
  const build = () => group(offer({ items }));
  assert.deepEqual(build().expand(batch({ rows: [["free", 0, 0]] })), [
    ["free", 0],
    ["costly", max],
  ]);
  for (const row of [
    ["free", -0, 0],
    ["free", 0, -0],
    ["free", 0, 1],
  ]) {
    assert.throws(() => build().expand(batch({ rows: [row] })));
  }
});

test("Selection snapshots are detached from mutable inputs and the exported list, and expire on use", () => {
  const original = offer();
  const plan = group(original);
  original.items[0][0] = "newItem";
  original.items[1][1] = 500;
  original.items[1][2] = "S1";
  original.items.length = 0;
  original.scope[2] = "east";
  original.revision++;
  original.until = 1000;
  plan.select.splice(0, 2, "newItem");
  const reply = batch();
  const result = plan.expand(reply);
  reply.rows[1][2] = 9700;
  assert.deepEqual(result, expected);
  assert.throws(() => plan.expand(batch()));
  const other = offer();
  const second = group(other);
  other.scope[2] = "east";
  assert.throws(() => second.expand(batch({ scope: other.scope })));
});
