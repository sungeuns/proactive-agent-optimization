"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { replay } = require("../tools/still_lab.cjs");
const text = fs.readFileSync(require.resolve("../examples/still/observations.json"), "utf8");
const run = (opts = {}) =>
  replay({ text, zone: "special", index: 4, budget: 10000, keep: 1000, complete: true, ...opts });
test("Changes within the same ceiling, reversals, new matches, and a zone edit", () => {
  const r = run();
  assert.deepEqual(r.kept, { store: 0, pair: 0, item: 2 });
  assert.deepEqual([r.eligible, r.repeat, r.newMatches, r.now], [5, 2, 1, 440]);
  assert.deepEqual(
    r.records.filter((v) => v.item === "ready").map((v) => v.sku),
    ["P2", "P6"],
  );
  assert.deepEqual(
    r.records.filter((v) => v.repeated).map((v) => v.sku),
    ["P3", "P4"],
  );
  assert.deepEqual(run({ zone: "default" }).kept, { store: 0, pair: 2, item: 4 });
  assert.deepEqual(run({ index: 1 }).kept, { store: 0, pair: 1, item: 3 });
  assert.equal(run({ index: 1 }).records[3].after, null);
});
test("Conservative coverage and age gates cannot remove fresh opportunities", () => {
  for (const args of [{ complete: false }, { keep: 300 }]) {
    const r = run(args);
    assert.deepEqual(r.kept, { store: 0, pair: 0, item: 0 });
    assert.equal(r.eligible, 5);
    assert.equal(
      r.records.every((v) => v.item === ("keep" in args ? "expired" : "unverified")),
      true,
    );
  }
  assert.equal(run({ budget: 500 }).records.length, 0);
  for (const args of [
    { text: "null" },
    { index: 0 },
    { index: 5 },
    { keep: 200 },
    { complete: 1 },
    { budget: 9999 },
    { zone: "other" },
  ])
    assert.throws(() => run(args));
});
test("Per-product totals agree with an independent scan of every prior observation", () => {
  const data = JSON.parse(text)[1];
  for (const zone of ["default", "special"])
    for (let index = 1; index < data.length; index++)
      for (const budget of [500, 9500, 10000, 10500]) {
        const r = run({ zone, index, budget });
        const val = (p) => p && [p[0], p[zone === "special" ? 1 : 2]];
        const expected = data[0][2].flatMap((p, i) => {
          const v = val(p);
          return v &&
            v[0] + v[1] <= budget &&
            data.slice(1, index + 1).every((e) => String(val(e[2][i])) === String(v))
            ? [i]
            : [];
        });
        assert.deepEqual(
          r.records.filter((q) => q.item === "ready").map((q) => q.i),
          expected,
        );
      }
});
