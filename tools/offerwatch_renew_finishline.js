"use strict";
// A single local CartChecks result, one merchant and one delivery zone per pane.
// The host owns its clock, current consent, verified cart adapter and receipt ledger.
const FinishLine = (() => {
  const token = (s) =>
    typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(s);
  const num = (n) => Number.isSafeInteger(n) && n > 0;
  function requireValue(ok) {
    if (!ok) throw Error("hold");
  }
  function requestList(plan) {
    requireValue(
      plan &&
        token(plan.shop) &&
        typeof plan.zone === "string" &&
        /^\d{5}$/.test(plan.zone),
    );
    const { status, items } = plan.checks;
    requireValue(
      Array.isArray(items) &&
        items.length <= 128 &&
        status === (items.length ? "check" : "empty"),
    );
    const seen = new Set();
    return items
      .map(({ sku, revision, total, until }) => {
        requireValue(
          token(sku) &&
            !seen.has(sku.toLowerCase()) &&
            num(revision) &&
            num(total) &&
            total < 1e11 &&
            num(until),
        );
        seen.add(sku.toLowerCase());
        return Object.freeze({
          shop: plan.shop,
          zone: plan.zone,
          sku,
          revision,
          total,
          until,
        });
      })
      .sort((a, b) => a.until - b.until);
  }
  function same(r, c) {
    return (
      c &&
      c.status === 201 &&
      c.shop === r.shop &&
      c.zone === r.zone &&
      c.sku === r.sku &&
      c.revision === r.revision &&
      c.quantity === 1 &&
      c.currency === "KRW" &&
      c.total === r.total
    );
  }
  async function run(plan, host) {
    const rows = requestList(plan),
      parallel = plan.parallel ?? 2,
      wait = plan.wait ?? false;
    requireValue([1, 2].includes(parallel) && typeof wait === "boolean");
    let next = 0,
      last = 0,
      stopped = false;
    const decisions = new Map(),
      pending = new Map();
    function time() {
      const now = host.now();
      if (!num(now) || now < last) stopped = true;
      last = now;
      return now;
    }
    function allowed(row) {
      try {
        return (
          host.allowed(row) === true && time() + 1000 < row.until && !stopped
        );
      } catch {
        return false;
      }
    }
    function publish(row) {
      if (!allowed(row)) {
        decisions.set(row, "hold");
        return;
      }
      // A synchronous, idempotent host operation. This is not a visibility receipt.
      const drawn = host.show(row) === true;
      decisions.set(row, drawn ? "drawn" : "hold");
    }
    async function worker() {
      while (next < rows.length) {
        const row = rows[next++];
        decisions.set(row, "hold");
        if (!allowed(row)) continue;
        let c;
        try {
          // Keep the user's limit and observed prices off the merchant request.
          const { shop, zone, sku, revision } = row;
          c = await host.cart(
            { shop, zone, sku, revision, quantity: 1 },
            row.until - 1000,
          );
        } catch {
          continue;
        }
        if (!same(row, c)) continue;
        if (wait) pending.set(row, true);
        else publish(row);
      }
    }
    await Promise.all(Array.from({ length: parallel }, worker));
    for (const row of rows) if (pending.has(row)) publish(row);
    return rows.map((r) => [r.sku, decisions.get(r)]);
  }
  function continuous(stamps, cutoff, maxGap = 100) {
    let first = null,
      last = null,
      best = 0;
    for (const t of stamps) {
      requireValue(
        Number.isSafeInteger(t) && t >= 0 && (last === null || t >= last),
      );
      if (t >= cutoff) break;
      if (last === null || t - last > maxGap) first = t;
      last = t;
      best = Math.max(best, last - first);
    }
    return best;
  }
  return { run, requestList, continuous };
})();
if (typeof module !== "undefined") module.exports = FinishLine;
