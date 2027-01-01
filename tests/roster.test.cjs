"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const R = require("../tools/roster.cjs");
const { scenario } = require("../examples/roster/demo.cjs");
const t = 1800000000;
const invoke = (x) => R.run(JSON.stringify(x), t);
const publish = (input) => invoke({ action: "publish", input });
function fixture() {
  const { input, grant, receipt } = scenario(6, t);
  return { input, grant, receipt, roster: R.compile(input, t) };
}
test("public output carries the authorized campaign and approved products only", () => {
  for (let i = 1; i <= 12; i++) {
    const { input, grant, receipt } = scenario(i, t);
    const { roster } = publish(input);
    assert.deepEqual(roster.eligible, [i + 19]);
    assert.doesNotMatch(
      JSON.stringify(roster),
      /gla_|EXAMPLE-ONLY|coupon|budget|authorized|postal|mail|after|untilDate|contentLanguage/i,
    );
    const v = invoke({ action: "choose", grant, roster });
    assert.deepEqual(v, {
      state: "verify",
      id: i + 19,
      minimum: 89400 + i * 800,
    });
    assert.equal(
      invoke({ action: "confirm", grant, roster, receipt }).state,
      "matched",
    );
  }
});
test("all, excluded only, overlap, and no eligible products", () => {
  const { input, grant } = scenario(6, t);
  const {
    source,
    promo: { attributes: a },
  } = input.snapshot;
  source.include = [];
  a.productApplicability = "ALL_PRODUCTS";
  delete a.itemIdInclusion;
  assert.equal(publish(input).roster.eligible.length, 12);
  a.productApplicability = "SPECIFIC_PRODUCTS";
  assert.equal(publish(input).state, "hold");
  source.exclude = [25];
  a.itemIdExclusion = ["gla_25"];
  assert.equal(publish(input).roster.eligible.length, 11);
  source.include = [25];
  a.itemIdInclusion = ["gla_25"];
  assert.equal(R.choose(grant, publish(input).roster, t).state, "outside");
});
test("free shipping after discount and tied totals use stable numerical identity", () => {
  const { input, grant } = scenario(6, t);
  const {
    source,
    promo: { attributes: a },
  } = input.snapshot;
  source.include = [20, 25];
  a.itemIdInclusion = ["gla_20", "gla_25"];
  const rate = input.reply.rows[0].extensions["offerwatch-allowance"];
  rate.flat = 4000;
  rate.through = 9000;
  assert.equal(R.choose(grant, publish(input).roster, t).id, 20);
  rate.flat++;
  assert.equal(R.choose(grant, publish(input).roster, t).id, 25);
});
for (const [name, mutate] of Object.entries({
  consent: (x) => (x.permit.approved = false),
  altered: (x) => (x.permit.products[0].sku = "new"),
  hidden: (x) => (x.snapshot.outside = true),
  amount: (x) =>
    (x.snapshot.promo.attributes.moneyOffAmount.amountMicros = "11000000000"),
  price: (x) => (x.reply.rows[0].prices.price = "101000"),
  stock: (x) => (x.reply.rows[0].is_in_stock = false),
  origin: (x) => (x.permit.origin = "https://other.invalid"),
  campaign: (x) => (x.snapshot.promo.promotionId = "gla_17"),
  channel: (x) => x.snapshot.promo.redemptionChannel.push("LOCAL"),
  coupon: (x) => (x.snapshot.promo.attributes.genericRedemptionCode = "OTHER"),
  label: (x) => (x.permit.label = x.permit.code),
  product: (x) => (x.snapshot.offers["L-BULK006"].offerId = "gla_26"),
  association: (x) => (x.snapshot.source.include = [26]),
  reused: (x) => (x.snapshot.source.include = [25, 25]),
  missing: (x) => delete x.snapshot.promo.attributes.itemIdInclusion,
  private: (x) => x.snapshot.promo.attributes.itemIdInclusion.push("gla_300"),
  unsupported: (x) => (x.snapshot.support = false),
  country: (x) => (x.snapshot.country_supported = false),
  group: (x) => (x.snapshot.promo.attributes.itemGroupIdInclusion = ["cap"]),
  unknown: (x) => (x.snapshot.source.minimum = 100000),
  shipping: (x) => (x.snapshot.source.free = true),
  expired: (x) => (x.snapshot.source.expires = "2020-01-01T00:00:00Z"),
  dateMismatch: (x) =>
    (x.snapshot.promo.attributes.promotionEffectiveTimePeriod.startTime =
      "2020-02-30T00:00:00Z"),
  mixedClock: (x) => x.read++,
  stale: (x) => (x.read -= 60),
  future: (x) => x.reply.rows[0].extensions["offerwatch-allowance"].read++,
  limited: (x) => (x.snapshot.source.limited = true),
  spent: (x) => (x.snapshot.source.spent = true),
  unpublished: (x) => (x.snapshot.source.published = false),
  email: (x) => (x.snapshot.source.email = true),
  extra: (x) => (x.authorized = true),
})) {
  test("no disclosure on " + name, () => {
    const { input } = scenario(6, t);
    mutate(input);
    assert.deepEqual(publish(input), { state: "hold" });
  });
}
for (const [name, edit] of Object.entries({
  revoked: (g) => (g.authorized = false),
  replay: (g) => (g.after = 12),
  expired: (g) => (g.end = t),
  switched: (g) => (g.label = "NEW-LIGHTS"),
  misplaced: (g, o) => o.rows.reverse(),
  falseSku: (g, o) => (o.rows[6][1] = "fake"),
  extraField: (g, o) => (o.code = "X"),
  wrongTag: (g, o) => (o.check = "a".repeat(32)),
  unknown: (g, o) => delete o.eligible,
  missing: (g, o) => o.rows.pop(),
  repeated: (g, o) => (o.eligible = [25, 25]),
  invalid: (g, o) => (o.eligible = [3]),
  price: (g, o) => (o.rows[5][3] = 1),
  late: (g, o) => (o.until = t),
  long: (g, o) => (o.until = t + 61),
  future: (g, o) => (o.read = t + 1),
})) {
  test("reject invalid observation " + name, () => {
    const { grant, receipt, roster } = fixture();
    edit(grant, roster);
    for (const v of [
      R.choose(grant, roster, t),
      R.confirm(grant, roster, receipt, t),
    ])
      assert.deepEqual(v, { state: "hold" });
  });
}
test("confirmation needs the exact actual cart and nonexpired observation", () => {
  for (const update of [
    (r) => (r.label = "OLD"),
    (r) => r.id++,
    (r) => r.seq++,
    (r) => r.checked++,
    (r) => (r.cart.tax = 1),
    (r) => (r.cart.shipping = 1),
    (r) => r.cart.discount--,
    (r) => (r.cart.count = 2),
    (r) => (r.cart.coupon_applied = false),
    (r) => r.cart.total--,
    (r) => (r.cart.sku = "OTHER"),
    (r) => (r.cart.unknown = 1),
  ]) {
    const { grant, roster, receipt } = fixture();
    assert.equal(R.confirm(grant, roster, receipt, t + 4).state, "matched");
    assert.equal(R.confirm(grant, roster, receipt, t + 5).state, "hold");
    update(receipt);
    assert.deepEqual(R.confirm(grant, roster, receipt, t), { state: "hold" });
  }
});
test("strict parser rejects a duplicate even when escape-equivalent", () => {
  const { grant, roster } = fixture();
  const text = JSON.stringify({ grant, roster, action: "choose" });
  assert.equal(R.run(text, t).state, "verify");
  assert.equal(
    R.run(text.replace('"amount":', '"amou\\u006et":10000,"amount":'), t).state,
    "hold",
  );
  assert.equal(
    R.run(text.replace('"action":', '"extra":1,"action":'), t).state,
    "hold",
  );
  assert.equal(R.run('{"action":"choose"}'.padEnd(2000001), t).state, "hold");
});
