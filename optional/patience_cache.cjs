"use strict";
// Read only the previously pinned anonymous panels. During scheduling a fee
// becomes available to a watch only when its own attempted cart has failed.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const target = require("./patience_target.cjs");
const replica = require("./patience_replica.cjs");
const { queue } = require("../tools/twin_agent.cjs");
const out = path.join(__dirname, "../results/patience-cache.json");
const methods = { day: 1, week: 7, rest: 14 };
const names = ["zero", ...Object.keys(methods), "current"];
const measures = ["any", "within", "one"];
const sizes = (sets) => Object.fromEntries(measures.map((k) => [k, sets[k].size]));
const sum = (rows) =>
  typeof rows[0] === "number"
    ? rows.reduce((a, b) => a + b, 0)
    : Object.fromEntries(Object.keys(rows[0]).map((k) => [k, sum(rows.map((r) => r[k]))]));

function replay(rows, approved, cap, ttl) {
  assert.ok(Number.isInteger(ttl) && ttl >= 0 && ttl <= 14);
  const pending = queue(approved),
    seen = new Set();
  const found = new Int16Array(rows.length).fill(-1);
  const through = new Int16Array(rows.length).fill(-1);
  const suppressed = new Uint16Array(rows.length);
  let checks = 0;
  for (let d = 0; d < 14; d++) {
    const bit = 1 << d,
      allowed = new Set();
    for (let i = 0; i < rows.length; i++) {
      if (found[i] >= 0 || !(rows[i].zero & bit)) continue;
      if (through[i] >= d && !(rows[i].estimate & bit)) {
        suppressed[i] |= bit;
        continue;
      }
      allowed.add(i + 1);
    }
    const picks = pending.prioritize(allowed, cap, seen);
    for (const id of allowed) seen.add(id);
    for (const id of picks) {
      checks++;
      const i = id - 1;
      if (rows[i].actual & bit) {
        found[i] = d;
        assert.ok(pending.remove(id));
      } else {
        // Every failed price-qualified cart is a positive fee in this model.
        // Calendar days pass even with missing price records. Skips never renew.
        through[i] = d + ttl;
      }
    }
  }
  return { found, checks, suppressed };
}

function study(rows, approved, cap) {
  const results = {},
    sets = {};
  for (const mode of names) {
    const run = Object.hasOwn(methods, mode)
      ? replay(rows, approved, cap, methods[mode])
      : target.run(rows, approved, mode, cap);
    const hits = replica.outcomes(rows, run.found);
    sets[mode] = hits;
    const stats = (results[mode] = {
      checks: run.checks,
      failed: run.checks - hits.any.size,
      ...sizes(hits),
    });
    assert.ok(stats.failed >= 0 && stats.checks <= 14 * cap);
    if (mode === "current") assert.equal(stats.failed, 0);
    if (run.suppressed) {
      let stale = 0,
        staleMiss = 0,
        staleWithin = 0;
      // Evaluate missed waiver days only after all online decisions are final.
      run.suppressed.forEach((mask, i) => {
        const actual = mask & rows[i].actual;
        if (!actual) return;
        stale++;
        if (!hits.any.has(i)) staleMiss++;
        if (rows[i].strict && actual & rows[i].window && !hits.within.has(i)) staleWithin++;
      });
      Object.assign(stats, { stale, staleMiss, staleWithin });
    }
  }
  for (const mode of names.slice(0, -1)) {
    const pair = replica.pair(sets[mode], sets.current);
    results[mode].toCurrent = Object.fromEntries(
      measures.map((k) => [k, { gain: pair[k].gained, loss: pair[k].lost }]),
    );
    for (const k of measures)
      assert.equal(results[mode][k] + pair[k].gained - pair[k].lost, results.current[k]);
  }
  return results;
}
function build() {
  const a = JSON.parse(fs.readFileSync(target.out)),
    b = JSON.parse(fs.readFileSync(replica.out));
  const first = target.unpack(a.panels),
    second = replica.unpack(b.panels);
  const months = { ...first, ...second };
  assert.equal(Object.keys(months).length, 5);
  const cells = {};
  for (const goal of [10, 20])
    for (const fee of ["free", "fixed", "waiver"]) {
      const rows = Object.fromEntries(
        Object.entries(months).map(([m, p]) => [m, p.map((f) => target.scenario(f, goal, fee))]),
      );
      for (const cap of [100, 1000]) {
        const monthly = {};
        for (const m in months) {
          const result = study(rows[m], target.order(m, 0), cap);
          monthly[m] = result;
          if (fee === "free")
            for (const method of names) assert.equal(result[method].checks, result.current.checks);
          if (fee !== "waiver")
            for (const method of Object.keys(methods)) assert.equal(result[method].stale, 0);
        }
        cells[goal + "_" + fee + "_" + cap] = {
          monthly,
          primary: sum(Object.keys(first).map((m) => monthly[m])),
          replica: sum(Object.keys(second).map((m) => monthly[m])),
          total: sum(Object.values(monthly)),
        };
      }
    }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    target: a.pin,
    replica: b.digest,
    days: 14,
    size: 10000,
    methods,
    cells,
  };
}
if (require.main === module) {
  const action = process.argv[2] ?? "--check";
  assert.ok(["--record", "--check"].includes(action) && process.argv.length <= 3);
  const report = build();
  if (action === "--record") fs.writeFileSync(out, JSON.stringify(report, null, 2) + "\n");
  else assert.deepEqual(report, JSON.parse(fs.readFileSync(out)));
  for (const [k, c] of Object.entries(report.cells)) {
    console.log(
      k,
      ...names.map((m) => {
        const x = c.total[m];
        return [x.checks, x.any, x.within, x.one, x.staleMiss ?? 0].join("/");
      }),
    );
  }
}
module.exports = { replay, study, build, out };
