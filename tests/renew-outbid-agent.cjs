"use strict";
const assert = require("node:assert/strict"),
  path = require("node:path"),
  fs = require("node:fs");
const kit = path.basename(__filename) === "check.cjs";
const base = path.join(__dirname, kit ? "" : "../tools");
const audit = require(path.join(base, "offerwatch_renew_outbid_check.js"));
const engine = require(path.join(base, "offerwatch_renew_outbid.js"));
const choose = require(
  path.join(base, "offerwatch_renew_outbid_choice.js"),
).choose;
const sample = kit
  ? JSON.parse(fs.readFileSync(path.join(base, "측정.json"), "utf8"))
  : JSON.parse(
      fs
        .readFileSync(path.join(base, "../docs/renew-outbid.ko.html"), "utf8")
        .match(/const data = (.+);/)[1],
    );
assert.equal(sample.mapper.length, 13);
let original = 0,
  repaired = 0,
  unexpected = 0;
for (const r of sample.mapper) {
  const f = audit.inspect(r.scope, r.micros, r.settings, r.carts);
  if (r.scope === "postcodes") assert.equal(f.status, "zone");
  else assert.equal(f.status, r.settings[0] >= 1000 ? "amount" : "sample");
  original += f.matches.filter(Boolean).length;
  for (let j = 0; j < 2; j++) {
    const postcode = ["04524", "63122"][j];
    const applicable = f.proposed.filter(
      (x) =>
        !x.shippingDestination[0].postalCode ||
        x.shippingDestination[0].postalCode[0] === postcode,
    );
    assert.equal(applicable.length, 1);
    repaired += Number(applicable[0].shippingRate.value === r.carts[j]);
  }
  assert.equal(
    audit.inspect(r.scope, r.micros, r.settings, [r.carts[0] + 1, r.carts[1]])
      .proposed,
    null,
  );
}
assert.deepEqual([original, repaired], [6, 26]);
for (const raw of [
  "1",
  "0000000",
  "3,000,000",
  "4000",
  "1e6",
  null,
  {},
  1000000,
  "1000000000000001",
]) {
  assert.throws(() => audit.inspect("national", raw, [0, 0], [0, 0]));
}
assert.equal(audit.inspect("postcodes", "0", [0, 0], [0, 0]).status, "zone");
let trials = 0,
  stamp = 0;
for (let a = 1; a <= 6; a++)
  for (let b = 1; b <= 6; b++)
    for (let x = 0; x <= 5; x++)
      for (let y = 0; y <= 5; y++)
        for (let px = 0; px <= 3; px++)
          for (let py = 0; py <= 3; py++) {
            const open = [
                { unit: 4, shipping: px },
                { unit: 5, shipping: py },
              ],
              items = [a, b],
              fees = [x, y],
              totals = [a + x, b + y];
            const goal = Math.min(4 + px, 5 + py),
              possible = Math.min(...totals) < goal;
            for (const fresh of [
              [x, null],
              [null, y],
              [x, y],
            ]) {
              const result = choose(open, items, fresh);
              assert.equal(result.goal, goal);
              assert.equal(totals[result.pick] < goal, possible);
              const predicted = engine.choose(open, items, fresh);
              assert.equal(
                predicted.projected[predicted.pick],
                Math.min(a + (fresh[0] ?? px), b + (fresh[1] ?? py)),
              );
              trials++;
            }
            const r = audit.plan(
              open,
              items,
              [1, 1],
              [5, 5],
              [x === px ? 0 : 2, y === py ? 1 : 5],
            );
            if (r.status !== "ambiguous") {
              const hit =
                r.pick !== "none" && totals[r.pick === "A" ? 0 : 1] < goal;
              assert.equal(hit, possible);
            } else if (possible && totals[r.pick === "A" ? 0 : 1] >= goal)
              unexpected++;
            stamp++;
          }
assert(unexpected > 0);
const open = [
    { unit: 96000, shipping: 4000 },
    { unit: 96500, shipping: 4500 },
  ],
  items = [96000, 96000];
const bad = audit.evaluate(open, items, [4, 3000], [4000, 3000]);
assert(bad.paths[3].missed && !bad.paths[4].missed);
const lost = audit.evaluate(open, [96000, 95000], [3000, null], [3000, 3000]);
assert.equal(lost.paths[3].extra, 1000);
for (const args of [
  [
    [1, 1],
    [1, 2],
    [0, 0],
  ],
  [
    [2, 2],
    [5, 5],
    [6, 0],
  ],
  [
    [2, 2],
    [5, 5],
    [null, 0],
  ],
])
  assert.throws(() => audit.plan(open, items, ...args));
for (const q of [
  [null, -1],
  [NaN, 0],
  ["0", null],
  [false, true],
  [undefined, 0],
  [],
])
  assert.throws(() => choose(open, items, q));
const q = {
  rev: 1,
  sku: "OW-A",
  shop: "A",
  zone: "04524",
  currency: "KRW",
  quantity: 1,
  status: 201,
  shipping: 3000,
  unit: 96000,
  fee: 0,
  total: 99000,
  until: 10000,
};
const st = { open, rev: 1, seen: false, allowed: true };
const gate = (changes = {}, state = {}, t = 8000) =>
  engine.gate(
    { ...st, ...state },
    [
      { sku: q.sku, due: q.until, unit: q.unit },
      { sku: "OW-B", due: q.until, unit: 96000 },
    ],
    0,
    { ...q, ...changes },
    t,
  );
assert.equal(gate(), "candidate");
assert.equal(gate({ shipping: 4000, total: 100000 }), "over");
assert.equal(gate({}, { seen: true }), "withdrawn");
assert.equal(gate({}, { allowed: false }), "withdrawn");
assert.equal(gate({}, {}, 8600), "late");
for (const tamper of [
  { status: 200 },
  { rev: 2 },
  { sku: "OW-B" },
  { shop: "B" },
  { until: 9000 },
  { quantity: 2 },
  { zone: "63122" },
  { currency: "USD" },
  { unit: 95999 },
  { fee: 1 },
  { shipping: 4 },
  { total: 99001 },
])
  assert.equal(gate(tamper), "reject");
console.log({ trials, stamp, ambiguousMisses: unexpected, original, repaired });
