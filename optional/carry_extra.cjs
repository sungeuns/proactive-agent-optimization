"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const { lab } = require("./postage_live.cjs");
const { palette } = require("./pricewindow_live.cjs");
const base = require("./carry_live.cjs");
const trial = base.revised;
const audit = (data) => require("./when_live.cjs").audit(data, trial);
const out = path.resolve(__dirname, "../results/carry-extra.json");
const pins = [
  "fd282c5a43dd621f308de309d02ef7ce0e0a5d2e60f76c14773cd4fb27a3dea4",
  "96e34cc4950474448bd298920955ab73b721c467c27c5043a37b4fcd945950aa",
];
function load(i) {
  const raw = fs.readFileSync(
    path.join(path.dirname(out), "measured", i ? "carry-extra-repeat.json" : "carry-extra.json"),
  );
  assert.equal(require("node:crypto").createHash("sha256").update(raw).digest("hex"), pins[i]);
  return JSON.parse(raw);
}
function replay(data) {
  const results = {};
  for (const rows of Object.values(data.scenes)) {
    const g = trial.register(null, rows[0]);
    for (const r of rows) {
      const decisions = trial.select(g, r);
      const frame = trial.settle(g, { rows: r.carts, at: r.cartMs });
      for (const [i, x] of g.entries.entries()) {
        const row = (results[x.mode + x.when] ??= { checks: 0, shown: 0, items: [] });
        if (decisions[i]) row.checks++;
        if (frame[i]) {
          row.shown++;
          row.items.push(x.item);
        }
      }
    }
  }
  return results;
}
function report() {
  const first = audit(load(0)),
    second = audit(load(1));
  for (const key of ["summary", "histories", "bounds"]) assert.deepEqual(first[key], second[key]);
  const priorReplay = replay(base.load(0));
  assert.deepEqual(priorReplay, replay(base.load(1)));
  const { version, diagnostics, timings, schedules } = second;
  return { pins, ...first, repeat: { version, diagnostics, timings, schedules }, priorReplay };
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
module.exports = { report, audit, load, replay };
