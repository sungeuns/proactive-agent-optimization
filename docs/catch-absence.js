// Two receipts in a local what-if comparison. Never use a seller packet as a grant.
(() => {
  "use strict";
  const reader =
    typeof window === "undefined"
      ? require("./catch-reader.js")
      : window.CatchReader;
  function extra(watch, receipts, grant) {
    try {
      if (
        !grant ||
        grant.waitForMissing !== true ||
        grant.sameItemConfirmed !== true ||
        grant.active !== true ||
        !["sku", "series", "cap", "stop"].every((k) => grant[k] === watch[k]) ||
        !Array.isArray(receipts) ||
        receipts.length !== 2
      )
        return null;
      const [[first, packet], [last, finalPacket]] = receipts;
      if (first[0] !== "sync" || last[0] !== "sync" || grant.since !== first[1])
        return null;
      const base = reader.step(null, watch, first, packet).state;
      if (base.registered !== null) return null;
      const state = reader.step(base, watch, last, finalPacket).state;
      if (
        state.closed ||
        state.pending ||
        state.at <= base.at ||
        !state.times.includes(base.at) ||
        state.prices.length < 2 ||
        state.prices.at(-1) > watch.cap
      )
        return null;
      const offset = state.times.length - state.prices.length;
      for (let i = state.prices.length - 2; i >= 0; i--) {
        const over_at = state.times[offset + i];
        if (
          over_at <= base.at ||
          over_at < grant.since ||
          state.now - over_at > 10800
        )
          break;
        if (state.prices[i] > watch.cap)
          return {
            status: "review",
            observed: state.at,
            over_at,
            total: state.prices.at(-1),
          };
      }
    } catch {
      return null;
    }
    return null;
  }
  const api = Object.freeze({ extra });
  if (typeof window !== "undefined") window.CatchAbsence = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
