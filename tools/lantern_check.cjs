"use strict";
// One early, public reread, scoped to an already checked synthetic watch.
// The trusted host consumes the read allowance before I/O. It owns current
// permission, clocks, endpoint identity, and any durable display deduplication.
const { isDeepStrictEqual: same } = require("node:util");
const { plan } = require("./lantern.cjs");
const { confirm } = require("./lantern_refresh.cjs");
const system = () => ({
  wall: Date.now(),
  mono: Number(process.hrtime.bigint() / 1000n),
});
const validStamp = (s) =>
  Number.isSafeInteger(s.wall) &&
  s.wall >= 1e12 &&
  s.wall < 1e13 &&
  Number.isSafeInteger(s.mono) &&
  s.mono >= 0;
const hold = () => ({ state: "hold" });

function begin(row, approval, next, clock = system) {
  try {
    const { grant, permission, first, receipt, last } = structuredClone(row);
    const { watch, maxAgeMs } = approval;
    if (
      !same(approval, { watch, maxAgeMs, approved: true }) ||
      watch !== grant.watch ||
      !Number.isSafeInteger(maxAgeMs) ||
      maxAgeMs < 1 ||
      maxAgeMs > 1000 ||
      [watch, first.response.check, last.response.check].includes(next)
    )
      return null;
    const url = plan(grant.items[0].origin, next);
    const start = { ...clock() };
    const now = Math.floor(start.wall / 1000);
    if (
      !url ||
      !validStamp(start) ||
      now >= permission.at ||
      confirm(grant, permission, first, receipt, last, now).state !== "matched"
    )
      return null;
    let used = false;
    function finish(fresh, current) {
      if (used) return hold();
      used = true;
      try {
        const snap = { ...clock() };
        if (
          !validStamp(snap) ||
          snap.wall < start.wall ||
          snap.mono < start.mono ||
          !same(current, { grant, permission }) ||
          !same(Object.keys(fresh).sort(), ["header", "response"]) ||
          fresh.response.check !== next ||
          fresh.response.url !== url ||
          fresh.response.body.read < now
        )
          return hold();
        const at = Math.floor(snap.wall / 1000);
        if (
          at >= permission.at ||
          confirm(grant, permission, first, receipt, last, at).state !==
            "matched"
        )
          return hold();
        const quote = confirm(grant, permission, first, receipt, fresh, at);
        const end = { ...clock() };
        if (!validStamp(end) || end.wall < snap.wall || end.mono < snap.mono)
          return hold();
        const elapsedUs = Math.max(
          end.mono - start.mono,
          (end.wall - start.wall) * 1000,
        );
        if (elapsedUs >= maxAgeMs * 1000 || end.wall >= permission.at * 1000)
          return { state: "hold", elapsedUs };
        if (quote.state !== "matched") return { ...quote, elapsedUs };
        const until = Math.min(
          quote.until,
          last.response.body.until,
          JSON.parse(last.header).until,
        );
        const submitBeforeMs = Math.min(until * 1000, start.wall + maxAgeMs);
        const submitBeforeUs =
          start.mono + (submitBeforeMs - start.wall) * 1000;
        if (
          end.wall >= submitBeforeMs ||
          end.mono >= submitBeforeUs ||
          !Number.isSafeInteger(submitBeforeUs)
        )
          return { state: "hold", elapsedUs };
        return { ...quote, until, elapsedUs, submitBeforeMs, submitBeforeUs };
      } catch {
        return hold();
      }
    }
    return Object.freeze({ url, finish });
  } catch {
    return null;
  }
}
// Only a trusted host can attest that the observation channel was active.
// This is a veto, never an affirmative source of permission.
function quietOnly(decision, hooks) {
  return Array.isArray(hooks) && hooks.length === 0 ? decision : hold();
}
module.exports = Object.freeze({ begin, quietOnly });
