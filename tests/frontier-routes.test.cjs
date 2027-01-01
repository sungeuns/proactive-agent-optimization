"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const R = require("../tools/frontier_routes.cjs"),
  F = require("../tools/frontier.js"),
  G = require("../tools/frontier_groups.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const size = (x) => Buffer.byteLength(JSON.stringify(x));
const csv = R.example();
test("The 50-product example reverses the preferred route as interest grows", () => {
  const r = R.run(["demo"]);
  assert.deepEqual(r, R.estimate(csv, scope, 2, [0, 2]));
  assert.equal(r.candidates, 40);
  assert.deepEqual(
    r.choices.map((c) => c.options.reduce((a, b) => (a.bytes < b.bytes ? a : b)).method),
    ["direct", "direct", "relay", "relay"],
  );
  assert(!JSON.stringify(r).includes("P01"));
  assert.equal(R.estimate(csv, scope, 1).candidates, 10);
  assert.equal(R.estimate(csv, scope, 2).candidates, 20);
});
test("Offset enrollments and interleaved SKU ordering don't change eligibility", () => {
  const shifted = csv.replace(/^(\d+),/gm, (_all, x) => Number(x) + 10 + ",");
  const result = R.estimate(shifted, scope, 2, [10, 12]);
  const lines = shifted.split("\n");
  const swapped = [lines.shift()];
  while (lines.length) swapped.push(...lines.splice(0, 50).reverse());
  assert.deepEqual(R.estimate(swapped.join("\n"), scope, 2, [10, 12]), result);
  assert.equal(result.candidates, 40);
  for (const joins of [[], [0], [11], [10, 14], [10, 10], [10, 13, 12], [10, 11.5]])
    assert.throws(() => R.estimate(shifted, scope, 2, joins));
  assert.throws(() =>
    R.estimate(shifted.replace("P00,120000,2000,in", "P00,,,out"), scope, 2, [10, 12]),
  );
  assert.throws(() => R.estimate(shifted, scope, 3));
  assert.throws(() => R.run(["estimate", "missing", "shop", "winter", "0"]));
});
test("Independent byte count for a partial final group and a silent catalog", () => {
  const rows = [
    ["A", "9", "9"],
    ["B", "9", "9"],
    ["C", "8", "9"],
  ];
  const first = {
    step: 8,
    observedAt: 100,
    validUntil: 110,
    rows: rows.map(([id]) => [id, "9", "9"]),
  };
  const last = { step: 9, observedAt: 110, validUntil: 120, rows };
  const catalog = ["A", "B", "C"],
    width = 2,
    depth = 1;
  const r = R.measure([{ history: [first, last], scope }], "csv", 1, [width], [8]);
  const m = G.issue({
    history: [first, last],
    scope,
    depth,
    width,
    registeredSteps: [8],
    approved: true,
  });
  const cost = r.data[0];
  assert.equal(cost.visits, 1);
  assert.equal(cost.splitVisits, 1);
  assert.equal(cost.distinct, 1);
  const groups =
    size([Object.values(scope), 2, 0, 8, 1]) * 2 + size([Object.values(scope), 2, 1, 8, 1]);
  assert.equal(cost.setup.full, groups);
  assert.equal(cost.setup.cached, groups + size(catalog) * 3);
  assert.equal(cost.setup.split, groups + 2 * size(["A", "B"]) + size(["C"]));
  const published = Buffer.byteLength(m.packets[0].text) + size(m.manifest);
  assert.equal(cost.upload, published);
  assert.equal(cost.full, published);
  assert.equal(cost.cached, m.packets[0].text.length + size([1, m.manifest.pins[1]]));
  const direct =
    size(["front-1", Object.values(scope), 8, 9, 110, 120, 1, [rows[2]]]) + size([1, "f".repeat(64)]);
  assert.equal(cost.direct, direct + size([Object.values(scope), catalog, width, depth]));
  assert.equal(cost.split, direct);
  assert.equal(r.totals[0].direct[3], 1000 * (cost.direct + direct + cost.setup.split));
  const empty = R.measure(
    [{ history: [first, { ...last, rows: first.rows }], scope }],
    "csv",
    1,
    [2],
    [8],
  );
  assert.equal(empty.candidates, 0);
  assert.equal(empty.data[0].upload, 0);
  assert.equal(empty.data[0].split, 0);
  assert.equal(empty.data[0].setup.split, cost.setup.split);
});
test("A cached catalog must not accept a foreign group or a missing required packet", () => {
  const history = F.parse(csv).slice(0, 2);
  const bundle = G.issue({
    history,
    scope,
    depth: 1,
    width: 5,
    registeredSteps: [0],
    approved: true,
  });
  const { packets, manifest: m } = bundle,
    first = packets[0],
    ticket = [0, m.pins[0]];
  const route = { scope, catalog: m.catalog, width: m.width };
  assert.equal(R.fromCache(first, route, ticket, 0).view, null);
  assert.throws(() => R.fromCache(first, route, [1, m.pins[0]], 0));
  assert.throws(() => R.fromCache(first, route, [0, m.pins[1]], 0));
  assert.throws(() =>
    R.fromCache(first, { ...route, catalog: [...m.catalog.slice(0, -1), "Z"] }, ticket, 0),
  );
  assert.throws(() => R.decode({ ...bundle, packets: packets.slice(1) }));
  assert.throws(() => R.decode({ ...bundle, packets: [first, ...packets] }));
});
test("Split bills include both the overflow lookup and the routing ticket", () => {
  const rows = Array.from({ length: 180 }, (_, i) => [
    "P" + String(i).padStart(3, "0"),
    "99000",
    "100000",
  ]);
  const stamp = { scope, registeredStep: 0, step: 1, observedAt: 100, validUntil: 110, depth: 1 };
  const [p] = R.split(
    rows,
    rows.map((r) => r[0]),
    180,
    stamp,
  );
  assert.equal(JSON.parse(p.text)[7], null);
  assert.equal(p.copies, 180);
  assert.deepEqual(p.view.rows, rows);
  assert.equal(p.size, p.text.length + size(p.view) + size(p.ticket));
});
