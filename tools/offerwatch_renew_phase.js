"use strict";
// Offline pilot. All timestamps are integer milliseconds on one device.
// One new, already active, trusted offer board starts one bounded round.
const OfferPhase = (() => {
  const core =
    typeof module === "undefined"
      ? Dispatch
      : require("./offerwatch_renew_dispatch.js");
  const safe = (x) => Number.isSafeInteger(x) && x > 0 && x < 8e15;
  function requireValue(ok) {
    if (!ok) throw new TypeError("invalid round");
  }
  function begin(series, version, received, wait) {
    requireValue(
      safe(version) &&
        version < 1e9 &&
        safe(received) &&
        Number.isSafeInteger(wait) &&
        wait >= 0 &&
        wait < 2000,
    );
    return {
      version,
      received,
      first: received + wait,
      next: received + wait,
      count: 0,
      watch: core.begin(series),
      pending: null,
      closed: false,
    };
  }
  function claim(round, board, now, local) {
    requireValue(
      safe(now) &&
        board.series === round.watch.series &&
        board.rev === round.version &&
        typeof local.allowed === "boolean",
    );
    if (round.closed) return { status: "closed", round };
    if (round.pending) return { status: "busy", round };
    if (!local.allowed)
      return { status: "off", round: { ...round, closed: true } };
    if (now < round.next) return { status: "wait", round };
    const rev = 3 * (round.version - 1) + round.count + 1;
    const decision = core.choose(round.watch, { ...board, rev }, now, local);
    const ticket = decision.ticket;
    const next = {
      ...round,
      watch: decision.state,
      pending: ticket || null,
      count: round.count + Number(!!ticket),
      closed: !ticket,
    };
    return { status: decision.status, round: next, ticket };
  }
  function complete(round, bill, received, allowed, decisionTime) {
    const t = round.pending;
    requireValue(
      t &&
        safe(received) &&
        received >= t.asked &&
        safe(decisionTime) &&
        decisionTime >= received &&
        typeof allowed === "boolean",
    );
    let status = core.gate(t, bill, received, allowed);
    if (status === "candidate" && decisionTime + 1400 >= bill.until)
      status = "late";
    const next = Math.max(
      t.asked + 2000,
      decisionTime + (status === "candidate" ? 1400 : 0),
    );
    return {
      status,
      round: {
        ...round,
        pending: null,
        next,
        closed: !allowed || round.count >= 3,
      },
    };
  }
  return { begin, claim, complete };
})();
if (typeof module !== "undefined") module.exports = OfferPhase;
