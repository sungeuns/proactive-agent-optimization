"use strict";

// Exhaust all paired totals around one threshold over six visits. These
// equal-weight fixtures are a correctness check, not a population sample.
const assert = require("node:assert/strict");
const { run } = require("../tools/lead_audit.js");
const amounts = [100, 101, 102];
const pairs = amounts.flatMap((a) => amounts.map((b) => a + " " + b));
const visits = 6;
const totals = Array.from({ length: visits }, (_, i) => ({
  budget: i + 1,
  cases: 0,
  last: { extra: 0, better: 0, worse: 0 },
  reconcile: { extra: 0, better: 0, worse: 0 },
}));
let loss;
for (let j = 0; j < pairs.length ** visits; j++) {
  let index = j;
  const rows = [];
  for (let k = 0; k < visits; k++) {
    rows.push(pairs[index % pairs.length]);
    index = Math.floor(index / pairs.length);
  }
  const text = rows.join("\n");
  for (const entry of totals) {
    const report = run(text, "100", String(entry.budget), true);
    const { windows, auto, last, reconcile, current } = report;
    if (
      last.hits < auto.hits ||
      last.quotes > auto.quotes + 1 ||
      last.quotes < auto.quotes ||
      current.hits < Math.max(last.hits, reconcile.hits) ||
      current.hits > Math.min(2, windows) ||
      Math.max(auto.quotes, last.quotes, current.quotes, reconcile.quotes) >
        entry.budget
    )
      assert.fail(JSON.stringify({ rows, entry, report }));
    entry.cases++;
    for (const key of ["last", "reconcile"]) {
      const method = report[key],
        summary = entry[key];
      summary.extra += method.quotes - auto.quotes;
      summary.better += Number(method.hits > auto.hits);
      summary.worse += Number(method.hits < auto.hits);
    }
    if (entry.budget === 4 && !loss && reconcile.hits < auto.hits)
      loss = { rows, auto, reconcile };
  }
}
assert.equal(
  totals.reduce((n, v) => n + v.cases, 0),
  3188646,
);
assert.deepEqual(totals[3].reconcile, {
  extra: 366552,
  better: 109910,
  worse: 18344,
});
assert.deepEqual(totals[3].last, { extra: 227448, better: 75816, worse: 0 });
assert.ok(loss);
console.log(
  JSON.stringify({ amounts, cap: 100, visits, totals, loss }, null, 2),
);
