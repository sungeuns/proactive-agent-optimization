"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../tools/lantern.cjs");
const { fixture } = require("../examples/lantern/demo.cjs");
const now = 1800000000;
const finish = (v, t = now) =>
  L.confirm(v.grant, v.first, v.receipt, v.last, t);
const pick = (v, t = now) => L.choose(v.grant, v.first, t);
const need = (v) => L.needsRead(v.grant, v.first, v.receipt, now);
test("public GET reveals no watched product IDs, grant or identity", () => {
  const { grant, first } = fixture();
  assert.equal(
    first.url,
    "https://offerwatch.invalid/wp-json/offerwatch-lantern/v1/current?offerwatch_check=" +
      "a".repeat(32),
  );
  for (const origin of [
    "file:///tmp",
    "https://shop.invalid/name",
    "http://shop.invalid",
    "https://shop.invalid?",
    "https://host@shop.invalid",
    "https://127.0.0.1",
    "https://shop.invalid:1000",
  ]) {
    assert.equal(L.plan(origin, first.check), null);
  }
  assert.equal(L.plan(grant.items[0].origin, grant.watch + "a"), null);
});
test("product scope, private check and final snapshot all matter", () => {
  for (const s of ["cap", "plus", "person", "unset"]) {
    const v = fixture(s);
    const best = s === "plus" ? 99000 : 94200;
    assert.equal(pick(v).minimum, best);
    assert.equal(need(v), true);
    assert.equal(finish(v).total, best);
    assert.deepEqual(
      L.run(JSON.stringify({ action: "confirm", ...v }), now),
      finish(v),
    );
  }
});
test("never let another watch benefit from a private receipt", () => {
  const a = fixture(),
    b = fixture();
  b.grant.watch = "9".repeat(32);
  assert.equal(pick(a).id, pick(b).id);
  assert.equal(need(b), false);
  assert.equal(finish(b).state, "hold");
});
test("anonymous shopper cannot use an earlier customer check", () => {
  const v = fixture("anonymous");
  v.receipt.proof = true;
  assert.equal(pick(v).state, "hold");
  assert.equal(need(v), false);
  assert.equal(finish(v).state, "hold");
});
test("same response, distinct approved subsets and grant limits", () => {
  let count = 0;
  for (let i = 0; i < 4096; i++) {
    const v = fixture("cap");
    v.grant.items = v.grant.items.filter((_, j) => i & (1 << j));
    const d = pick(v);
    if (i === 0) {
      assert.equal(d.state, "hold");
      continue;
    }
    const winner = i & 32 ? 25 : i & 2048 ? 31 : null;
    assert.equal(d.state, winner ? "verify" : "outside");
    if (winner) assert.equal(d.id, winner);
    ++count;
  }
  assert.equal(count, 4095);
});
for (const [name, edit] of Object.entries({
  revoke: (v) => (v.grant.authorized = false),
  customer: (v) => (v.grant.customer = false),
  expired: (v) => (v.grant.end = now),
  extra: (v) => (v.grant.origin = "https://other.invalid"),
  different: (v) => (v.first.body.label = "DIFFERENT"),
  deadline: (v) => (v.first.body.until = now),
  earlier: (v) => (v.first.body.read = now - 30),
  future: (v) => (v.first.body.read = now + 1),
  partial: (v) => v.first.body.rows.pop(),
  alias: (v) => (v.first.body.rows[4][1] = v.first.body.rows[5][1]),
  leaked: (v) => (v.first.body.usage = 1),
  altered: (v) => (v.first.body.rows[5][2] = "/product/swap/"),
  unexpected: (v) => v.first.body.targets.push(15),
  duplicate: (v) => v.first.body.targets.push(25),
  wrongURL: (v) => (v.first.url += "&id=25"),
  auth: (v) => (v.first.status = 403),
  replay: (v) => (v.first.body.check = "b".repeat(32)),
  badFee: (v) => (v.first.body.rows[5][4] = -1),
  foreign: (v) => (v.grant.items[0].origin = "https://other.invalid"),
})) {
  test("reject before cart on " + name, () => {
    const x = fixture();
    edit(x);
    assert.equal(pick(x).state, "hold");
    assert.equal(need(x), false);
    assert.equal(finish(x).state, "hold");
  });
}
for (const [name, edit] of Object.entries({
  noProof: (r) => (r.proof = null),
  failed: (r) => (r.proof = false),
  wrongType: (r) => (r.proof = "true"),
  replay: (r) => (r.watch = "0".repeat(32)),
  unrelated: (r) => (r.check = "b".repeat(32)),
  old: (r) => (r.checked -= 6),
  future: (r) => r.checked++,
  wrongId: (r) => r.id++,
  wrongLabel: (r) => (r.label = "NEW"),
  sku: (r) => (r.cart.sku = "OTHER"),
  wrongCoupon: (r) => r.cart.discount--,
  currency: (r) => (r.cart.currency = "EUR"),
  fake: (r) => (r.cart.coupon_applied = false),
  wrongFee: (r) => r.cart.shipping++,
  tax: (r) => (r.cart.tax = 100),
  quantity: (r) => (r.cart.count = 2),
  personal: (r) => (r.cart.billing = "invalid"),
  rejected: (r) => (r.cart.status = "coupon_rejected"),
  price: (r) => r.cart.total++,
})) {
  test("stop before second read on receipt " + name, () => {
    const x = fixture();
    edit(x.receipt);
    assert.equal(need(x), false);
    assert.equal(finish(x).state, "hold");
  });
}
test("recheck after quote must still support the same claim", () => {
  for (const change of [
    (x) => (x.last = x.first),
    (x) => x.last.body.rows[2][3]++,
    (x) => (x.last.body.targets = [31]),
    (x) => (x.last.body.review = "cart"),
    (x) => (x.last.status = 404),
    (x) => (x.last.body.check = x.first.check),
  ]) {
    const x = fixture();
    change(x);
    assert.equal(need(x), true);
    assert.equal(finish(x).state, "hold");
  }
  for (const stage of ["spent", "reopen"])
    assert.equal(finish(fixture(stage)).state, "hold");
});
test("match expires before display and duplicate input keys fail", () => {
  const v = fixture();
  assert.equal(finish(v, now + 4).state, "matched");
  assert.equal(finish(v, now + 5).state, "hold");
  const doc = JSON.stringify({ action: "confirm", ...v });
  assert.equal(
    L.run(
      doc.replace('"authorized":true', '"authorized":false,"authorized":true'),
      now,
    ).state,
    "hold",
  );
});
const retry = require("../tools/lantern_retry.cjs");
test("one optional additional cart only on a different, fully known target", () => {
  const v = { ...fixture("reopen"), permission: true, spent: 1 };
  assert.deepEqual(retry.next(v, now), {
    state: "verify",
    id: 25,
    minimum: 94200,
    review: "cart",
  });
  for (const data of [
    { permission: false },
    { permission: 1 },
    { spent: 0 },
    { spent: 2 },
    { last: v.first },
    { ...fixture("spent") },
  ])
    assert.equal(retry.next({ ...v, ...data }, now).state, "hold");
  const n = fixture("person");
  n.last.body.targets = [31];
  assert.equal(retry.next({ ...v, ...n }, now).state, "hold");
  const stale = fixture("cap");
  stale.last.body.rows[0][3]++;
  assert.equal(retry.next({ ...v, ...stale }, now).state, "hold");
  assert.equal(retry.next({ ...v, ...fixture("cap") }, now).state, "matched");
  v.grant.authorized = false;
  assert.equal(retry.next(v, now).state, "hold");
});
const { build } = require("../tools/lantern_setup.cjs");
test("single ZIP configuration contains the explicit whitelist and no shopper fields", () => {
  const { grant } = fixture();
  const data = {
    approved: true,
    label: grant.label,
    amount: grant.discount,
    couponId: 16,
    until: now + 600,
    items: grant.items,
  };
  const source = build(JSON.stringify(data), now);
  assert.match(source, /25 => 'L-BULK006'/);
  assert.match(source, /'until' => 1800000600/);
  assert.equal(source.match(/L-BULK/g).length, 12);
  assert.doesNotMatch(source, /budget|https:|90000|customer|watch_id|email/i);
  for (const change of [
    { approved: false },
    { label: "a'\n" },
    { amount: 0 },
    { couponId: 25 },
    { code: "EXAMPLE" },
    { until: now },
    { until: now + 86401 },
    { items: [] },
    { items: [{ ...data.items[0], sku: "';" }] },
  ]) {
    assert.throws(() => build(JSON.stringify({ ...data, ...change }), now));
  }
});
