"use strict";
// Feed only trusted host observations. The host owns consent, the immutable
// campaign -> coupon binding, challenge uniqueness and cart provenance.
const A = require("./allowance.cjs");
const { isDeepStrictEqual: same } = require("node:util");
const key = "offerwatch-coverage";
const valid = (v) => {
  if (!v) throw Error("unsupported observation");
};
const hold = () => ({ state: "hold" });
function plan(items, check) {
  return (
    A.plan(items, check)?.replace(
      "&offerwatch_check=",
      ",extensions." + key + "&offerwatch_check=",
    ) ?? null
  );
}
const fields = [
  "amount",
  "applies",
  "check",
  "id",
  "label",
  "profile",
  "read",
  "sku",
  "until",
];
// The combined response must be complete before taking either local view.
function ranked(x, now) {
  const { items, reply, check, rule, label } = x;
  const url = plan(items, check);
  valid(
    url &&
      reply.url === url &&
      rule.mode === "required" &&
      typeof label === "string" &&
      /^[A-Z][A-Z0-9_-]{2,31}$/.test(label),
  );
  function project(items, rows) {
    return {
      items,
      check,
      rule,
      reply: { ...reply, rows, url: A.plan(items, check) },
    };
  }
  valid(A.next(project(items, reply.rows), now).state !== "hold");
  const eligible = new Set();
  for (const row of reply.rows) {
    const p = row.extensions[key],
      rate = row.extensions["offerwatch-allowance"];
    valid(
      p &&
        same(Object.keys(p).sort(), fields) &&
        p.profile === "KR-one-public-1" &&
        p.check === check &&
        p.sku === row.sku &&
        p.id === row.id &&
        p.label === label &&
        p.amount === rule.discount &&
        p.amount < rate.unit &&
        typeof p.applies === "boolean" &&
        // Woo runs the two callbacks independently, sometimes across a second.
        Number.isSafeInteger(p.read) &&
        p.read <= now &&
        Math.abs(p.read - rate.read) <= 1 &&
        Number.isSafeInteger(p.until) &&
        now < p.until &&
        p.until <= p.read + 60,
    );
    if (p.applies) eligible.add(row.id);
  }
  if (!eligible.size) return { choice: { state: "outside" } };
  const include = (r) => eligible.has(r.id);
  const view = project(items.filter(include), reply.rows.filter(include));
  const choice = A.next(view, now);
  const rate = view.reply.rows.find((r) => r.id === choice.id)?.extensions[
    "offerwatch-allowance"
  ];
  return { choice, view, rate };
}
function choose(x, now) {
  try {
    return ranked(x, now).choice;
  } catch {
    return hold();
  }
}
function confirm(x, receipt, now) {
  try {
    const { view, choice } = ranked(x, now);
    valid(choice.state === "verify" && receipt.label === x.label);
    const result = A.confirm(view, receipt, now);
    valid(
      result &&
        view.reply.rows.find((r) => r.id === result.id).extensions[key].read <=
          receipt.checked,
    );
    return { state: "matched", ...result };
  } catch {
    return hold();
  }
}
// A change in the selected SKU, unit price or total always needs another cart.
// Never change a receipt's challenge, the time of its quote or its grant.
function recheck(first, receipt, current, now) {
  try {
    valid(
      first.check !== current.check &&
        same(first.items, current.items) &&
        same(first.rule, current.rule) &&
        first.label === current.label,
    );
    const { choice, rate } = ranked(current, now);
    if (choice.state !== "verify") return choice;
    const old = confirm(first, receipt, now);
    if (
      old.state !== "matched" ||
      old.id !== choice.id ||
      old.total !== choice.minimum ||
      receipt.cart.shipping !== choice.minimum + choice.discount - rate.unit
    )
      return choice;
    valid(
      current.reply.rows.every(
        (r) =>
          r.extensions[key].read >= receipt.checked &&
          r.extensions["offerwatch-allowance"].read >= receipt.checked,
      ),
    );
    return { ...old, state: "reused", checked: receipt.checked };
  } catch {
    return hold();
  }
}
module.exports = Object.freeze({ plan, choose, confirm, recheck });
