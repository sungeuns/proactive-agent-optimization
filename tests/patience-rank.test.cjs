"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const r = require("../optional/patience_rank.cjs");
const c = require("../optional/patience_capacity.cjs");
const { start } = require("../tools/twin_agent.cjs");
const { rule } = require("../tools/patience.js");
const shop = r.data(),
  scope = { store: "test", currency: "KRW" };
const baseline = r.products(shop.baseline, "api", false);
const config = {
  ...scope,
  baseline,
  registeredAt: 0,
  expiresAt: 1000,
  maxAge: 20,
  approved: [1, 2, 3],
  priority: "unseen",
  budget: { ceiling: "100000" },
};
const snap = (time, fees) => ({
  ...scope,
  observedAt: time,
  now: time,
  current: r.products(shop.cases.free, "html", true),
  limit: 1,
  fees,
});
const fee = (time, minFee) => ({
  ...scope,
  observedAt: time,
  confirmed: true,
  rows: [{ before: 1, price: "99500", minFee }],
});

test("plain Woo sale and regular prices are read independently from the public API", () => {
  assert.deepEqual(r.html(shop.baseline.html[0], false), ["RANK-A", 125000]);
  const snippet = shop.cases.price_a.html[0];
  assert.deepEqual(r.html(snippet, true), ["RANK-A", 99500]);
  for (const [a, b] of [
    ["99,500", "99,50"],
    ["&#8361;", "USD"],
    ["<ins", "<del"],
    ["125,000", "110,000"],
    ["RANK-A", "A"],
  ])
    assert.throws(() => r.html(snippet.replace(a, b), true));
  assert.throws(() => r.html(snippet + snippet, true));
  assert.throws(() => r.html(snippet, false));
});
test("an API price change breaks the HTML pairing", () => {
  const item = structuredClone(shop.cases.cent);
  item.api[0][2] += 1;
  assert.notEqual(r.products(item, "html", true), r.products(item, "api", true));
});
test("the live fee lasts only for this observation including after checkpoint", () => {
  const s = start(config);
  assert.equal(s.plan(snap(5, fee(5, "2500")))[0].before, 2);
  const saved = JSON.parse(JSON.stringify(s.checkpoint()));
  assert.deepEqual(saved.previous, [2, 3]);
  assert.ok(!JSON.stringify(saved).includes("2500"));
  for (const costs of [undefined, fee(10, "0"), fee(10, "500")]) {
    const restarted = start(config, saved);
    assert.equal(restarted.plan(snap(10, costs))[0].before, 1);
  }
  assert.equal(s.plan(snap(10, fee(10, "501")))[0].before, 3);
});
test("stale, unapproved, unconfirmed and cross-shop costs fail before advancing", () => {
  const base = fee(5, "2500"),
    row = base.rows[0];
  for (const edit of [
    { observedAt: 4 },
    { store: "x" },
    { currency: "USD" },
    { confirmed: false },
    { rows: [row, row] },
    { rows: [{ ...row, before: 4 }] },
    { rows: [{ ...row, minFee: "-1" }] },
    { rows: [{ ...row, minFee: 4 }] },
    { rows: [{ ...row, minFee: "2.50" }] },
  ]) {
    const s = start(config);
    assert.throws(() => s.plan(snap(5, { ...base, ...edit })));
    assert.equal(s.checkpoint().last, 0);
    assert.equal(s.plan(snap(5))[0].before, 1);
  }
  const s = start({ ...config, budget: undefined });
  assert.throws(() => s.plan(snap(5, base)));
});
test("fee from another price is ignored, dual lower bounds never stack, excessive fees are allowed", () => {
  const other = fee(5, "2500");
  other.rows[0].price = "99000";
  assert.equal(start(config).plan(snap(5, other))[0].before, 1);
  const cap = rule("MYR", { ceiling: "50.00", minFee: "2" });
  assert.equal(cap.permitsAt("48.00", "2"), true);
  assert.equal(cap.permitsAt("48.01", "0"), false);
  assert.equal(cap.permitsAt("1.00", "50.00"), false);
  assert.equal(cap.permitsAt("48.00", "2.01"), false);
});
test("costs do not become permission to deliver a changed total or item", () => {
  const s = start(config);
  const [task] = s.plan(snap(5, fee(5, "0")));
  const q = {
    ...scope,
    observedAt: 6,
    quantity: 1,
    before: 1,
    price: "99500",
    available: true,
    extra: "501",
    total: "100001",
  };
  assert.equal(s.accepts(task, q, 6), false);
  assert.equal(s.accepts(task, { ...q, extra: "500", total: "100000", before: 2 }, 6), false);
  assert.equal(s.accepts(task, { ...q, extra: "500", total: "100000" }, 6), true);
  s.remove(1);
  assert.throws(() => s.plan(snap(7, fee(7, "0"))));
});
test("paired paths use the same receipts, including failed carts and unsupported cases", () => {
  const x = r.report();
  assert.equal(x.primary.drop.confirmed, 24);
  assert.equal(x.primary.price.confirmed, 36);
  assert.equal(x.primary.refresh.confirmed, 56);
  assert.equal(x.primary.refresh.opportunities, 60);
  assert.equal(x.primary.initial.confirmed, 44);
  assert.equal(x.changed.refresh.confirmed, 12);
  assert.equal(x.changed.initial.confirmed, 0);
  assert.equal(x.responseBytes.refresh.combined, 442700);
  assert.ok(x.responseBytes.refresh.combined > x.responseBytes.drop.combined);
  assert.equal(x.byCondition.no_rate.refresh.unavailable, 2);
  assert.equal(x.byCondition.none.refresh.attempts, 0);
  assert.equal(x.byCondition.island.refresh.confirmed, 0);
});
test("paired analysis preserves different missed requests at equal totals", () => {
  const rows = [1, 2, 3].map(() => ({ start: 0, end: 1, strict: true, loose: true }));
  const a = { found: [0, -1, 0], checks: 3 },
    b = { found: [-1, 0, 0], checks: 2 };
  assert.deepEqual(c.score(rows, a), { within: 2, one: 2, any: 2, checks: 3 });
  assert.deepEqual(c.paired(rows, a, b).one, { both: 1, gained: 1, lost: 1 });
  assert.deepEqual(c.combine([{ x: { a: 1 } }, { x: { a: 2 } }]), { x: { a: 3 } });
});
