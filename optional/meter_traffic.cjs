"use strict";
// Count identical independently decodable packets. Empty frames incur no payload.
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { createHash } = require("node:crypto"),
  { gzipSync } = require("node:zlib");
const M = require("../tools/meter.cjs"),
  S = require("./meter_span.cjs");
const file = path.resolve(__dirname, "../results/meter-traffic.json");
const plan = path.resolve(__dirname, "../research/meter-traffic-plan.ko.md");
const pin = "8fccaea3622f8a502db1f59939993a250f803cec5fef9c35c516df19bca0c8ad";
const digest = (data) => createHash("sha256").update(data).digest("hex");
const methods = ["all", "change", "repeat", "pair", "meter"];
const table = () =>
  Object.fromEntries(
    methods.map((k) => [k, { packets: 0, rows: 0, bytes: 0, gzip: 0, first: 0, second: 0 }]),
  );
function synthetic(name, count, length) {
  const cfg = S.config(count);
  return simulate(cfg, length, (step) => ({
    meter: S.frame(name, step, cfg.pairs),
    observedAt: 1800000000000 + step * cfg.duration,
  }));
}
function live() {
  const { scenes } = require("./meter_live.cjs").load(0);
  return Object.fromEntries(
    ["A", "B"].map((store) => {
      const source = scenes[store],
        first = source[0];
      const pairs = first.meter.products.map((x) => [x.id, x.sku]);
      const cfg = { ...S.config(pairs.length), pairs, duration: first.deadline - first.observedAt };
      cfg.scope = { ...cfg.scope, store };
      return [store, simulate(cfg, 9, (step) => source[step])];
    }),
  );
}
// Compare against every prior candidate, including candidates never published.
function select(history, step, p, t) {
  const last = history.at(-1);
  const run = last?.step === step - 1 && last.p === p && last.t === t ? last.run + 1 : 1;
  let same = 0,
    cheaper = 0;
  for (const row of history) {
    if (row.p <= p && row.t <= t) cheaper++;
    if (row.p === p && row.t === t && ++same === 2) break;
  }
  const emit = {
    all: true,
    change: run === 1,
    repeat: run <= 2,
    pair: same < 2,
    meter: cheaper < 2,
  };
  history.push({ step, p, t, run, emit });
  return emit;
}
// The two thresholds are crossed independently. Score the actual index of
// each opportunity, even if the method skipped it and recovered one tick later.
function score(history, traffic) {
  const unit = new Set(history.map((x) => x.p)),
    total = new Set(history.map((x) => x.t));
  for (const p of unit)
    for (const t of total) {
      let first = true;
      for (const item of history) {
        if (item.p > p || item.t > t) continue;
        for (const k of methods) if (item.emit[k]) traffic[k][first ? "first" : "second"]++;
        if (!first) break;
        first = false;
      }
    }
  return unit.size * total.size;
}
function simulate(cfg, length, source) {
  const traffic = table(),
    logs = cfg.pairs.map(() => []);
  let state = M.start(cfg);
  for (let step = 0; step < length; step++) {
    const { meter, observedAt, deadline, carts, step: index } = source(step);
    const result = M.observe(state, meter, observedAt);
    state = result.state;
    const rows = Object.fromEntries(methods.map((k) => [k, []]));
    if (carts) {
      assert.equal(deadline, state.validUntil);
      assert.equal(index, step);
    }
    for (const [i, x] of meter.products.entries()) {
      assert.equal(cfg.pairs[i][1], x.sku);
      const p = Number(x.prices.price),
        t = p + (p < meter.threshold ? meter.fee : 0);
      if (carts) {
        const c = carts[x.sku];
        assert.equal(c.status, x.is_in_stock ? "ready" : "unavailable");
        if (x.is_in_stock)
          assert.deepEqual(
            [c.sku, c.count, c.currency, c.total - c.shipping, c.total],
            [x.sku, 1, "KRW", p, t],
          );
      }
      if (!step || !x.is_in_stock || p >= state.initial[i]) continue;
      const flags = select(logs[i], step, p, t);
      const row = [x.sku, String(p), String(t)];
      for (const k of methods) if (flags[k]) rows[k].push(row);
    }
    for (const k of methods) {
      const msg = rows[k].length
        ? JSON.stringify([
            "meter-1",
            Object.values(state.scope),
            0,
            step,
            observedAt,
            state.validUntil,
            2,
            rows[k],
          ])
        : null;
      if (k === "meter") assert.equal(result.file, msg);
      if (!msg) continue;
      const a = traffic[k];
      a.packets++;
      a.rows += rows[k].length;
      a.bytes += Buffer.byteLength(msg);
      a.gzip += gzipSync(msg, { level: 6 }).length;
    }
  }
  const grid = logs.reduce((n, log) => n + score(log, traffic), 0);
  return { items: logs.length, frames: length - 1, grid, traffic };
}
function build() {
  const cases = {};
  for (const [name, { count, length }] of Object.entries(require("../results/meter-span.json").cases))
    cases[name] = synthetic(name, count, length);
  return {
    plan: digest(fs.readFileSync(plan)),
    zlib: process.versions.zlib,
    cases: { ...cases, ...live() },
  };
}
function check(data) {
  assert.equal(data.plan, digest(fs.readFileSync(plan)));
  assert.deepEqual(Object.keys(data.cases), ["steady", "cycle", "crossing", "A", "B"]);
  for (const [name, { items, frames, grid, traffic }] of Object.entries(data.cases)) {
    const { all, change, repeat, pair, meter } = traffic;
    assert.deepEqual(Object.keys(traffic), methods);
    assert(grid >= all.first && all.first >= all.second && all.second > 0);
    for (const row of Object.values(traffic)) {
      assert(Object.values(row).every((n) => Number.isSafeInteger(n) && n >= 0));
      assert(
        row.rows <= row.packets * items &&
          row.packets <= frames &&
          row.rows >= row.packets &&
          row.bytes > 0 &&
          row.gzip > 0,
      );
      assert.equal(row.first, all.first);
      assert(row.second <= all.second);
    }
    for (const row of [repeat, pair, meter]) assert.equal(row.second, all.second);
    for (const k of ["rows", "packets"]) {
      assert(change[k] <= repeat[k] && repeat[k] <= all[k]);
      assert(meter[k] <= pair[k] && pair[k] <= repeat[k]);
    }
    const stored = require("../results/meter-span.json").cases[name];
    const ref = stored
      ? [stored.count, stored.length - 1, stored.emissions, stored.issuedRows]
      : [
          5,
          8,
          ...["sent", "rows"].map(
            (k) => require("../results/meter-live.json").traffic[name].retry[k],
          ),
        ];
    assert.deepEqual([items, frames, meter.packets, meter.rows], ref);
  }
}
function compare(now, saved) {
  if (now.zlib !== saved.zlib) {
    console.warn("Different zlib. Comparing uncompressed payloads and counts only.");
    for (const report of [now, saved]) {
      delete report.zlib;
      for (const test of Object.values(report.cases))
        for (const row of Object.values(test.traffic)) delete row.gzip;
    }
  }
  assert.deepEqual(now, saved);
}
if (require.main === module) {
  const mode = process.argv[2];
  assert([undefined, "--record", "--replay"].includes(mode));
  if (mode === "--record") {
    const data = build();
    check(data);
    fs.writeFileSync(file, JSON.stringify(data, null, 2) + "\n", { flag: "wx" });
  }
  const raw = fs.readFileSync(file),
    saved = JSON.parse(raw);
  if (mode !== "--record") assert.equal(digest(raw), pin);
  check(saved);
  if (mode === "--replay") compare(build(), saved);
  console.log("Meter traffic", digest(raw));
}
module.exports = { synthetic, live, simulate, select, score, table, check, compare };
