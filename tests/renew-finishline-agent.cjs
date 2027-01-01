"use strict";
const assert = require("node:assert/strict");
const api = require("../tools/offerwatch_renew_finishline.js");
function plan() {
  return {
    shop: "Watch",
    zone: "04524",
    checks: {
      status: "check",
      items: ["C", "A", "B"].map((sku, i) => ({
        sku,
        revision: 3,
        total: 100000,
        until: [4700, 4300, 4600][i],
      })),
    },
  };
}
async function harness(edit, alter = () => {}) {
  const control = {
    calls: [],
    now: 2000,
    revoke: new Set(),
    draw: [],
    allowed: true,
  };
  const p = plan();
  alter(p);
  const outcome = await api.run(p, {
    now: () => control.now,
    allowed: (r) => !control.revoke.has(r.sku) && control.allowed,
    async cart(q, t) {
      assert.deepEqual(Object.keys(q).sort(), [
        "quantity",
        "revision",
        "shop",
        "sku",
        "zone",
      ]);
      assert.equal(t, p.checks.items.find((s) => s.sku === q.sku).until - 1000);
      control.calls.push(q.sku);
      const c = { ...q, currency: "KRW", total: 100000, status: 201 };
      await edit(c, control);
      return c;
    },
    show: (r) => {
      control.draw.push(r.sku);
      return true;
    },
  });
  return { ...control, outcome };
}
async function run() {
  assert.deepEqual((await harness(() => {})).draw, ["A", "B", "C"]);
  assert.deepEqual(
    (
      await harness((c, x) => {
        x.now = 3300;
      })
    ).draw,
    ["B", "C"],
  );
  assert.deepEqual(
    (
      await harness((c, x) => {
        x.now = 1000;
      })
    ).draw,
    [],
  );
  assert.deepEqual(
    (
      await harness((c, x) => {
        x.revoke.add("B");
      })
    ).draw,
    ["A", "C"],
  );
  assert.deepEqual(
    (
      await harness(
        (c, x) => {
          if (c.sku === "C") x.revoke.add("A");
        },
        (p) => (p.wait = true),
      )
    ).draw,
    ["B", "C"],
  );
  assert.deepEqual(
    (
      await harness((c, x) => {
        x.allowed = Promise.resolve(true);
      })
    ).draw,
    [],
  );
  assert.deepEqual(
    (
      await harness((c) => {
        if (c.sku === "A") throw Error();
      })
    ).draw,
    ["B", "C"],
  );
  for (const d of [
    { sku: "Z" },
    { total: 100001 },
    { total: 99000 },
    { currency: "USD" },
    { status: 400 },
    { revision: 2 },
    { zone: "63122" },
    { shop: "Other" },
    { quantity: 2 },
  ]) {
    assert.deepEqual((await harness((c) => Object.assign(c, d))).draw, []);
  }
  for (const alter of [
    (p) => (p.parallel = 3),
    (p) => (p.zone = "4524"),
    (p) => (p.checks.status = "empty"),
    (p) => (p.checks.items[1].sku = "b"),
    (p) => (p.checks.items[0].total = 0),
    (p) => (p.checks.items[0].until = Infinity),
  ]) {
    await assert.rejects(
      harness(() => {}, alter),
      /hold/,
    );
  }
  assert.equal(api.continuous([50, 100, 175, 300, 400], 500), 125);
  assert.equal(api.continuous([50, 100, 175, 300, 400], 175), 50);
  assert.throws(() => api.continuous([50, 30], 100));
  console.log(
    "FinishLine · deadline, consent, stale scope, clock, independent failure and output checks passed",
  );
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
