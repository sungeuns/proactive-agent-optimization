"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test");
const { gzipSync } = require("node:zlib");
const T = require("../optional/meter_traffic.cjs");
const stored = require("../results/meter-traffic.json");
test("Rebuild both shops from the saved WordPress settings and compare exact packets", () => {
  T.check(stored);
  const { A, B } = stored.cases;
  T.compare(
    { zlib: process.versions.zlib, cases: T.live() },
    { zlib: stored.zlib, cases: JSON.parse(JSON.stringify({ A, B })) },
  );
});
test("Reconstruct minimal packets solely from cart totals, independently of shop-side rules", () => {
  const { scenes } = require("../optional/meter_live.cjs").load(0);
  for (const [store, series] of Object.entries(scenes)) {
    const slots = series.slice(1, 9);
    const packets = slots.map(() => []);
    let first = 0,
      second = 0,
      grid = 0;
    for (const sku of Object.keys(series[0].carts).sort()) {
      const baseline = series[0].carts[sku].total - series[0].carts[sku].shipping;
      const rows = slots
        .map(({ carts }, i) => ({
          i,
          p: carts[sku].total - carts[sku].shipping,
          t: carts[sku].total,
        }))
        .filter((r) => r.t !== null && r.p < baseline);
      const needed = new Set();
      for (const p of new Set(rows.map((r) => r.p)))
        for (const t of new Set(rows.map((r) => r.t))) {
          grid++;
          const hits = rows.filter((r) => r.p <= p && r.t <= t);
          if (hits.length) first++;
          if (hits.length >= 2) second++;
          for (const row of hits.slice(0, 2)) needed.add(row);
        }
      for (const { i, p, t } of needed) packets[i].push([sku, String(p), String(t)]);
    }
    let bytes = 0,
      gzip = 0,
      rows = 0,
      sent = 0;
    for (const [i, entries] of packets.entries()) {
      if (!entries.length) continue;
      const { step, observedAt, deadline } = slots[i];
      const body = Buffer.from(
        JSON.stringify([
          "meter-1",
          [store, "KR", "KRW", "winter"],
          0,
          step,
          observedAt,
          deadline,
          2,
          entries,
        ]),
      );
      bytes += body.length;
      gzip += gzipSync(body, { level: 6 }).length;
      rows += entries.length;
      sent++;
    }
    const ref = stored.cases[store];
    assert.equal(grid, ref.grid);
    if (stored.zlib === process.versions.zlib) assert.equal(gzip, ref.traffic.meter.gzip);
    const { gzip: compressed, ...result } = ref.traffic.meter;
    assert.deepEqual({ first, second, bytes, rows, packets: sent }, result);
  }
});
test("Re-entry resets the run and does not reset the lifetime count for a quote", () => {
  const log = [];
  for (const step of [1, 2, 3, 6, 7, 8]) T.select(log, step, 90, 95);
  const at = (k) => log.filter((x) => x.emit[k]).map((x) => x.step);
  assert.deepEqual(at("change"), [1, 6]);
  assert.deepEqual(at("repeat"), [1, 2, 6, 7]);
  assert.deepEqual(at("pair"), [1, 2]);
  assert.deepEqual(at("meter"), [1, 2]);
  const stats = T.table();
  assert.equal(T.score(log, stats), 1);
  assert.equal(stats.change.second, 0);
  assert.equal(stats.meter.second, 1);
});
test("No saving for crossing prices and no incremental saving for a constant discount", () => {
  const fixed = T.synthetic("steady", 3, 10).traffic;
  assert.deepEqual(fixed.meter, fixed.pair);
  assert.equal(fixed.change.second, 0);
  const path = T.synthetic("crossing", 1, 40);
  assert.equal(path.grid, 39 * 39);
  for (const r of Object.values(path.traffic)) {
    assert.equal(r.first, (39 * 40) / 2);
    assert.equal(r.second, (39 * 38) / 2);
    assert.deepEqual(r, path.traffic.all);
  }
  const variable = T.synthetic("cycle", 6, 230).traffic;
  assert(variable.meter.rows < variable.pair.rows);
  assert.equal(variable.meter.second, variable.all.second);
});
