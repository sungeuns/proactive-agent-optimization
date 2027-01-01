"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const R = require("../tools/recheck_rank.cjs");
const { fixture } = require("../examples/recheck/demo.cjs");
const t = 1800000000,
  now = t + 1;
const cover = (x, i = 0) => x.reply.rows[i].extensions["offerwatch-coverage"];
function stable() {
  const data = fixture(t);
  cover(data.next).applies = false;
  return data;
}
test("reopened competitor is cheaper despite unchanged old winner", () => {
  const { first, receipt, next, updated } = fixture(t);
  assert.equal(R.confirm(first, receipt, t).total, 99000);
  assert.equal(R.recheck(first, receipt, next, now).id, 25);
  assert.deepEqual(R.confirm(next, updated, now), {
    state: "matched",
    id: 25,
    sku: "L-BULK006",
    total: 94200,
  });
  assert.equal(R.confirm(next, receipt, now).state, "hold");
  next.reply.rows.reverse();
  assert.equal(R.choose(next, now).id, 25);
  assert.doesNotMatch(
    next.reply.url,
    /99000|LAB-LIGHTS|save10|budget|coupon_id/i,
  );
});
test("all explicitly excluded or out of stock differs from missing", () => {
  const { next } = stable();
  next.reply.rows[1].is_in_stock = false;
  assert.equal(R.choose(next, now).state, "outside");
  cover(next, 1).applies = false;
  assert.equal(R.choose(next, now).state, "outside");
  delete next.reply.rows[0].extensions["offerwatch-coverage"];
  assert.equal(R.choose(next, now).state, "hold");
});
test("reuse requires old evidence and a matching complete new read", () => {
  const { first, receipt, next } = stable();
  const before = structuredClone(receipt);
  assert.deepEqual(R.recheck(first, receipt, next, now), {
    id: 31,
    state: "reused",
    total: 99000,
    sku: "L-BULK012",
    checked: t,
  });
  assert.deepEqual(before, receipt);
  assert.equal(R.recheck(first, receipt, next, t + 6).state, "verify");
  assert.equal(R.recheck(first, null, next, now).state, "verify");
  assert.equal(R.recheck(first, receipt, first, now).state, "hold");
  next.rule.authorized = false;
  assert.equal(R.recheck(first, receipt, next, now).state, "hold");
});
test("same SKU at a different price or shipping split needs a new cart", () => {
  const { first, receipt, next } = stable();
  const r = next.reply.rows[1],
    rate = r.extensions["offerwatch-allowance"];
  r.prices.price = "108000";
  rate.unit = 108000;
  assert.equal(R.recheck(first, receipt, next, now).state, "verify");
  Object.assign(rate, { flat: 1000, through: 0 });
  const decision = R.recheck(first, receipt, next, now);
  assert.equal(decision.minimum, 99000);
  assert.equal(decision.state, "verify");
});
test("independent second boundaries must both be valid", () => {
  const { next, updated } = fixture(t);
  cover(next).read++;
  cover(next).until++;
  assert.equal(R.choose(next, now).state, "hold");
  assert.equal(R.choose(next, now + 1).state, "verify");
  assert.equal(R.confirm(next, updated, now + 1).state, "hold");
  updated.checked++;
  assert.equal(R.confirm(next, updated, now + 1).state, "matched");
  assert.equal(R.confirm(next, updated, now + 60).state, "hold");
});
for (const [key, value] of Object.entries({
  check: "b".repeat(32),
  label: "OTHER",
  sku: "L-BULK001",
  id: 31,
  read: now - 2,
  until: now,
  applies: 1,
  profile: "v2",
  amount: 5000,
  code: "hidden",
})) {
  test(
    "invalid eligibility " + key + " poisons even an excluded competitor",
    () => {
      const { next } = stable();
      cover(next)[key] = value;
      assert.deepEqual(R.choose(next, now), { state: "hold" });
    },
  );
}
for (const [name, mutate] of Object.entries({
  revoke: (x) => (x.rule.authorized = false),
  expired: (x) => (x.rule.end = now),
  optional: (x) => (x.rule.mode = "optional"),
  redirected: (x) => (x.reply.url += "#changed"),
  missing: (x) => x.reply.rows.pop(),
  duplicate: (x) => (x.reply.rows[1] = x.reply.rows[0]),
  stale: (x) => (cover(x).until = now),
  price: (x) => (x.reply.rows[1].prices.price = "110000"),
  mismatch: (x) => (x.reply.rows[1].sku = "L-BULK001"),
  incomplete: (x) => delete cover(x).applies,
  wrongHost: (x) => (x.items[1].origin = "https://other.invalid"),
})) {
  test("stop on " + name, () => {
    const { first, receipt, next, updated } = fixture(t);
    mutate(next);
    assert.equal(R.recheck(first, receipt, next, now).state, "hold");
    assert.equal(R.confirm(next, updated, now).state, "hold");
  });
}
test("wrong receipt never promotes another item", () => {
  for (const k of [
    "qty",
    "tax",
    "amount",
    "sku",
    "tag",
    "coupon",
    "age",
    "time",
    "label",
    "currency",
    "rejection",
    "fee",
  ]) {
    const { next, updated } = fixture(t);
    const c = updated.cart;
    ({
      qty: () => (c.count = 2),
      tax: () => (c.tax = 1),
      amount: () => c.total++,
      sku: () => (c.sku = "other"),
      tag: () => (updated.check = "c".repeat(32)),
      coupon: () => (c.coupon_applied = false),
      age: () => (updated.checked = t - 6),
      time: () => updated.checked++,
      label: () => (updated.label = "OTHER"),
      currency: () => (c.currency = "EUR"),
      rejection: () => (c.status = "coupon_rejected"),
      fee: () => c.shipping++,
    })[k]();
    assert.deepEqual(R.confirm(next, updated, now), { state: "hold" }, k);
  }
});
