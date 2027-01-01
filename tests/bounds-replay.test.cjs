"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { scenes } = require("../results/measured/bounds-store.json");
const B = require("../tools/bounds.js"),
  replay = require("../optional/bounds_replay.cjs");
const stored = require("../results/bounds-replay.json");
test("Two Woo panels reproduce every queue decision and measured budget, including loss", () => {
  assert.deepEqual(replay.report(), stored);
  assert.deepEqual(stored.wide, stored.htmlSame);
  assert.deepEqual(stored.htmlWide.normal, stored.wide.normal);
  assert.deepEqual(stored.probe.normal, stored.observed.normal);
  assert.deepEqual(stored.observed.normal, stored.htmlExact.normal);
  assert.deepEqual(
    stored.wide.normal.map((x) => x.found),
    [5, 8, 8],
  );
  assert.equal(stored.maximum.normal[2].first, 0);
  assert.equal(stored.policy.sweep.checks, 442);
  assert.equal(stored.wide.sweep.checks, 549);
  assert.equal(stored.probe.traffic.probes, 19);
});
test("Each store's real cart provides independent truth. A later first match requires fresh stock and payment.", () => {
  for (const [k, r] of Object.entries(stored)) {
    for (const [idx, details] of [r.details, r.afterLoss].entries()) {
      let shown = 0,
        checks = 0;
      for (const [sku, trace] of Object.entries(details)) {
        const rows = scenes[sku[0]];
        const reality = rows
          .filter((t) => {
            const c = t.carts[sku];
            return c.status === "ready" && c.total - c.shipping <= 97000 && c.total <= 100000;
          })
          .map((x) => x.step);
        assert.deepEqual(trace.eligible, reality);
        assert.deepEqual(
          trace.checks,
          [...new Set(trace.checks)].sort((a, b) => a - b),
        );
        if (idx && reality.length) assert(!trace.checks.includes(reality[0]));
        const first = trace.checks.find((i) => reality.includes(i)) ?? null;
        assert.equal(trace.found, first, k + sku);
        if (first !== null) {
          shown++;
          assert.equal(first, trace.checks.at(-1));
        }
        checks += trace.checks.length;
      }
      const tallies = (idx ? r.loss : r.normal)[2];
      assert.equal(tallies.found, shown);
      assert.equal(tallies.checks, checks);
      assert.equal(tallies.rejected, checks - shown);
    }
  }
  const a = scenes.A;
  assert.deepEqual(a[2].products[1], a[3].products[1]);
  assert.equal(a[2].html.A1, a[3].html.A1);
  assert.equal(a[2].carts.A1.total, 103000);
  assert.equal(a[3].carts.A1.total, 100000);
  assert.equal(stored.unit.details.A1.found, null);
  assert.equal(stored.wide.details.A1.found, 3);
});
test("Across 60 personal cap pairs, the approved fee range never excludes the first real hit when checks are available", () => {
  const streams = ["A", "B"].map((panel) => replay.compile(panel, "policy"));
  let count = 0;
  for (let unit = 95000; unit <= 100000; unit += 1000)
    for (let cap = 96000; cap <= 105000; cap += 1000) {
      const { details } = replay.trial(streams, { unit, cap });
      for (const [id, trace] of Object.entries(details)) {
        const first = scenes[id[0]].find((x) => {
          const c = x.carts[id];
          return c.status === "ready" && c.total <= cap && c.total - c.shipping <= unit;
        });
        assert.equal(trace.found, first?.step ?? null);
        count += Number(!!first);
      }
    }
  assert.equal(count, 280);
});
test("Reject missing items, ambiguous IDs, currency, backorders and duplicate or extra fields", () => {
  const products = scenes.A[0].products;
  const raw = JSON.stringify(products);
  assert.deepEqual(B.parse(raw, [14, 11, 10, 13, 12]).ids, [10, 11, 12, 13, 14]);
  for (const value of [
    raw.replace('"sku":', '"sku":"OTHER","sku":'),
    raw.replace('"id":10', '"id":10.0'),
    raw.replace('"price":', '"pr\\u0069ce":"4","price":'),
    raw.replace('"A0"', '"a1"'),
    raw.replace('"KRW"', '"USD"'),
    raw.replace('"simple"', '"variable"'),
    raw.replace('"is_on_backorder":false', '"is_on_backorder":true'),
    raw.replace('"is_purchasable":true', '"is_purchasable":false'),
    raw.replace('"has_options":false', '"has_options":true'),
    raw.replace('"on_sale":', '"metadata":{},"on_sale":'),
    raw + " ",
    JSON.stringify(products.slice(1)),
  ]) {
    if (value === raw + " ") {
      assert.equal(B.parse(value).rows.length, 5);
      continue;
    }
    assert.throws(() => B.parse(value, [10, 11, 12, 13, 14]), value.slice(0, 125));
  }
});
test("Threshold at exactly the price is free. Rules bind all four endpoints.", () => {
  const frame = (fee) =>
    B.frame(
      {
        rows: [
          ["a", "88000"],
          ["b", "89000"],
          ["c", "100000"],
          ["d", null],
        ],
      },
      { ...B.rule(fee), step: 1, observedAt: 1, validUntil: 2 },
    );
  assert.deepEqual(frame("5000,6000,89000,100000").rows, [
    ["a", "88000", "93000", "94000"],
    ["b", "89000", "89000", "95000"],
    ["c", "100000", "100000", "100000"],
    ["d", null, null, null],
  ]);
  for (const bad of ["-1", "02", "1,1", "10,1,100,200", "0,1,3,2", "1,2,3,4,5", 42, "0,0,0,0\n"])
    assert.throws(() => frame(bad));
});
