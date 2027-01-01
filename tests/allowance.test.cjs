"use strict";
const { test } = require("node:test");
const a = require("node:assert/strict");
const A = require("../tools/allowance.cjs");
const { run } = require("../tools/allowance_agent.cjs");
const { sample } = require("../examples/allowance/demo.cjs");
const now = 1800000000;
const ext = (x) => x.reply.rows.at(-1).extensions["offerwatch-allowance"];
test("compare exact choices and all integer partial discounts exhaustively", () => {
  let n = 0;
  for (let unit = 1; unit <= 24; unit++)
    for (let through = -1; through <= unit; through++)
      for (const flat of [0, 1, 5, 29])
        for (let d = 0; d <= unit; d++) {
          const p = { unit, through, flat, shipping: through < 0 ? flat : 0 };
          const totals = Array.from(
            { length: d + 1 },
            (_, i) => unit - i + (i <= through ? 0 : flat),
          );
          a.equal(A.floor(p, "cap", d).total, Math.min(...totals));
          a.equal(
            A.floor(p, "optional", d).total,
            Math.min(totals[0], totals.at(-1)),
          );
          if (d > 0) a.equal(A.floor(p, "required", d).total, totals.at(-1));
          n++;
        }
  a.ok(n > 20000);
});
test("actual fixed amount is distinct from an upper bound", () => {
  const p = { unit: 52000, through: 2000, flat: 3000, shipping: 0 };
  a.deepEqual(A.floor(p, "cap", 4000), { total: 50000, discount: null });
  a.deepEqual(A.floor(p, "optional", 4000), { total: 51000, discount: 4000 });
  a.equal(A.floor(p, "required", 0), null);
  for (const change of [
    { flat: -1 },
    { through: 52001 },
    { shipping: 3000 },
    { through: -2 },
    { unit: "52000" },
  ])
    a.equal(A.floor({ ...p, ...change }, "cap", 4000), null);
});
test("a more expensive item wins after a private fixed discount", () => {
  const x = sample();
  a.deepEqual(A.next(x, now), {
    state: "verify",
    id: 31,
    minimum: 99000,
    discount: 10000,
  });
  x.reply.rows.reverse();
  a.equal(A.next(x, now).id, 31);
  a.equal(A.confirm(x, x.receipt, now).total, 99000);
  x.rule.budget = 98999;
  a.equal(A.next(x, now).state, "outside");
  a.equal(A.confirm(x, x.receipt, now), null);
});
test("do not rank on an expired or incomplete response or transfer authority", () => {
  const mutations = [
    (x) => (x.rule.authorized = false),
    (x) => (x.rule.end = now),
    (x) => (x.check = "a".repeat(32)),
    (x) => (x.reply.url += "x"),
    (x) => (x.reply.status = 301),
    (x) => x.reply.rows.pop(),
    (x) => (x.reply.rows[0] = x.reply.rows[1]),
    (x) => (ext(x).sku = "L-BASE"),
    (x) => (ext(x).id = 20),
    (x) => (ext(x).through = -1),
    (x) => (ext(x).read = now + 1),
    (x) => (ext(x).until = now),
    (x) => (ext(x).until = now + 61),
    (x) => (ext(x).profile = "bad"),
    (x) => (ext(x).check = "e".repeat(32)),
    (x) => (ext(x).unit = 110000),
    (x) => delete x.reply.rows[0].extensions,
    (x) => (x.rule.discount = 500000),
  ];
  for (const mutate of mutations) {
    const x = sample();
    mutate(x);
    a.equal(A.next(x, now).state, "hold", String(mutate));
    a.equal(A.confirm(x, x.receipt, now), null);
  }
});
test("confirmation is fresh, for this item and this discount", () => {
  const x = sample();
  for (const patch of [
    { id: 20 },
    { check: "e".repeat(32) },
    { checked: now + 1 },
    { checked: now - 1 },
  ])
    a.equal(A.confirm(x, { ...x.receipt, ...patch }, now), null);
  for (const patch of [
    { status: "coupon_rejected" },
    { sku: "L-BULK001" },
    { coupon_applied: false },
    { currency: "USD" },
    { total: 1 },
    { shipping: 1 },
    { tax: 1 },
    { discount: 9999 },
    { count: 2 },
  ]) {
    a.equal(
      A.confirm(
        x,
        { ...x.receipt, cart: { ...x.receipt.cart, ...patch } },
        now,
      ),
      null,
    );
  }
  a.equal(A.confirm(x, x.receipt, now + 6), null);
});
test("unknown coupon cannot certify a total above a lower attainable subtotal", () => {
  const x = sample();
  x.rule.mode = "cap";
  x.rule.budget = 108000;
  x.items.shift();
  x.reply.rows.shift();
  x.reply.url = A.plan(x.items, x.check);
  ext(x).through = 8000;
  x.receipt.cart.total = 105000;
  x.receipt.cart.shipping = 6000;
  ext(x).flat = 6000;
  a.equal(A.next(x, now).minimum, 101000);
  a.equal(A.confirm(x, x.receipt, now), null);
  x.receipt.cart.total = 101000;
  x.receipt.cart.shipping = 0;
  x.receipt.cart.discount = 8000;
  a.equal(A.confirm(x, x.receipt, now).total, 101000);
});
test("CLI always needs independent permission, never puts a discount or budget in the planned request", () => {
  const { receipt, reply, ...x } = sample();
  const plan = run(JSON.stringify(x), now);
  a.equal(plan.url, reply.url);
  for (const s of ["99000", "10000", "save10", "budget", "coupon", "04524"])
    a.ok(!plan.url.includes(s));
  a.equal(run(JSON.stringify({ ...x, reply }), now).state, "verify");
  a.equal(run(JSON.stringify({ ...x, reply, receipt }), now).state, "matched");
  x.rule.authorized = false;
  a.throws(() => run(JSON.stringify(x), now));
});
