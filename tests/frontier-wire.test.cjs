"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const archive = require("../results/frontier-wire.json");
const { cloneHistory } = require("../optional/frontier_wire.cjs");
test("Synthetic load preserves all ten price and stock paths across both catalog orderings", () => {
  const scenes = require("../optional/frontier_live.cjs").load(0).scenes;
  for (const store of ["A", "B"])
    for (const order of ["mixed", "cluster"]) {
      const copy = cloneHistory(scenes[store], order);
      assert.equal(copy.length, 11);
      for (const frame of copy) {
        const source = scenes[store][frame.step];
        assert.equal(frame.rows.length, 500);
        for (const [k, entry] of frame.rows.entries()) {
          const x = source.rows[order === "mixed" ? k % 5 : Math.floor(k / 100)];
          assert.equal(entry[1], x.stock ? x.price : null);
          if (x.stock)
            assert.equal(
              Number(entry[2]),
              Number(x.price) + (Number(x.price) < 100000 ? source.terms.fee : 0),
            );
          else assert.equal(entry[2], null);
        }
      }
    }
});
test("Recompute every mode, width and density including all initial joins, both legs and one shared upload", () => {
  assert.equal(archive.results.length, 4);
  for (const { data, totals, depth, candidates, bestUploadWidth } of archive.results) {
    assert.equal(candidates, depth === 1 ? 3000 : 5500);
    assert.equal(bestUploadWidth, 500);
    assert.equal(data.at(-1).upload, Math.min(...data.map((v) => v.upload)));
    assert.deepEqual(
      data.map((r) => r.width),
      [5, 10, 20, 50, 100, 250, 500],
    );
    for (const [i, r] of data.entries()) {
      assert.equal(r.width, totals[i].width);
      for (const [j, n] of [1, 10, 100, 1000].entries()) {
        assert.equal(totals[i].full[j], 1000 * r.upload + n * (r.full + r.setup.full));
        assert.equal(totals[i].cached[j], 1000 * r.upload + n * (r.cached + r.setup.cached));
        assert.equal(totals[i].direct[j], 1000 * r.direct + n * (r.split + r.setup.split));
        assert.equal(totals[i].relay[j], 1000 * data.at(-1).upload + n * (r.split + r.setup.split));
      }
    }
  }
});
