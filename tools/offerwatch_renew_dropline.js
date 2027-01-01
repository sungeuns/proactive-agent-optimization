"use strict";
// One guest item and one currency. Keep caps in the reader.
(function init(global) {
  function requireValue(ok) {
    if (!ok) throw Error("hold");
  }
  function natural(n, bound = 999999999) {
    requireValue(Number.isSafeInteger(n) && n >= 1 && n <= bound);
    return n;
  }
  function revision(n) {
    requireValue(n === 0 || natural(n));
    return n;
  }
  function baseline(amount) {
    return { rev: 0, amount: natural(amount), peaks: [] };
  }
  function advance(row, amount) {
    natural(amount);
    revision(row.rev);
    requireValue(row.amount !== amount);
    return {
      rev: natural(row.rev + 1),
      amount,
      peaks: [[row.rev, row.amount], ...row.peaks]
        .filter((pair) => pair[1] > amount)
        .slice(0, 32),
    };
  }
  function current(row, cap) {
    natural(row.amount);
    natural(cap);
    let rev = revision(row.rev),
      peak = row.amount,
      result = null;
    requireValue(Array.isArray(row.peaks) && row.peaks.length <= 32);
    for (const pair of row.peaks) {
      requireValue(Array.isArray(pair) && pair.length === 2);
      const [p, v] = pair;
      requireValue(revision(p) < rev && natural(v) > peak);
      if (result === null && row.amount <= cap && cap < v) result = p + 1;
      rev = p;
      peak = v;
    }
    return result;
  }
  function drop(head, before, cap) {
    natural(cap);
    requireValue(natural(head.amount) < natural(before));
    return head.amount <= cap && cap < before ? natural(head.rev) : null;
  }
  function check(q, now, head, candidate) {
    if (q.amount !== candidate.amount) return "changed";
    if (head !== candidate.rev) return "superseded";
    if (!Number.isSafeInteger(q.end) || q.end > now || now - q.end > 1000)
      return "expired";
    return "ready";
  }
  const api = Object.freeze({
    requireValue,
    natural,
    revision,
    baseline,
    advance,
    current,
    drop,
    check,
  });
  if (typeof module !== "undefined") module.exports = api;
  else global.DropLine = api;
})(globalThis);
