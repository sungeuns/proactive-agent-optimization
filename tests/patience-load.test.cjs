"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const p = require("../optional/patience_load.cjs");

test("hypergeometric masses match all subsets for small daily cohorts", () => {
  for (let n = 0; n <= 8; n++) {
    for (let k = 0; k <= n; k++) {
      const subsets = Array.from({ length: n + 1 }, (_, d) => Array(Math.min(d, k) + 1).fill(0));
      for (let mask = 0; mask < 1 << n; mask++) {
        let d = 0,
          one = 0;
        for (let i = 0; i < n; i++)
          if (mask & (1 << i)) {
            d++;
            if (i < k) one++;
          }
        subsets[d][one]++;
      }
      subsets.forEach((counts, d) => {
        const total = counts.reduce((a, b) => a + b, 0);
        const probabilities = p.mass(n, k, d);
        counts.forEach((count, i) => assert.ok(Math.abs(count / total - probabilities[i]) < 1e-12));
      });
    }
  }
});

test("a single uniform registration order induces independent daily draws", () => {
  const day = { first: 200, one: 1, oneHit: 1 };
  assert.deepEqual(p.randomOrder([day, day], "one"), {
    observed: 2,
    mean: 1,
    interval95: [0, 2],
    atLeastObserved: 0.25,
  });
});

test("recomputing ever-seen after the first batch erases today's priority", () => {
  const rows = Array.from({ length: 300 }, (_, i) => ({
    lower: i < 200 ? 3 : 2,
    seen: 3,
    down: i < 200 ? 1 : 2,
  }));
  const standard = p.run(rows, "fixed"),
    batched = p.run(rows, "split4"),
    repeated = p.run(rows, "repeat4");
  assert.deepEqual(standard.found, batched.found);
  assert.equal(standard.found[225], 1);
  assert.equal(repeated.found[225], -1);
  assert.equal(repeated.found[100], 1);
  assert.equal(standard.found[100], -1);
});

test("changing future returns cannot change the first day or its budget", () => {
  const rows = Array.from({ length: 800 }, () => ({
    lower: 1,
    seen: 3,
    down: 1,
    get end() {
      throw Error("future");
    },
    get closed() {
      throw Error("future");
    },
  }));
  for (const mode of [
    "fixed",
    "early200",
    "early300",
    "early400",
    "reserve200",
    "reserve300",
    "reserve400",
  ]) {
    const a = p.run(rows, mode);
    const b = p.run(
      rows.map((_, i) => ({ lower: i % 2 ? 3 : 1, seen: 3, down: 1 })),
      mode,
    );
    assert.deepEqual(
      a.found.map((d) => d === 0),
      b.found.map((d) => d === 0),
    );
    assert.equal(a.use[0], b.use[0]);
  }
});

test("stored replay, disjoint rank decomposition and day/fortnight limits", () => {
  const z = p.build();
  assert.deepEqual(z, JSON.parse(fs.readFileSync(p.out)));
  assert.equal(z.main.firstThree.miss, 470);
  assert.equal(z.main.oracle.one, 1015);
  assert.equal(z.transfer.oracle.one, 516);
  assert.equal(z.main.scores.repeat4.one, 245);
  assert.equal(z.main.scores.early400.loss.long, 326);
  assert.equal(z.main.scores.reserve400.one, 424);
  for (const t of [z.main, z.transfer, z.june]) {
    assert.equal(t.ranks[0], t.scores.fixed.one);
    assert.equal(
      t.ranks.slice(1).reduce((a, b) => a + b, 0),
      t.all.miss,
    );
    assert.deepEqual(t.scores.split4, t.scores.fixed);
    assert.equal(t.over[0].miss, t.all.miss);
    for (const row of Object.values(t.scores)) {
      for (const k of Object.keys(row.gain))
        assert.equal(row[k] - t.scores.fixed[k], row.gain[k] - row.loss[k]);
    }
  }
  for (const panel of Object.values(z.panels))
    for (const [name, checks] of Object.entries(panel.checks)) {
      let left = 1400;
      checks.forEach((n, d) => {
        left -= n;
        assert.ok(n >= 0 && n <= (Number(name.slice(-3)) || 100) && left >= 0);
        if (name.startsWith("reserve")) assert.ok(left >= 50 * (13 - d));
      });
    }
});
