"use strict";
// Local decision functions. The trusted host checks origin, merchant disclosure,
// shopper identity, private receipt provenance, freshness and permission to send.
const B = require("./bookmark.cjs");
const { isDeepStrictEqual: equal } = require("node:util");
const hold = () => ({ state: "hold" });
const natural = (x) =>
  Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0) && x < 1e12;
function guard(v) {
  if (!v) throw Error("unsupported watch");
}
const tag = (x) => typeof x === "string" && /^[0-9a-f]{32}$/.test(x);
function exact(x, k) {
  guard(
    x &&
      Object.getPrototypeOf(x) === Object.prototype &&
      equal(Object.keys(x).sort(), k.split(" ").sort()),
  );
}
function plan(origin, check) {
  try {
    guard(
      tag(check) &&
        typeof origin === "string" &&
        /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*$/.test(
          origin,
        ) &&
        new URL(origin).origin === origin,
    );
    return (
      origin +
      "/wp-json/offerwatch-lantern/v1/current?offerwatch_check=" +
      check
    );
  } catch {
    return null;
  }
}
function review(grant, response, now) {
  exact(grant, "items watch authorized customer end budget label discount");
  exact(response, "url check status body");
  const { items, watch, authorized, customer, end, budget, label, discount } =
    grant;
  const { url, check, status, body: o } = response;
  guard(
    B.plan(items) &&
      authorized === true &&
      tag(watch) &&
      natural(now) &&
      natural(end) &&
      now < end &&
      natural(budget) &&
      typeof customer === "boolean",
  );
  guard(
    typeof label === "string" &&
      /^[A-Z][A-Z0-9_-]{2,31}$/.test(label) &&
      natural(discount) &&
      discount > 0 &&
      discount <= 999999999,
  );
  const origin = items[0].origin;
  guard(
    tag(check) &&
      watch !== check &&
      plan(origin, check) === url &&
      !!url &&
      status === 200,
  );
  exact(o, "profile label check read until amount review rows targets");
  guard(
    o.profile === "KR-local-watch-1" &&
      o.label === label &&
      check === o.check &&
      o.amount === discount,
  );
  guard(
    natural(o.read) &&
      natural(o.until) &&
      o.read <= now &&
      now < o.until &&
      o.until <= o.read + 10,
  );
  guard(["cart", "customer"].includes(o.review));
  guard(
    Array.isArray(o.rows) &&
      o.rows.length >= items.length &&
      o.rows.length <= 100 &&
      Array.isArray(o.targets),
  );
  const cards = [],
    data = new Map();
  for (const row of o.rows) {
    guard(Array.isArray(row) && row.length === 5);
    const [id, sku, path, unit, shipping] = row;
    guard(
      typeof path === "string" &&
        path.startsWith("/") &&
        natural(unit) &&
        unit > discount &&
        natural(shipping) &&
        natural(unit + shipping),
    );
    cards.push({
      origin,
      root: origin + "/wp-json/",
      id,
      sku,
      url: origin + path,
    });
    data.set(id, {
      id,
      sku,
      shipping,
      total: unit - discount + shipping,
      url: origin + path,
    });
  }
  guard(
    B.plan(cards) &&
      new Set(o.targets).size === o.targets.length &&
      o.targets.every((n) => data.has(n)),
  );
  const candidates = [];
  for (const card of items) {
    const row = data.get(card.id);
    guard(row && row.sku === card.sku && row.url === card.url);
    if (o.targets.includes(card.id) && row.total <= budget)
      candidates.push(row);
  }
  return candidates.sort((a, b) => a.total - b.total || a.id - b.id)[0];
}
function choose(grant, response, now) {
  try {
    const candidate = review(grant, response, now);
    if (!candidate) return { state: "outside" };
    if (response.body.review === "customer" && !grant.customer) return hold();
    return {
      state: "verify",
      id: candidate.id,
      minimum: candidate.total,
      review: response.body.review,
    };
  } catch {
    return hold();
  }
}
function verify(grant, first, receipt, now) {
  const candidate = review(grant, first, now);
  guard(candidate);
  const { id, sku, total, shipping } = candidate;
  exact(receipt, "watch check id label checked cart proof");
  const { checked, cart: q, proof } = receipt;
  guard(
    grant.watch === receipt.watch &&
      receipt.id === id &&
      receipt.label === grant.label &&
      receipt.check === first.check,
  );
  guard(
    natural(checked) &&
      first.body.read <= checked &&
      checked <= now &&
      now < checked + 5,
  );
  guard(
    first.body.review === "customer"
      ? grant.customer && proof === true
      : proof === null,
  );
  exact(
    q,
    "status sku count currency decimals tax coupon_applied discount shipping total",
  );
  guard(
    q.status === "ready" &&
      q.sku === sku &&
      q.count === 1 &&
      q.currency === "KRW" &&
      q.coupon_applied === true &&
      q.decimals === 0 &&
      q.tax === 0 &&
      q.shipping === shipping &&
      q.total === total &&
      q.discount === grant.discount,
  );
  guard([q.shipping, q.total, q.tax, q.decimals].every(natural));
  return candidate;
}
// A verified quote merits a second public read only while the shopper agrees.
function needsRead(grant, first, receipt, now) {
  try {
    verify(grant, first, receipt, now);
    return true;
  } catch {
    return false;
  }
}
function confirm(grant, first, receipt, last, now) {
  try {
    const old = verify(grant, first, receipt, now),
      candidate = review(grant, last, now);
    guard(first.check !== last.check && last.body.read >= receipt.checked);
    guard(equal(old, candidate) && first.body.review === last.body.review);
    guard(
      equal(first.body.rows, last.body.rows) &&
        equal(first.body.targets, last.body.targets),
    );
    return {
      state: "matched",
      id: candidate.id,
      sku: candidate.sku,
      total: candidate.total,
      checked: receipt.checked,
      until: Math.min(
        grant.end,
        receipt.checked + 5,
        first.body.until,
        last.body.until,
      ),
    };
  } catch {
    return hold();
  }
}
function run(raw, now = Math.floor(Date.now() / 1000)) {
  try {
    const x = B.parse(raw);
    if (x.action === "choose") {
      exact(x, "action grant first");
      return choose(x.grant, x.first, now);
    }
    if (x.action === "confirm") {
      exact(x, "action grant first receipt last");
      return confirm(x.grant, x.first, x.receipt, x.last, now);
    }
  } catch {}
  return hold();
}
module.exports = Object.freeze({ plan, choose, needsRead, confirm, run });
if (require.main === module)
  (async () => {
    try {
      const chunks = [];
      let length = 0;
      for await (const c of process.stdin) {
        guard((length += c.length) <= 2e6);
        chunks.push(c);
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
