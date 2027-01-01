"use strict";
// Candidate selection receives no checkout result until a quote has been reserved.
const { create } = require("../tools/doorway_budget.cjs");
const fs = require("node:fs");
function replay({ paths, caps }, mode) {
  const scheduler = create(
    caps.map((cap, id) => ({ cap, id })),
    mode,
  );
  const audit = [],
    found = caps.map(() => null);
  for (let t = 0; t < paths[0].length; t++) {
    const selected = scheduler.select(t);
    if (!selected.length) break;
    const input = [];
    for (const id of selected) {
      const value = paths[id][t];
      if (!value) continue;
      const [unit, low, revision] = value;
      input.push({ id, unit, low, revision });
    }
    const jobs = scheduler.choose(t, input);
    audit.push([selected, jobs]);
    const confirmed = scheduler.accept(
      t,
      jobs.map((id) => ({ id, total: paths[id][t][3] })),
    );
    for (const { id, tick } of confirmed) found[id] = tick;
  }
  const { reads, carts, peak } = scheduler.stats();
  return [found, audit, reads, carts, peak];
}
const { cases, modes } = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(
  JSON.stringify(cases.map((row) => modes.map((mode) => replay(row, mode)))),
);
