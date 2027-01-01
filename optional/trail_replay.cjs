"use strict";
// Use the very same network adapter and worker for each public format.
const { input, replay } = require("./pulse_replay.cjs");
(async () => {
  const all = {};
  for (const [name, caseFrames] of Object.entries(input.scenarios)) {
    const values = (all[name] = {});
    for (const width of name === "churn" ? [1, 5, 20] : [1]) {
      const row = (values[width] = {});
      for (const mode of ["direct", "board", "old", "frequent", "changes"]) {
        const stream =
          mode === "direct" || mode === "board"
            ? caseFrames.old
            : caseFrames[mode];
        row[mode] = await replay(
          stream,
          width,
          ["direct", "board"].includes(mode) ? mode : "pulse",
          true,
        );
      }
    }
  }
  // Paired ablation: the one-SKU rush changes twice per device check.
  // The earlier format covered only one predecessor and the identical latest rows.
  const single = structuredClone(input.scenarios.rush.changes);
  for (const f of single) delete f.pulse.via;
  all.without_via = await replay(single, 1, "pulse", true);
  process.stdout.write(JSON.stringify(all));
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
