"use strict";
// Local merchant: aggregate one trusted shop observation. Local agent: select
// from a separately authorized, complete group. No network or notification I/O.
const A = require("./allowance.cjs");
const B = require("./bookmark.cjs");
const { isDeepStrictEqual: same } = require("node:util");
const profile = "KR-gla-single-1";
function check(ok) {
  if (!ok) throw Error("Unsupported promotion or stale observation");
}
function keys(o, text) {
  check(
    o &&
      Object.getPrototypeOf(o) === Object.prototype &&
      same(Object.keys(o).sort(), text.split(" ").sort()),
  );
}
function int(x) {
  return Number.isSafeInteger(x) && x >= 0 && x < 1e12 && !Object.is(x, -0);
}
function tag(k) {
  return typeof k === "string" && /^[A-Z][A-Z0-9_-]{2,31}$/.test(k);
}
function stamp(v) {
  check(
    typeof v === "string" &&
      /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|\+00:00|\+09:00)$/.test(v),
  );
  const sec = Date.parse(v) / 1000,
    offset = v.endsWith("+09:00") ? 32400 : 0;
  check(
    int(sec) &&
      new Date((sec + offset) * 1000).toISOString().slice(0, 19) ===
        v.slice(0, 19),
  );
  return sec;
}
function scope(source, offers, promo, permit, items, now) {
  const { amount, code, promotionId } = permit;
  const { include, exclude, created, expires } = source;
  check(
    same(source, {
      include,
      exclude,
      created,
      expires,
      amount: String(amount),
      kind: "fixed_cart",
      published: true,
      free: false,
      individual: true,
      limited: false,
      spent: false,
      perUser: false,
      email: false,
      other: false,
    }),
  );
  check(stamp(created) <= now && now < stamp(expires));
  const names = items.map((r) => r.sku);
  check(same(Object.keys(offers).sort(), names.sort()));
  const map = new Map();
  for (const { id, sku } of items) {
    const expected = "gla_" + id;
    check(
      same(offers[sku], {
        offerId: expected,
        feedLabel: "KR",
        contentLanguage: "en",
      }),
    );
    map.set(id, expected);
  }
  const attr = promo.attributes,
    period = attr.promotionEffectiveTimePeriod;
  keys(period, "startTime endTime");
  check(
    stamp(period.startTime) === stamp(created) &&
      stamp(period.endTime) === stamp(expires),
  );
  const attrs = {
    offerType: "GENERIC_CODE",
    genericRedemptionCode: code,
    couponValueType: "MONEY_OFF",
    longTitle: amount + " KRW off",
    productApplicability:
      include.length || exclude.length ? "SPECIFIC_PRODUCTS" : "ALL_PRODUCTS",
    promotionDestinations: ["SHOPPING_ADS", "FREE_LISTINGS"],
    promotionEffectiveTimePeriod: period,
    moneyOffAmount: {
      amountMicros: String(amount) + "000000",
      currencyCode: "KRW",
    },
  };
  for (const [ids, field] of [
    [include, "itemIdInclusion"],
    [exclude, "itemIdExclusion"],
  ]) {
    check(
      Array.isArray(ids) &&
        new Set(ids).size === ids.length &&
        ids.every((id) => map.has(id)),
    );
    if (ids.length) attrs[field] = ids.map((id) => map.get(id));
  }
  check(
    same(promo, {
      promotionId,
      contentLanguage: "en",
      targetCountry: "KR",
      redemptionChannel: ["ONLINE"],
      attributes: attrs,
    }),
  );
  return items.map(
    ({ id }) =>
      (!attr.itemIdInclusion || attr.itemIdInclusion.includes(map.get(id))) &&
      !attr.itemIdExclusion?.includes(map.get(id)),
  );
}
// Permit and native snapshot stay with the merchant. A tag is a correlation
// value, not a signature. The host reads both sources in an unchanged interval.
function compile(x, now) {
  keys(x, "permit snapshot items reply check seq read");
  const { permit: p, snapshot: s, items, reply, check: nonce, seq, read } = x;
  keys(p, "approved origin products label amount code promotionId until");
  check(
    p.approved === true &&
      int(p.amount) &&
      p.amount > 0 &&
      p.amount <= 999999999 &&
      int(p.until) &&
      p.until > now,
  );
  check(
    typeof p.promotionId === "string" &&
      /^gla_[1-9][0-9]{0,17}$/.test(p.promotionId),
  );
  check(
    tag(p.label) &&
      typeof p.code === "string" &&
      /^[A-Za-z0-9_-]{3,64}$/.test(p.code) &&
      p.label.toLowerCase() !== p.code.toLowerCase(),
  );
  check(
    A.plan(items, nonce) &&
      p.origin === items[0].origin &&
      same(p.products, items),
  );
  check(
    int(seq) &&
      seq > 0 &&
      int(now) &&
      int(read) &&
      read <= now &&
      now < read + 60,
  );
  check(
    s.support === true && s.country_supported === true && s.outside === false,
  );
  keys(s, "support country_supported outside offers promo source");
  const inScope = scope(s.source, s.offers, s.promo, p, items, now);
  const rule = {
    discount: p.amount,
    mode: "required",
    budget: 999999999999,
    authorized: true,
    end: p.until,
  };
  check(A.next({ items, reply, check: nonce, rule }, now).state === "verify");
  let until = Math.min(stamp(s.source.expires), p.until, read + 60);
  const table = new Map(reply.rows.map((r) => [r.id, r]));
  const rows = items.map(({ id, sku, url }) => {
    const r = table.get(id),
      rate = r.extensions["offerwatch-allowance"];
    check(
      r.is_in_stock === true &&
        r.is_purchasable === true &&
        r.is_on_backorder === false &&
        r.permalink === url &&
        r.sku === sku,
    );
    check(rate.read >= read && rate.unit > p.amount);
    const fee =
      A.floor(rate, "required", p.amount).total - rate.unit + p.amount;
    until = Math.min(until, rate.until);
    return [id, sku, url.slice(p.origin.length), rate.unit, fee];
  });
  const eligible = items.filter((r, i) => inScope[i]).map((r) => r.id);
  const result = {
    profile,
    origin: p.origin,
    label: p.label,
    seq,
    check: nonce,
    read,
    until,
    amount: p.amount,
    rows,
    eligible,
  };
  check(!JSON.stringify(result).toLowerCase().includes(p.code.toLowerCase()));
  return result;
}
const hold = () => ({ state: "hold" });
function validate(grant, o, now) {
  const {
    items,
    label,
    discount,
    budget,
    authorized,
    end,
    check: nonce,
    after,
  } = grant;
  keys(grant, "items label discount budget authorized end check after");
  keys(o, "profile origin label seq check read until amount rows eligible");
  check(
    authorized === true &&
      int(now) &&
      int(end) &&
      now < end &&
      int(after) &&
      int(o.seq) &&
      o.seq > after,
  );
  check(
    A.plan(items, nonce) &&
      o.check === nonce &&
      o.profile === profile &&
      o.origin === items[0].origin,
  );
  check(
    tag(label) &&
      o.label === label &&
      int(discount) &&
      discount > 0 &&
      o.amount === discount &&
      int(budget),
  );
  check(
    int(o.read) &&
      int(o.until) &&
      o.read <= now &&
      now < o.until &&
      o.until <= o.read + 60,
  );
  check(Array.isArray(o.rows) && o.rows.length === items.length);
  const ids = items.map((r) => r.id);
  check(
    Array.isArray(o.eligible) &&
      new Set(o.eligible).size === o.eligible.length &&
      o.eligible.every((id) => ids.includes(id)),
  );
  return o.rows
    .map((r, i) => {
      check(Array.isArray(r) && r.length === 5);
      const [id, sku, path, unit, fee] = r;
      check(
        id === items[i].id &&
          sku === items[i].sku &&
          typeof path === "string" &&
          o.origin + path === items[i].url,
      );
      check(int(unit) && unit > discount && int(fee) && int(unit + fee));
      return { id, sku, fee, total: unit - discount + fee };
    })
    .filter((v) => o.eligible.includes(v.id) && v.total <= budget)
    .sort((a, b) => a.total - b.total || a.id - b.id);
}
function choose(grant, o, now) {
  try {
    const first = validate(grant, o, now)[0];
    return first
      ? { state: "verify", id: first.id, minimum: first.total }
      : { state: "outside" };
  } catch {
    return hold();
  }
}
function confirm(grant, o, receipt, now) {
  try {
    const { id, sku, fee, total } = validate(grant, o, now)[0];
    keys(receipt, "cart id seq label check checked");
    const { checked, cart: c } = receipt;
    keys(
      c,
      "status sku currency count decimals tax shipping discount total coupon_applied",
    );
    check(
      ["count", "decimals", "tax", "shipping", "discount", "total"].every((k) =>
        int(c[k]),
      ),
    );
    check(
      receipt.id === id &&
        receipt.check === o.check &&
        receipt.label === o.label &&
        receipt.seq === o.seq,
    );
    check(
      int(checked) && o.read <= checked && checked <= now && now - checked < 5,
    );
    check(
      c.sku === sku &&
        c.status === "ready" &&
        c.count === 1 &&
        c.tax === 0 &&
        c.currency === "KRW" &&
        c.decimals === 0,
    );
    check(
      c.coupon_applied === true &&
        c.discount === o.amount &&
        c.shipping === fee &&
        c.total === total,
    );
    return {
      state: "matched",
      sku,
      total,
      id,
      seq: o.seq,
      until: Math.min(grant.end, o.until, checked + 5),
    };
  } catch {
    return hold();
  }
}
function run(text, now = Math.floor(Date.now() / 1000)) {
  try {
    const x = B.parse(text);
    if (x.action === "publish") keys(x, "action input");
    if (x.action === "choose") keys(x, "action grant roster");
    if (x.action === "confirm") keys(x, "action grant roster receipt");
    if (x.action === "publish")
      return { state: "ready", roster: compile(x.input, now) };
    if (x.action === "choose") return choose(x.grant, x.roster, now);
    if (x.action === "confirm")
      return confirm(x.grant, x.roster, x.receipt, now);
  } catch {}
  return hold();
}
module.exports = Object.freeze({ compile, choose, confirm, run });
if (require.main === module)
  (async () => {
    try {
      const chunks = [];
      let size = 0;
      for await (const chunk of process.stdin) {
        if ((size += chunk.length) > 2000000) throw Error();
        chunks.push(chunk);
      }
      console.log(
        JSON.stringify(
          run(
            new TextDecoder("utf-8", { fatal: true }).decode(
              Buffer.concat(chunks),
            ),
          ),
        ),
      );
    } catch {
      console.log(JSON.stringify(hold()));
    }
  })();
