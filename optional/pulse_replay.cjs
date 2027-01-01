"use strict";
// Simulated browser clocks. No real fetch, alarm, registration, or notification.
const assert = require("node:assert/strict");
const { input, simulate } = require("./board_replay.cjs");
const LIMIT = 100000;
function subscribers(width, arm) {
  return Array.from({ length: 100 }, (_, i) => ({
    rows: Array.from({ length: width }, (_, j) => {
      const p = input.base.products[(i + 17 * j) % 100],
        d = p.extensions["offerwatch-delivery"];
      assert(d.total > LIMIT);
      return {
        id: p.id,
        sku: p.sku,
        price: d.unit,
        total: d.total,
        url: p.permalink,
        ready: true,
        left: 1,
      };
    }),
    plain: false,
    delivered: true,
    limit: LIMIT,
    board: arm !== "direct",
    pulse: arm === "pulse",
    eligible: new Map(),
  }));
}

async function replay(frames, width, arm, metrics = false) {
  const stats = {
    api: 0,
    static: 0,
    pulses: 0,
    bytes: 0,
    productRows: 0,
    screened: 0,
    reused: 0,
    hits: 0,
    missed: 0,
    late: 0,
    delay: 0,
    wrong: 0,
    unknown: 0,
    skipped: 0,
    ...(metrics ? { applied: 0, compressed: 0 } : {}),
  };
  const plans = subscribers(width, arm);
  for (const item of frames) {
    const { t, key, pulse } = item;
    const phase = input[key],
      catalog = new Map();
    for (const p of phase.products) {
      p.extensions["offerwatch-delivery"].read = t;
      catalog.set(p.id, p);
    }
    const body = arm === "pulse" ? item.sheet : { ...phase.board, read: t };
    const frame = {
      now: t * 1000 + 500,
      catalog,
      pulse,
      list: { body, bytes: Buffer.byteLength(JSON.stringify(body)) + 1 },
    };
    for (const plan of plans) {
      if (!plan.rows.some((r) => r.left > 0)) {
        stats.skipped++;
        continue;
      }
      for (const r of plan.rows) {
        if (
          r.left &&
          phase.carts[r.id] <= LIMIT &&
          phase.carts[r.id] !== null &&
          !plan.eligible.has(r.id)
        )
          plan.eligible.set(r.id, t);
      }
      const res = await simulate(frame, stats, plan, plan.memo);
      plan.memo = res.memo;
      if (metrics) stats.applied += Number(!!res.applied);
      stats.screened += Number(!!res.screened);
      stats.reused += Number(!!res.reused);
      stats.unknown += res.unknown;
      for (const h of res.hits) {
        assert(plan.eligible.has(h.id));
        const wait = t - plan.eligible.get(h.id);
        stats.late += Number(wait > 0);
        stats.delay = Math.max(stats.delay, wait);
        if (
          h.total !== phase.carts[h.id] ||
          h.total > LIMIT ||
          h.until - t < 62
        )
          stats.wrong++;
        plan.eligible.delete(h.id);
        stats.hits++;
      }
    }
  }
  stats.missed = plans.reduce((s, p) => s + p.eligible.size, 0);
  return stats;
}
module.exports = { replay, input };
if (require.main === module)
  (async () => {
    const results = {};
    for (const [name, frames] of Object.entries(input.scenarios)) {
      results[name] = {};
      for (const width of name === "sparse" ? [1, 5, 20] : [1]) {
        const row = (results[name][width] = {});
        for (const mode of ["direct", "board", "pulse"])
          row[mode] = await replay(frames, width, mode);
      }
    }
    process.stdout.write(JSON.stringify(results));
  })().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
