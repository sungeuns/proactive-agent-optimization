"use strict";

// Only the enrollment order changes. Compare paired counts before dividing.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");
const { unpack, trial } = require("./twin_queue.cjs");
const root = path.join(__dirname, "..", "results");
const out = path.join(root, "twin-order.json");
const digest = "db329e6087c321529b2ceb4f4bb436ff216a95fce3c119d11454b0f1559427a1";
const months = ["2025-07", "2026-08", "2026-11"];
const seeds = Array.from({ length: 32 }, (_, i) => i + 1);
const modes = ["round", "seen", "yesterday", "registration", "fresh"];
const fields = ["checks", "missing", "same", "within", "one"];
const sha = (s) => createHash("sha256").update(s).digest("hex");
const cap = 100;

function load() {
  const data = JSON.parse(fs.readFileSync(path.join(root, "twin-queue.json"), "utf8"));
  assert.deepEqual(Object.keys(data.panels), months);
  assert.deepEqual([data.size, data.days, data.digest], [10000, 14, digest]);
  const parts = [];
  const panels = {};
  for (const month of months) {
    const source = data.panels[month];
    const decoded = unpack(source);
    parts.push([month, source.initial, decoded.digest]);
    panels[month] = decoded.series;
  }
  assert.equal(sha(JSON.stringify(parts)), digest);
  return { panels, recorded: data.results };
}

// Vary the tie order independently across months. Stable input ordinal is the
// only per-registration value in this ordering; flags and outcomes are excluded.
function ordered(rows, month, seed) {
  if (seed === 0) return rows.slice();
  const keys = rows.map((_, i) => sha(`twin-order/${month}/${seed}/${i + 1}`));
  return rows
    .map((_, i) => i)
    .sort((i, j) => (keys[i] < keys[j] ? -1 : keys[i] > keys[j] ? 1 : i - j))
    .map((i) => rows[i]);
}

function run(panels, seed, recorded) {
  const byMonth = {};
  for (const month of months) {
    const rows = ordered(panels[month], month, seed);
    byMonth[month] = modes.map((mode) => {
      const result = trial(rows, cap, mode, false);
      if (seed === 0) assert.deepEqual(result, recorded[month].runs[cap][mode]);
      assert.ok(result.failed === 0 && result.checks <= 14 * cap);
      return fields.map((k) => result[k]);
    });
  }
  return byMonth;
}

function pool(byMonth) {
  return Object.fromEntries(
    modes.map((mode, i) => [
      mode,
      Object.fromEntries(
        fields.map((key, j) => [key, months.reduce((n, m) => n + byMonth[m][i][j], 0)]),
      ),
    ]),
  );
}

function stats(values) {
  assert.ok(values.length && values.every(Number.isFinite));
  const a = values.slice().sort((a, b) => a - b);
  function quantile(q) {
    const t = q * (a.length - 1),
      i = Math.floor(t);
    return Number((a[i] + (t - i) * (a[Math.ceil(t)] - a[i])).toFixed(5));
  }
  return [0, 0.25, 0.5, 0.75, 1].map(quantile);
}

function summary(totals) {
  const counts = {},
    ratios = {};
  for (const mode of modes) {
    counts[mode] = Object.fromEntries(fields.map((k) => [k, stats(totals.map((x) => x[mode][k]))]));
    ratios[mode] = {};
    for (const base of modes) {
      if (mode === base || (mode !== "fresh" && !["round", "seen"].includes(base))) continue;
      ratios[mode][base] = {};
      for (const key of ["same", "within", "one"]) {
        const pairs = totals.map((t) => [t[mode][key], t[base][key]]);
        const valid = pairs.filter(([, b]) => b > 0);
        ratios[mode][base][key] = {
          quantiles: valid.length ? stats(valid.map(([a, b]) => a / b)) : null,
          no_denominator: pairs.length - valid.length,
          wins: pairs.filter(([a, b]) => a > b).length,
          ties: pairs.filter(([a, b]) => a === b).length,
          at_least_10: valid.filter(([a, b]) => a >= 10 * b).length,
          at_least_30: valid.filter(([a, b]) => a >= 30 * b).length,
        };
      }
    }
  }
  return { counts, ratios };
}

function build() {
  const { panels, recorded } = load();
  const original = pool(run(panels, 0, recorded));
  const trials = seeds.map((seed) => run(panels, seed));
  const totals = trials.map(pool);
  const closed = months.reduce((n, m) => n + panels[m].filter((s) => s.closed).length, 0);
  const one = months.reduce(
    (n, m) => n + panels[m].filter((s) => s.closed && s.end === s.start + 1).length,
    0,
  );
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    digest,
    months,
    per_month: 10000,
    days: 14,
    cap,
    failed: 0,
    closed,
    one,
    modes,
    fields,
    seeds,
    quantiles: ["min", "p25", "p50", "p75", "max"],
    original,
    ...summary(totals),
    trials,
  };
}

if (require.main === module) {
  const measured = build();
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === "--record") {
    fs.writeFileSync(out, JSON.stringify(measured) + "\n");
  } else {
    assert.equal(args.length, 0);
    assert.deepEqual(measured, JSON.parse(fs.readFileSync(out, "utf8")));
  }
  console.log(
    "Twin order",
    measured.seeds.length,
    "paired orders",
    measured.ratios.fresh.round.same,
  );
}
module.exports = { load, ordered, run, pool, summary, stats, out };
