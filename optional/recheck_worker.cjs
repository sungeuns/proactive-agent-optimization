"use strict";
// Disposable worker; never talks to a store or the display.
const A = require("../tools/allowance.cjs");
const R = require("../tools/recheck_rank.cjs");
const { readFileSync } = require("node:fs");
const assert = require("node:assert/strict");
const { op, items, check, first, prior, current, delivery, receipts, revoked } =
  JSON.parse(readFileSync(0, "utf8"));
const now = Math.floor(Date.now() / 1000);
function run() {
  if (op === "plan")
    return { coverage: R.plan(items, check), allowance: A.plan(items, check) };
  if (revoked) return {};
  if (op === "before") return R.choose(first, now);
  const old = R.confirm(first, prior.old, now);
  assert.equal(old.state, "matched");
  const reuse = R.recheck(first, prior.reuse, current, now);
  const fresh = R.choose(current, now);
  const shipping = A.next(delivery, now);
  if (op === "select") {
    const v = { cart: old.id };
    for (const [k, d] of Object.entries({
      shipping,
      reuse,
      late: fresh,
      fresh,
    }))
      if (d.state === "verify") v[k] = d.id;
    return v;
  }
  assert.equal(op, "show");
  const result = { old };
  // Selected-item-only control. Accept even a new price within the cap.
  const c = receipts.cart,
    q = c.cart;
  if (
    now < first.rule.end &&
    c.id === old.id &&
    c.checked <= now &&
    now - c.checked <= 5 &&
    q.status === "ready" &&
    q.sku === old.sku &&
    q.currency === "KRW" &&
    q.decimals === 0 &&
    q.count === 1 &&
    q.coupon_applied === true &&
    q.discount === first.rule.discount &&
    q.tax === 0 &&
    Number.isSafeInteger(q.total) &&
    q.total >= 0 &&
    q.total <= first.rule.budget
  )
    result.cart = { sku: q.sku, total: q.total };
  const s = A.confirm(delivery, receipts.shipping, now);
  if (s) result.shipping = s;
  for (const k of ["reuse", "late", "fresh"]) {
    const d = R.confirm(current, receipts[k], now);
    if (d.state === "matched") result[k] = d;
  }
  if (reuse.state === "reused") result.reuse = reuse;
  return result;
}
console.log(JSON.stringify(run()));
