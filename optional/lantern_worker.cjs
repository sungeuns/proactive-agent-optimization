"use strict";
const L = require("../tools/lantern.cjs");
const B = require("../tools/bookmark.cjs");
const { op, grant, first, last, receipt, grants, receipts } = B.parse(
  require("node:fs").readFileSync(0, "utf8"),
);
const now = Math.floor(Date.now() / 1000);
function answer() {
  switch (op) {
    case "select":
      return L.choose(grant, first, now);
    case "recheck":
      return { allowed: L.needsRead(grant, first, receipt, now) };
    case "final":
      return {
        choice: L.choose(grant, last, now),
        match: L.confirm(grant, first, receipt, last, now),
      };
    case "batch":
      return grants.map((g) => L.choose(g, first, now));
    case "batchConfirm":
      return grants.map((g, i) => L.confirm(g, first, receipts[i], last, now));
    default:
      throw Error("unsupported observation");
  }
}
console.log(JSON.stringify(answer()));
