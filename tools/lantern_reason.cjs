"use strict";
// Apply only after a successful refresh decision for this same envelope.
// Early-only filter. It cannot turn a failed check into a price match.
const { parse } = require("./bookmark.cjs");
const { run } = require("./lantern_timing.cjs");
function withoutHolds(env, label, now) {
  try {
    if (
      env.response.status !== 200 ||
      !Number.isSafeInteger(now) ||
      typeof env.reason !== "string" ||
      env.reason.length > 128
    )
      return false;
    const { body, check } = env.response;
    const fact = parse(env.reason);
    const result = run(
      JSON.stringify({
        now,
        at: now,
        early: true,
        limited: true,
        lead: 1,
        label,
        check,
        format: "json",
        body: env.header,
      }),
    );
    if (result.state !== "now") return false;
    const row = parse(env.header);
    return (
      row.last === true &&
      row.label === body.label &&
      check === body.check &&
      row.read === body.read &&
      row.until <= body.until &&
      (row.expires === null || row.until <= row.expires) &&
      Object.keys(fact).sort().join(" ") === "check held" &&
      fact.check === check &&
      fact.held === false
    );
  } catch {
    return false;
  }
}
module.exports = Object.freeze({ withoutHolds });
if (require.main === module) {
  const { envelope, label } = parse(require("node:fs").readFileSync(0, "utf8"));
  console.log(
    JSON.stringify(
      withoutHolds(envelope, label, Math.floor(Date.now() / 1000)),
    ),
  );
}
