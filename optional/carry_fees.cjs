"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { palette } = require("./pricewindow_live.cjs");
const base = require("./carry_live.cjs");
const trial = base.shipping;
const audit = (data) => require("./when_live.cjs").audit(data, trial);
const out = path.resolve(__dirname, "../results/carry-fees.json");
const pins = [
  "f7ff6286ef7c8ccbb26b4f379f47e73b83abbe3fff11682155e7ea7ca6cd66b7",
  "54ab647bfb915d9f4a0c64e7cdf433182e4ec528d2701efa6a631d3dbcdc9816",
];
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(out), "measured", i ? "carry-fees-repeat.json" : "carry-fees.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function comparison(first) {
  const { fixed } = require("./when_live.cjs");
  const truth = (scene) =>
    Array.from({ length: 5 }, (_, i) => first.histories[scene + i + "-dailyJsonNow"].eligible);
  const perStore = {};
  let count = 0;
  for (const scene of ["A", "B"]) {
    const budget = first.schedules[scene].feesBelowNow.sent.length;
    assert.equal(budget, first.schedules[scene].feesLowerNow.sent.length);
    perStore[scene] = { budget, ...fixed(truth(scene), budget) };
    count += budget;
  }
  assert.equal(count, 8);
  return { perStore, common: fixed([...truth("A"), ...truth("B")], count / 2) };
}
function report() {
  const first = audit(load(0)),
    second = audit(load(1));
  for (const key of ["summary", "histories", "bounds"]) assert.deepEqual(first[key], second[key]);

  const { version, diagnostics, timings, schedules } = second;
  return {
    pins,
    ...first,
    comparison: comparison(first),
    repeat: { version, diagnostics, timings, schedules },
  };
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--lab")
    lab({ ...trial, palette }).catch((e) => {
      console.error(e);
      process.stdin.destroy();
      process.exitCode = 1;
    });
  else {
    const result = mode === "--pipe" ? audit(JSON.parse(fs.readFileSync(0))) : report();
    if (mode === "--record") fs.writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
    if (!mode) assert.deepEqual(result, JSON.parse(fs.readFileSync(out)));
    console.table(result.summary);
  }
}
module.exports = { report, audit, load };
