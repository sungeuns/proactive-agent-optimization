"use strict";
// A small consumer for an already approved regional snapshot. Only for trusted adapters.
const QuoteCheck = ((codec) => {
  function attach(text, scope, host) {
    const must = (ok) => {
      if (!ok) throw Error("hold");
    };
    let last = 0,
      closed = false;
    const now = () => {
      const t = host.now();
      if (!Number.isSafeInteger(t) || t < last) {
        closed = true;
        throw Error("clock");
      }
      last = t;
      return t;
    };
    const snapshot = codec.parse(text, scope.html, scope, now());
    const [, , zone, revision, , end] = snapshot.head;
    must(
      snapshot.prices.size > 0 &&
        snapshot.bills.size === snapshot.prices.size &&
        host.publicTerms === true,
    );
    const stamp = codec.follow(host.previous ?? null, snapshot);
    // A publisher must give a changed representation a new revision. A restored
    // copy with the same revision must match the immutable body byte-for-byte.
    if (stamp === host.previous) must(host.previousBody === text);
    const removed = new Set();
    const key = Object.freeze({ shop: scope.shop, zone, revision });
    function revoke(sku) {
      removed.add(sku);
    }
    function close() {
      closed = true;
    }
    function invalidate(newRevision) {
      if (!Number.isSafeInteger(newRevision) || newRevision !== revision)
        close();
    }
    function allowed(row) {
      try {
        const t = now();
        return (
          !closed &&
          t < end &&
          row.shop === key.shop &&
          row.zone === zone &&
          row.revision === revision &&
          row.until <= end &&
          row.until > t &&
          !removed.has(row.sku) &&
          snapshot.prices.has(row.sku) &&
          host.allowed(row) === true
        );
      } catch {
        close();
        return false;
      }
    }
    let confirming;
    async function cart(request, deadline) {
      must(
        !closed &&
          Number.isSafeInteger(deadline) &&
          now() < deadline &&
          deadline < end &&
          !removed.has(request.sku),
      );
      if (host.recheck) {
        // Use the exact representation's validator, not the last product price.
        confirming ??= Promise.resolve().then(() =>
          host.recheck(key, deadline),
        );
        const same = await confirming;
        if (same !== true) close();
        must(same === true);
      }
      const bill = codec.match(snapshot, snapshot, request, now());
      must(!closed && now() < deadline && !removed.has(request.sku));
      return bill;
    }
    return {
      stamp,
      csv: snapshot.csv,
      end,
      revision,
      allowed,
      cart,
      close,
      revoke,
      invalidate,
    };
  }
  return { attach };
})(
  typeof module === "undefined"
    ? Crossing
    : require("./offerwatch_renew_crossing.js"),
);
if (typeof module !== "undefined") module.exports = QuoteCheck;
