"use strict";
const assert = require("node:assert/strict");
const P = require("../tools/patrol.cjs"),
  U = require("../tools/rung_study.js");
const sample = require("../results/measured/rung-store.json");
const expected = require("../results/rung-edges.json");
let count = 0;
for (const [j, shop] of sample.stores.entries()) {
  const r = P.recorder();
  shop.samples.forEach(r.push);
  const trace = r.finish();
  const frames = P.project(trace, "special").map((line, i) => [
    ...line,
    ...trace[1][i][2].map((q) => q && [q[0], q[2]]),
  ]);
  for (const step of sample.quanta) {
    const bundle = U.build(frames, step);
    for (const pattern of ["all", "miss", "alternate", "sparse"]) {
      const seen = U.visible(frames.length, pattern);
      const target = expected.stores[j][step][pattern];
      const sums = Object.fromEntries(
        ["00", "99", "both"].map((k) => [k, { timely: 0, found: 0, checks: 0 }]),
      );
      for (let budget = 9000; budget <= 10500; budget++) {
        const { policies, single } = U.edges(bundle, seen, budget);
        if (sample.budgets.includes(budget)) {
          assert.deepEqual(policies, target.budgets[budget].policies);
          assert.deepEqual(single, target.disclosure.single);
        }
        for (const [k, s] of Object.entries(sums))
          for (const f of Object.keys(s)) s[f] += policies[k][f];
        count++;
      }
      assert.deepEqual(sums, target.stress.policies);
    }
  }
}
console.log("Rung", count, "combined schedules and budgets checked against the published wire");
