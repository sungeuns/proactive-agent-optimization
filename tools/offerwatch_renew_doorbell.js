"use strict";
// One watch, one local inspection allowance. No transport, dispatch or receipt claims.
const Doorbell = (() => {
  const api =
    typeof module !== "undefined"
      ? require("./offerwatch_renew_encore.js")
      : Encore;
  const valid = (b) => {
    if (!b) throw Error("hold");
  };
  const time = (t) => Number.isSafeInteger(t) && t > 0 && t < 4102444800000;
  const reserve = 1120;
  function start(book, allowed) {
    valid(
      typeof allowed === "boolean" &&
        Array.isArray(book) &&
        book.length === 4 &&
        book[0] === "LocalSeen1" &&
        book[3].length === 1,
    );
    const [[sku, cap, rev, at, total, origin]] = book[3];
    valid(
      time(at) &&
        time(origin) &&
        origin <= at &&
        Number.isSafeInteger(rev) &&
        rev > 0 &&
        Number.isSafeInteger(total) &&
        total > 0 &&
        Number.isSafeInteger(cap) &&
        cap >= total,
    );
    return { book, allowed, sku, rev, at, clock: at, held: null };
  }
  function enter(w, raw, now) {
    valid(time(now) && now >= w.clock);
    if (!w.allowed) return { status: "off" };
    if (w.held) return { status: "spent" };
    const doc = api.read(raw),
      [v] = api.review(doc, w.book);
    const p = doc.items.get(w.sku);
    valid(p && p.t <= now);
    if (doc.round <= w.rev) return { status: "old" };
    valid(p.t - w.at >= doc.round - w.rev);
    const next = { ...w, rev: doc.round, at: p.t, clock: now };
    if (!v.one) return { status: "quiet", next };
    if (p.e <= now + reserve) return { status: "late", next };
    next.held = {
      shop: doc.shop,
      sku: w.sku,
      zone: doc.zone,
      rev: doc.round,
      total: p.total,
      end: p.e,
    };
    return { status: "inspect", next };
  }
  function check(w, bill, now) {
    const expected = w.held;
    valid(expected && time(now) && now >= w.clock);
    if (!w.allowed) return "off";
    if (now + reserve >= expected.end) return "late";
    if (
      !bill ||
      bill.available !== true ||
      bill.currency !== "KRW" ||
      bill.quantity !== 1 ||
      !time(bill.checked) ||
      bill.checked < w.clock ||
      bill.checked > now ||
      !Object.keys(expected).every((k) => bill[k] === expected[k])
    )
      return "cart";
    return "candidate";
  }
  return { start, enter, check };
})();
if (typeof module !== "undefined") module.exports = Doorbell;
