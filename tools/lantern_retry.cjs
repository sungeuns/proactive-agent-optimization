"use strict";
// Second-quote policy for the same authorized watch. The host must durably
// spend the allowance before starting a cart. This is not a network retry.
const L = require("./lantern.cjs");
function next(
  { grant, first, receipt, last, permission, spent },
  now = Math.floor(Date.now() / 1000),
) {
  const hold = { state: "hold" };
  if (spent !== 1 || !L.needsRead(grant, first, receipt, now)) return hold;
  const match = L.confirm(grant, first, receipt, last, now);
  if (match.state === "matched") return match;
  const latest = L.choose(grant, last, now);
  if (
    latest.state !== "verify" ||
    latest.review !== "cart" ||
    first.body.review !== "cart" ||
    latest.id === receipt.id ||
    last.check === first.check ||
    last.body.read < receipt.checked ||
    permission !== true
  )
    return hold;
  return latest;
}
module.exports = Object.freeze({ next });
if (require.main === module) {
  try {
    const raw = require("node:fs").readFileSync(0, "utf8");
    console.log(JSON.stringify(next(require("./bookmark.cjs").parse(raw))));
  } catch {
    console.log(JSON.stringify({ state: "hold" }));
  }
}
