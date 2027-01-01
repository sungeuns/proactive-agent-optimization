"use strict";
// Local single-item experiment. Accept only this lab's fixed public guest terms.
const assert = require("node:assert/strict");
const terms = "Lab/OW-D/1/KRW/guest-virtual-no-extras";
const modes = ["own", "merge", "keep100", "keep1000", "attach"];
function positive(x) {
  assert(Number.isSafeInteger(x) && x > 0);
  return x;
}
function valid(row) {
  assert.equal(row.terms, terms);
  positive(row.rev);
  positive(row.open);
  assert(row.open < positive(row.until));
  const match =
    /^<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;<\/span>([1-9]\d{0,2}(?:,\d{3}){0,2})<\/bdi><\/span>$/.exec(
      row.html,
    );
  assert(match);
  return positive(Number(match[1].replaceAll(",", "")));
}
function check(row, cap, q, now) {
  const amount = valid(row);
  if (amount > positive(cap)) return "high";
  if (positive(now) < row.open || now >= row.until) return "late";
  if (!q || q.terms !== terms || q.rev !== row.rev || q.amount !== amount)
    return "changed";
  if (
    !Number.isSafeInteger(q.end) ||
    q.end > now ||
    q.end < row.open ||
    now - q.end >= 1000
  )
    return "expired";
  return "ok";
}
function broker(row, mode, verify, clock = Date.now) {
  const amount = valid(row);
  assert(modes.includes(mode));
  const ttl =
    mode === "keep100"
      ? 100
      : mode === "keep1000" || mode === "attach"
        ? 1000
        : 0;
  let pending,
    saved,
    tail = Promise.resolve(),
    calls = 0,
    stopped = false;
  const alive = (t) => !stopped && t >= row.open && t < row.until;
  function request() {
    const t = clock();
    if (!alive(t)) return Promise.resolve(null);
    if (saved && t >= saved.end && t - saved.end < ttl)
      return Promise.resolve(saved);
    if (pending && mode !== "own") return pending;
    const job = tail.then(async () => {
      if (!alive(clock())) return null;
      const q = await verify(++calls, t);
      assert(q.rev === row.rev && q.amount === amount && q.terms === terms);
      assert(q.end >= t && q.end <= clock());
      if (stopped) return null;
      saved = q;
      return q;
    });
    pending = job;
    tail = job.finally(() => {
      if (pending === job) pending = null;
    });
    return tail;
  }
  return {
    request,
    stop() {
      stopped = true;
      saved = null;
    },
  };
}
module.exports = { terms, modes, valid, check, broker };
