"use strict";
// Synthetic merchant and independent host. Only the public roster crosses
// the merchant boundary. The fixed tag makes tests deterministic, never reuse it.
const A = require("../../tools/allowance.cjs");
const R = require("../../tools/roster.cjs");
const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
function scenario(position = 6, now = 1800000000, check = "b".repeat(32)) {
  assert.ok(Number.isInteger(position) && position >= 1 && position <= 12);
  const origin = "https://offerwatch.invalid",
    root = origin + "/wp-json/",
    label = "LAB-LIGHTS",
    amount = 10000,
    seq = 12,
    code = "EXAMPLE-ONLY",
    promotionId = "gla_16";
  const items = Array.from({ length: 12 }, (_, i) => {
    const n = String(i + 1).padStart(3, "0");
    return {
      origin,
      root,
      url: origin + "/product/light-" + n + "/",
      id: 20 + i,
      sku: "L-BULK" + n,
    };
  });
  const rows = items.map(({ id, sku, url }, i) => {
    const unit = 100200 + i * 800;
    return {
      id,
      sku,
      permalink: url,
      type: "simple",
      is_in_stock: true,
      is_purchasable: true,
      is_on_backorder: false,
      prices: {
        currency_code: "KRW",
        currency_minor_unit: 0,
        price_range: null,
        price: String(unit),
      },
      extensions: {
        "offerwatch-allowance": {
          profile: "KR-one-fixed-1",
          check,
          id,
          sku,
          unit,
          flat: 15000,
          shipping: 0,
          through: unit - 90000,
          read: now,
          until: now + 60,
        },
      },
    };
  });
  const permit = {
    approved: true,
    origin,
    products: structuredClone(items),
    label,
    code,
    promotionId,
    amount,
    until: now + 180,
  };
  const stamp = (t) => new Date(t * 1000).toISOString().replace(".000Z", "Z");
  const { id, sku } = items[position - 1];
  const source = {
    include: [id],
    exclude: [],
    published: true,
    kind: "fixed_cart",
    amount: String(amount),
    free: false,
    individual: true,
    limited: false,
    spent: false,
    perUser: false,
    email: false,
    other: false,
    created: stamp(now - 120),
    expires: stamp(now + 120),
  };
  const offers = Object.fromEntries(
    items.map((x) => [
      x.sku,
      { offerId: "gla_" + x.id, feedLabel: "KR", contentLanguage: "en" },
    ]),
  );
  const promo = {
    promotionId,
    contentLanguage: "en",
    targetCountry: "KR",
    redemptionChannel: ["ONLINE"],
    attributes: {
      offerType: "GENERIC_CODE",
      genericRedemptionCode: code,
      couponValueType: "MONEY_OFF",
      longTitle: "10000 KRW off",
      productApplicability: "SPECIFIC_PRODUCTS",
      promotionDestinations: ["SHOPPING_ADS", "FREE_LISTINGS"],
      promotionEffectiveTimePeriod: {
        startTime: source.created,
        endTime: source.expires,
      },
      moneyOffAmount: { amountMicros: "10000000000", currencyCode: "KRW" },
      itemIdInclusion: [offers[sku].offerId],
    },
  };
  const input = {
    items,
    permit,
    snapshot: {
      offers,
      promo,
      source,
      support: true,
      country_supported: true,
      outside: false,
    },
    reply: { url: A.plan(items, check), status: 200, rows },
    check,
    read: now,
    seq,
  };
  const grant = {
    items: structuredClone(items),
    label,
    discount: amount,
    budget: 99000,
    end: now + 60,
    authorized: true,
    check,
    after: 11,
  };
  const receipt = {
    id,
    check,
    seq,
    label,
    checked: now,
    cart: {
      status: "ready",
      sku,
      currency: "KRW",
      decimals: 0,
      count: 1,
      coupon_applied: true,
      discount: amount,
      shipping: 0,
      tax: 0,
      total: 90200 + 800 * (position - 1),
    },
  };
  return { input, grant, receipt };
}
module.exports = { scenario };
if (require.main === module) {
  const [action = "demo", n = "6"] = process.argv.slice(2),
    now = Math.floor(Date.now() / 1000);
  const { input, grant, receipt } = scenario(
    Number(n),
    now,
    randomBytes(16).toString("hex"),
  );
  const roster = R.compile(input, now);
  const request = { grant, roster };
  const messages = {
    publish: { action: "publish", input },
    choose: { action: "choose", ...request },
    confirm: { action: "confirm", ...request, receipt },
  };
  if (action === "demo") {
    const choice = R.choose(grant, roster, now);
    const result = R.confirm(grant, roster, receipt, now);
    assert.equal(choice.id, result.id);
    assert.equal(result.state, "matched");
    console.log(JSON.stringify({ choice, result }, null, 2));
  } else {
    assert.ok(Object.hasOwn(messages, action));
    console.log(JSON.stringify(messages[action]));
  }
}
