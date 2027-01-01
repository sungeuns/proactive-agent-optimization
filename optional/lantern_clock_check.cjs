"use strict";
// Compare one local late read to the same evidence without a millisecond bound.
const { createInterface } = require("node:readline");
const { parse } = require("../tools/bookmark.cjs");
const { begin, quietOnly } = require("../tools/lantern_check.cjs");
const { confirm } = require("../tools/lantern_refresh.cjs");
const { randomBytes } = require("node:crypto");
let task = null,
  row;
const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on("line", (line) => {
  const x = parse(line);
  if (!task) {
    row = x;
    const check = randomBytes(16).toString("hex");
    task = begin(
      row,
      { watch: row.grant.watch, maxAgeMs: 250, approved: true },
      check,
    );
    if (!task) throw Error("No permission to read");
    console.log(JSON.stringify({ url: task.url, check }));
  } else {
    const current = { grant: row.grant, permission: row.permission };
    if (x.revoked) current.grant.authorized = false;
    const answer = task.finish(x.env, current);
    const base = confirm(
      row.grant,
      row.permission,
      row.first,
      row.receipt,
      x.env,
      Math.floor(Date.now() / 1000),
    );
    console.log(
      JSON.stringify({
        state: answer.state,
        elapsedUs: answer.elapsedUs ?? null,
        base: base.state,
        quiet: quietOnly(answer, x.hooks).state,
        signal: quietOnly(base, x.hooks).state,
      }),
    );
    task = null;
  }
});
rl.on("close", () => {
  if (task) process.exitCode = 1;
});
