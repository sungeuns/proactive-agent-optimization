"use strict";
// Synthetic issuer only. Every observed edit, including skipped publications,
// must pass through next(). No private fee, approval or budget is exported.
const { readFileSync } = require("node:fs");
const S = require("../../tools/stamp.js");
const R = require("../../tools/rung.js");
const { market, until, nonce, complete, edits } = JSON.parse(
  readFileSync(0, "utf8"),
);
let state = null;
for (const [at, rows] of edits)
  state = S.next(state, { market, at, until, rows, approved: true });
const offer = R.pack(state, R.spec("totalJSON", 500));
process.stdout.write(
  JSON.stringify({
    nonce,
    complete,
    offer,
    changed: state[6].map((r) => r[4]),
  }),
);
