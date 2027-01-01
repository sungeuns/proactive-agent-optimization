"use strict";

// Exploratory follow-up after the 100-slot results. Reuse the original registrations.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { unpack, out, scenario, order, run, metrics } = require("./patience_target.cjs");
const file = path.join(__dirname, "../results/patience-capacity.json");
const caps = [10, 25, 50, 100, 200, 400, 1000];
const stats = ["within", "one", "any"];
const modes = ["drop", "zero", "current"];
function score(rows, trial) {
  const result = { checks: trial.checks, within: 0, one: 0, any: 0 };
  rows.forEach((row, i) => {
    const ok = metrics(row, trial.found[i]);
    for (const name of stats) result[name] += Number(ok[name]);
  });
  assert.ok(
    result.one <= result.within && result.within <= result.any && result.any <= result.checks,
  );
  return result;
}
function paired(rows, a, b) {
  const counts = Object.fromEntries(stats.map((name) => [name, { both: 0, gained: 0, lost: 0 }]));
  rows.forEach((row, i) => {
    const old = metrics(row, a.found[i]),
      recent = metrics(row, b.found[i]);
    for (const name of stats) {
      if (old[name] && recent[name]) counts[name].both++;
      else if (old[name]) counts[name].lost++;
      else if (recent[name]) counts[name].gained++;
    }
  });
  return counts;
}
function combine(parts) {
  if (typeof parts[0] === "number") return parts.reduce((a, b) => a + b, 0);
  return Object.fromEntries(Object.keys(parts[0]).map((k) => [k, combine(parts.map((r) => r[k]))]));
}
function compare(rows, approved) {
  const trials = {},
    scores = {};
  for (const cap of caps) {
    trials[cap] = {};
    scores[cap] = {};
    for (const mode of modes) {
      const trial = run(rows, approved, mode, cap);
      assert.ok(trial.checks <= cap * 14);
      trials[cap][mode] = trial;
      scores[cap][mode] = score(rows, trial);
    }
  }
  return {
    scores,
    tenVsHundred: paired(rows, trials[100].drop, trials[10].current),
    hundredVsThousand: paired(rows, trials[1000].drop, trials[100].current),
  };
}
function build() {
  const baseline = JSON.parse(fs.readFileSync(out));
  const panels = unpack(baseline.panels);
  const cells = {};
  for (const pct of [5, 10, 20])
    for (const fee of ["free", "fixed", "waiver"]) {
      const name = pct + "_" + fee;
      const monthly = Object.fromEntries(
        Object.entries(panels).map(([k, flags]) => [
          k,
          compare(
            flags.map((f) => scenario(f, pct, fee)),
            order(k, 0),
          ),
        ]),
      );
      const pooled = combine(Object.values(monthly));
      for (const mode of modes)
        for (const metric of [...stats, "checks"])
          assert.equal(
            pooled.scores[100][mode][metric],
            baseline.totals[pct][fee].runs[mode][metric],
          );
      cells[name] = { monthly, pooled };
    }
  return { pin: baseline.pin, caps, cells };
}
if (require.main === module) {
  const data = build();
  if (process.argv[2] === "--record") fs.writeFileSync(file, JSON.stringify(data, null, 2) + "\n");
  else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(data, JSON.parse(fs.readFileSync(file)));
  }
  for (const [
    k,
    {
      pooled: { scores: s },
    },
  ] of Object.entries(data.cells)) {
    console.log(
      k,
      ...[s[100].drop, s[10].current, s[1000].drop, s[100].current].map((v) => [
        v.within,
        v.one,
        v.any,
        v.checks,
      ]),
    );
  }
}
module.exports = { score, paired, combine, compare };
