"use strict";
// Counterfactual only. Replay up to two local observations. No network or delivery.
const TwinsRetry = (() => {
  const no = (status) => ({ status });
  const invalid = Object.freeze(no("reject"));
  const pair = (a) => Array.isArray(a) && a.length === 2;
  const positive = (n) => Number.isSafeInteger(n) && n > 0;
  const amount = (n) => Number.isSafeInteger(n) && n >= 0 && n <= 1e9;
  const scope = "shop sku zone currency quantity guest unit feeRev ";
  function fields(row, names) {
    if (!row || typeof row !== "object" || Array.isArray(row)) return false;
    const keys = names.split(" ");
    return (
      Object.keys(row).length === keys.length &&
      keys.every((k) => Object.hasOwn(row, k))
    );
  }
  function matches(x, j, extra) {
    return (
      fields(x, scope + extra) &&
      x.shop === "AB"[j] &&
      x.sku === "OW-" + x.shop &&
      x.zone === "04524" &&
      x.currency === "KRW" &&
      x.quantity === 1 &&
      x.guest === true &&
      amount(x.unit) &&
      x.unit > 0 &&
      Number.isSafeInteger(x.feeRev) &&
      x.feeRev >= 0
    );
  }
  // Optional merchant signal. Tokens are scoped to the same seller and
  // shipping conditions. They identify amounts at the endpoints, not versions.
  function range(b, old, p) {
    const token = (x) =>
      typeof x === "string" && /^[A-Za-z0-9_-]{12,48}$/.test(x);
    if (
      !fields(b, "previous current base width") ||
      !token(b.previous) ||
      !token(b.current) ||
      !amount(b.width) ||
      b.width === 0 ||
      !amount(b.base) ||
      b.base % b.width !== 0
    )
      return false;
    if (b.previous === b.current)
      return old.shipping >= b.base && old.shipping < b.base + b.width;
    return (
      (p.gap || p.feeRev !== old.feeRev) &&
      !(b.width === 1 && b.base === old.shipping)
    );
  }
  function prepare(s) {
    if (
      !fields(
        s,
        "allowed seen mode budget checkMs registered now rev open offers",
      ) ||
      !["any", "best"].includes(s.mode) ||
      ![0, 1, 2].includes(s.budget) ||
      !positive(s.checkMs) ||
      !positive(s.registered) ||
      !positive(s.now) ||
      !positive(s.rev) ||
      !pair(s.open) ||
      !pair(s.offers)
    )
      return null;
    for (const i of [0, 1]) {
      const old = s.open[i],
        p = s.offers[i];
      if (
        !matches(old, i, "shipping") ||
        !amount(old.shipping) ||
        !amount(old.unit + old.shipping) ||
        !matches(
          p,
          i,
          "rev gap sameScope inStock from until" +
            (p && Object.hasOwn(p, "band") ? " band" : ""),
        ) ||
        (Object.hasOwn(p, "band") && !range(p.band, old, p)) ||
        p.rev !== s.rev ||
        p.feeRev < old.feeRev ||
        p.sameScope !== true ||
        p.inStock !== true ||
        typeof p.gap !== "boolean" ||
        !positive(p.from) ||
        !positive(p.until) ||
        p.from <= s.registered ||
        p.from > s.now ||
        p.until <= p.from ||
        p.until !== s.offers[0].until
      )
        return null;
    }
    const previous = s.open.map((x) => x.unit + x.shipping);
    const goal = Math.min(...previous);
    const incumbent = previous.indexOf(goal);
    const order = [];
    for (const [i, p] of s.offers.entries()) {
      const old = s.open[i];
      // This revision is for the applied fee, including threshold crossings.
      const unknown = p.band
        ? p.band.previous !== p.band.current
        : p.gap || p.feeRev !== old.feeRev;
      const floor = p.unit + (unknown ? (p.band?.base ?? 0) : old.shipping);
      if (floor < goal) order.push({ i, unknown, floor });
    }
    order.sort((a, b) => {
      const fee = Number(a.unknown) - Number(b.unknown),
        cost = a.floor - b.floor;
      return (
        (s.mode === "any" ? fee || cost : cost || fee) ||
        (s.mode === "best" && s.offers.every((x) => x.band)
          ? s.open[a.i].shipping - s.open[b.i].shipping
          : 0) ||
        Number(b.i === incumbent) - Number(a.i === incumbent)
      );
    });
    return { order, goal };
  }
  function valid(q, s, { i, unknown }) {
    const p = s.offers[i];
    return (
      matches(q, i, "rev until inStock status shipping fee total") &&
      q.rev === s.rev &&
      q.feeRev === p.feeRev &&
      q.until === p.until &&
      q.inStock === true &&
      q.status === 201 &&
      q.unit === p.unit &&
      q.fee === 0 &&
      amount(q.shipping) &&
      amount(q.total) &&
      q.total === q.unit + q.shipping &&
      (!p.band ||
        (q.shipping >= p.band.base &&
          q.shipping < p.band.base + p.band.width &&
          (q.shipping === s.open[i].shipping) ===
            (p.band.previous === p.band.current))) &&
      (unknown || q.shipping === s.open[i].shipping)
    );
  }
  function consider(s, replies = []) {
    if (s?.allowed !== true || s.seen !== false) return no("withdrawn");
    const plan = prepare(s);
    if (
      !plan ||
      !Array.isArray(replies) ||
      replies.length > 2 ||
      replies.length > s.budget
    )
      return invalid;
    const { order, goal } = plan;
    const until = s.offers[0].until;
    if (until - s.now <= 1400) return no("late");
    let earliest = Math.max(...s.offers.map((p) => p.from));
    let winner = null,
      used = 0;
    for (const step of order) {
      if (used) {
        const retry =
          s.mode === "any"
            ? winner.total >= goal && order[0].unknown && step.unknown
            : step.floor < winner.total;
        if (!retry) break;
      }
      if (used === replies.length) {
        if (used === s.budget) return no("budget");
        if (until - s.now <= 1400 + s.checkMs) return no("late");
        return {
          status: "check",
          shop: s.offers[step.i].shop,
          ordinal: used + 1,
        };
      }
      const r = replies[used];
      if (!fields(r, "asked received allowed seen bill")) return invalid;
      if (r.allowed !== true || r.seen !== false) return no("withdrawn");
      if (
        !positive(r.asked) ||
        !positive(r.received) ||
        r.asked < earliest ||
        r.received < r.asked ||
        r.received > s.now ||
        !valid(r.bill, s, step)
      )
        return invalid;
      if (until - r.asked <= 1400 + s.checkMs) return no("late");
      earliest = r.received;
      if (!winner || r.bill.total < winner.total) winner = r.bill;
      used++;
    }
    if (used !== replies.length) return invalid;
    if (!winner || winner.total >= goal) return no("quiet");
    return {
      status: "candidate",
      shop: winner.shop,
      total: winner.total,
      until,
    };
  }
  return { consider };
})();
if (typeof module === "object" && module.exports) module.exports = TwinsRetry;
