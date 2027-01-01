"use strict";
// Lab variant. Reserve the screen independently of the next permitted cart.
// Drop a response that arrives while the previous display still owns the slot.
const OverlapPhase = (() => {
  const base =
    typeof module === "undefined"
      ? OfferPhase
      : require("./offerwatch_renew_phase.js");
  function begin(...args) {
    return { ...base.begin(...args), free: 0 };
  }
  function complete(round, bill, received, allowed, decisionTime) {
    const finished = base.complete(
      round,
      bill,
      received,
      allowed,
      decisionTime,
    );
    const next = Math.max(round.pending.asked + 2000, decisionTime);
    const status =
      finished.status === "candidate" && decisionTime < round.free
        ? "occupied"
        : finished.status;
    // A new candidate is not released until the caller records submission.
    return {
      status,
      round: {
        ...finished.round,
        next,
        release: status === "candidate" ? decisionTime : null,
      },
    };
  }
  function submitted(round, when) {
    if (
      !Number.isSafeInteger(when) ||
      !round.release ||
      when < round.release ||
      when < round.free
    )
      throw Error("invalid submission time");
    return { ...round, free: when + 1400, release: null };
  }
  function claim(round, board, now, local) {
    if (round.release) return { status: "busy", round };
    return base.claim(round, board, now, local);
  }
  return { begin, claim, complete, submitted };
})();
if (typeof module !== "undefined") module.exports = OverlapPhase;
