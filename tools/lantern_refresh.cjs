"use strict";
// Trusted host input only. Call just before showing a confirmed quote.
// Each envelope joins the timing header to its own store response.
const offers = require("./lantern.cjs");
const timing = require("./lantern_timing.cjs");
const { parse } = require("./bookmark.cjs");
const hold = () => ({ state: "hold" });
function guard(ok) {
  if (!ok) throw Error("incomplete approval");
}
function schedule(grant, permission, now) {
  const p = permission;
  guard(
    p &&
      Object.keys(p).sort().join(" ") ===
        "at delivered earlyGlobal start watch" &&
      p.watch === grant.watch &&
      p.delivered === false &&
      grant.authorized === true &&
      typeof p.earlyGlobal === "boolean",
  );
  guard(
    [now, p.start, p.at, grant.end].every(
      (x) => Number.isSafeInteger(x) && x >= 1e9 && x < 1e10,
    ),
  );
  guard(
    p.start <= now &&
      now < grant.end &&
      p.start <= p.at &&
      p.at < grant.end &&
      grant.end - p.start <= 86400,
  );
  return now < p.at;
}
function signal(grant, p, env, now) {
  const { response, header } = env;
  const state = timing.run(
    JSON.stringify({
      now,
      at: p.at,
      lead: 1,
      early: true,
      limited: true,
      label: grant.label,
      check: response.check,
      format: "json",
      body: header,
    }),
  ).state;
  guard(state !== "hold");
  const row = parse(header);
  guard(
    row.read === response.body.read &&
      row.read >= p.start &&
      row.until <= response.body.until &&
      (row.expires === null || row.until <= row.expires),
  );
  return row;
}
function choose(grant, p, first, now) {
  try {
    const early = schedule(grant, p, now);
    const choice = offers.choose(grant, first.response, now);
    if (choice.state !== "verify") return hold();
    if (early) {
      if (!p.earlyGlobal || signal(grant, p, first, now).last !== true)
        return { state: "later" };
    } else guard(first.response.body.read >= p.at);
    return choice;
  } catch {
    return hold();
  }
}
function confirm(grant, p, first, receipt, last, now) {
  try {
    const early = schedule(grant, p, now);
    const candidate = choose(grant, p, first, now);
    guard(candidate.state === "verify");
    const match = offers.confirm(
      grant,
      first.response,
      receipt,
      last.response,
      now,
    );
    guard(match.state === "matched");
    if (!early) return match;
    const fresh = signal(grant, p, last, now);
    if (fresh.last !== true) return { state: "later" };
    return {
      ...match,
      until: Math.min(
        match.until,
        signal(grant, p, first, now).until,
        fresh.until,
        p.at,
      ),
    };
  } catch {
    return hold();
  }
}
module.exports = Object.freeze({ choose, confirm });
