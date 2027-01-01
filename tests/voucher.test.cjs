"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { quote, audit, risk } = require("../tools/voucher.js");
const { start } = require("../tools/twin_agent.cjs");
const defaults = {
  currency: "KRW",
  threshold: "100000",
  fee: "3000",
  price: "101000",
  amount: "2000",
  ceiling: "100000",
};
test("a smaller coupon can be better, with two separate attainable regions", () => {
  assert.deepEqual(quote(defaults), {
    plain: "101000",
    before: "99000",
    after: "102000",
    loss: true,
    afterHit: false,
    beforeHit: true,
    smallest: "1000",
    extra: "2000",
    lower: "1000",
  });
  assert.equal(quote({ ...defaults, amount: "1001" }).after, "102999");
  assert.equal(quote({ ...defaults, amount: "1000" }).afterHit, true);
  assert.equal(quote({ ...defaults, amount: "3999" }).afterHit, false);
  assert.equal(quote({ ...defaults, amount: "4000" }).afterHit, true);
  assert.equal(quote({ ...defaults, ceiling: "99999" }).smallest, "4001");
});
test("independent linear search over all positive coupon and delivery threshold edits", () => {
  let cases = 0;
  for (let p = 1; p <= 10; p++)
    for (let d = 1; d <= p; d++)
      for (let t = 1; t <= 11; t++)
        for (let f = 0; f <= 6; f++)
          for (let cap = 1; cap <= 11; cap++) {
            const args = {
              currency: "KRW",
              price: String(p),
              amount: String(d),
              fee: String(f),
              threshold: String(t),
              ceiling: String(cap),
            };
            const total = (discount, min) => p - discount + (p - discount < min ? f : 0);
            const hit = (discount, min) =>
              total(discount, min) <= cap && total(discount, min) < total(0, min);
            const first = (initial, last, valid) => {
              for (let i = initial; i <= last; i++) if (valid(i)) return String(i);
              return null;
            };
            const actual = quote(args);
            assert.equal(
              actual.smallest,
              first(1, p, (x) => hit(x, t)),
            );
            assert.equal(
              actual.extra,
              first(0, p - d, (x) => hit(x + d, t)),
            );
            assert.equal(
              actual.lower,
              first(0, t - 1, (x) => hit(d, t - x)),
            );
            assert.equal(risk(args), total(d, t) > total(0, t));
            cases++;
          }
  assert.equal(cases, 46585);
});
test("no float rounding and no silent scaling, normalization or formula parsing", () => {
  const args = {
    ...defaults,
    currency: "MYR",
    price: "999999999999999.98",
    threshold: "999999999999999.98",
    amount: "0.01",
    fee: "0.02",
    ceiling: "999999999999999.99",
  };
  assert.equal(quote(args).after, "999999999999999.99");
  assert.equal(quote(args).smallest, "0.03");
  for (const bad of [
    0,
    null,
    ["1"],
    "",
    true,
    "+1",
    "1,000",
    "1.001",
    "1.1",
    "=3",
    "1e2",
    "9999999999999999",
    " 1",
    "-0",
  ]) {
    for (const k of ["price", "fee", "amount", "threshold", "ceiling"])
      assert.throws(() => quote({ ...defaults, [k]: bad }));
  }
  for (const k of ["price", "amount", "threshold", "ceiling"])
    assert.throws(() => quote({ ...defaults, [k]: "0" }));
  assert.throws(() => quote({ ...defaults, currency: "XXX" }));
  assert.equal(risk({ ...defaults, price: "1500" }), null);
  assert.throws(() => quote({ ...defaults, price: "1500" }));
});
const csv = (prices) =>
  "Title,URL handle,Published on online store,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity,Continue selling when out of stock,Requires shipping\n" +
  prices
    .map((p, i) =>
      [
        "Product",
        "p" + i,
        "TRUE",
        "Active",
        "SKU-" + i,
        "Color",
        "White",
        p,
        "",
        "shopify",
        "3",
        "DENY",
        "TRUE",
      ].join(","),
    )
    .join("\n");
test("cascading risk, delivery exposure, empty and impossible thresholds", () => {
  const opts = { ...defaults, confirmed: true, threshold: "10", fee: "4", amount: "3" };
  assert.throws(() => audit(csv([10, 7]), { ...opts, confirmed: false }));
  const r = audit(csv([11, 9, 7, 4, 9, 2]), opts);
  assert.deepEqual(
    [r.checked, r.skipped, r.loss, r.shiftedLoss, r.safeThreshold, r.newFree],
    [5, 1, 1, 3, "1", 5],
  );
  assert.equal(r.reasons.amount, 1);
  assert.equal(audit(csv([11, 9, 7, 4, 3]), opts).safeThreshold, null);
  assert.equal(audit(csv([1]), opts).newFree, null);
  assert.equal(audit(csv([10, 9]), { ...opts, fee: "3" }).safeThreshold, "10");
  assert.equal(audit(csv([10]), { ...opts, threshold: "3" }).shiftedLoss, null);
  const demo = fs.readFileSync(path.join(__dirname, "../examples/twin/after.csv"), "utf8");
  assert.equal(audit(demo, { ...defaults, confirmed: true }).checked, 8);
});
test("all 255 nonempty catalog subsets agree with direct threshold search", () => {
  for (let mask = 1; mask < 256; mask++) {
    const p = Array.from({ length: 8 }, (_, i) => i + 2).filter((_, i) => (mask >> i) & 1);
    const guard = audit(csv(p), {
      ...defaults,
      confirmed: true,
      threshold: "7",
      fee: "3",
      amount: "2",
    });
    const safe = [7, 6, 5, 4, 3, 2, 1].find((t) =>
      p.every((x) => x - 2 + (x - 2 < t ? 3 : 0) <= x + (x < t ? 3 : 0)),
    );
    assert.equal(guard.safeThreshold, safe ? String(safe) : null);
    assert.equal(guard.newFree, safe ? p.filter((x) => x - 2 >= safe && x - 2 < 7).length : null);
  }
});
const scope = { store: "demo", currency: "KRW", country: "KR" };
const baseline = csv([101000, 100000]);
const cfg = {
  ...scope,
  baseline,
  registeredAt: 0,
  expiresAt: 60,
  approved: [1],
  maxAge: 12,
  budget: { ceiling: "100000" },
  coupon: true,
};
const snap = (t, delta = {}) => ({
  ...scope,
  observedAt: t,
  now: t,
  current: baseline,
  limit: 1,
  voucher: {
    ...scope,
    observedAt: t,
    confirmed: true,
    basis: "after",
    start: 10,
    end: 18,
    threshold: "100000",
    amount: "1000",
    fee: "3000",
    ...delta,
  },
});
const pair = {
  ...scope,
  before: 1,
  quantity: 1,
  available: true,
  applied: true,
  price: "101000",
  discount: "1000",
  plainExtra: "0",
  plainTotal: "101000",
  extra: "0",
  total: "100000",
  observedAt: 11,
};
test("same sticker after restore, narrower coupon, exact pair only", () => {
  const session = start(cfg);
  assert.deepEqual(session.plan(snap(8)), []);
  assert.deepEqual(session.plan(snap(10, { amount: "2000" })), []);
  const saved = session.checkpoint();
  assert.ok(!JSON.stringify(saved).includes("SKU"));
  assert.throws(() => start({ ...cfg, coupon: false }, saved));
  const watcher = start(cfg, saved);
  const [task] = watcher.plan(snap(11));
  assert.equal(task.kind, "coupon");
  assert.equal(task.checkBefore, 18);
  assert.equal(watcher.accepts(task, pair, 11), true);
  for (const [k, value] of Object.entries({
    country: "JP",
    currency: "USD",
    store: "other",
    observedAt: 10,
    before: 2,
    available: false,
    applied: false,
    quantity: 2,
    price: "100000",
    discount: "2000",
    extra: "1",
    total: "99999",
    plainExtra: "2",
    plainTotal: "101001",
  })) {
    assert.equal(watcher.accepts(task, { ...pair, [k]: value }, 11), false, k);
  }
  assert.equal(watcher.accepts({ ...task }, pair, 11), false);
  assert.equal(watcher.accepts(task, pair, 18), false);
  assert.deepEqual(watcher.plan(snap(18)), []);
});
test("early stop, same-second withdrawal, malformed new edit and replay, consent removal", () => {
  for (const op of ["same", "withdraw", "stop", "remove", "invalid"]) {
    const w = start(cfg),
      [task] = w.plan(snap(10));
    if (op === "stop") w.stop();
    if (op === "remove") w.remove(1);
    if (op === "same" || op === "withdraw")
      assert.deepEqual(w.plan({ ...snap(op === "same" ? 10 : 12), voucher: undefined, now: 12 }), []);
    if (op === "invalid") {
      assert.throws(() => w.plan(snap(12, { confirmed: false })));
      assert.equal(w.checkpoint().last, 12);
      assert.deepEqual(w.plan({ ...snap(11), now: 13 }), []);
    }
    assert.equal(w.accepts(task, pair, 13), false);
  }
});
test("no reuse for a different option, explicit sales, physical state, market, or unsupported coupon", () => {
  for (const change of [
    { approved: [3] },
    { country: undefined },
    { budget: undefined },
    { coupon: 1 },
    { budget: { ceiling: "100000", minFee: "1" } },
    { priority: "guarded", nextIn: 100 },
  ]) {
    assert.throws(() => start({ ...cfg, ...change }));
  }
  for (const delta of [
    { country: "JP" },
    { store: "wrong" },
    { currency: "USD" },
    { observedAt: 9 },
    { confirmed: 1 },
    { start: 18 },
    { basis: "either" },
    { code: "private" },
    { fee: "1.1" },
    { amount: "0" },
    { threshold: "0" },
  ])
    assert.throws(() => start(cfg).plan(snap(10, delta)));
  for (const current of [
    csv([100000, 100000]),
    baseline.replace("SKU-0", "SKU-2"),
    baseline.replace(",White,", ",Red,"),
    baseline.replace(",DENY,TRUE", ",DENY,FALSE"),
    baseline.replace("101000,,", "101000,150000,"),
    baseline.replace("shopify,3", "shopify,0"),
  ]) {
    assert.deepEqual(start(cfg).plan({ ...snap(10), current }), []);
  }
  assert.throws(() => start({ ...cfg, coupon: false }).plan(snap(10)));
  assert.throws(() => start(cfg).plan({ ...snap(10), fees: {} }));
  assert.equal(start(cfg).plan(snap(10, { amount: "2000", basis: "before" }))[0].expected, "99000");
});
