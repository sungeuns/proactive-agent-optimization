"use strict";
// Event-local checks on a fixed enrollment. Never issue a real cart request.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const prior = require("./voucher_source.cjs");
const voucher = require("../tools/voucher.js");
const out = path.join(__dirname, "../results/voucher-events.json");
const input = "481e1762cfa2f0d646e2761ddc7170d678c94ab201a711c62554f0e3ad3f9f53";
const pin = "b96fa4884ba8fe88538eb4fb15c63ff8943d52a772ae316897615e7560a2a4f4";
const sha = (x) => createHash("sha256").update(x).digest("hex");
const money = (n) => Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");
const modes = [
  "daily",
  "changed",
  "returned",
  "changedRisk",
  "carry",
  "entry",
  "allFirst",
  "stale",
];
const shocks = ["fixed", "threshold", "fee"];
const terms = (base, shock, d) => [
  base - (shock === "threshold" && d === 7 ? 100 : 0),
  shock === "fee" && d === 7 ? 100 : 300,
];

function load(month, digest) {
  const raw = fs.readFileSync(
    path.join(__dirname, "../artifacts/prices-grocery", "pricecatcher_" + month + ".csv"),
  );
  assert.equal(sha(raw), digest);
  const series = new Map();
  const lines = raw.toString("utf8").trimEnd().split(/\r?\n/);
  assert.equal(lines.shift(), "date,premise_code,item_code,price");
  let prev = 0;
  for (const line of lines) {
    const d = Number(line.slice(8, 10));
    assert.ok(d >= prev);
    prev = d;
    if (d < 15) continue;
    if (d > 29) break;
    const [date, s, i, p] = line.split(",");
    assert.equal(date, month + "-" + d);
    const key = s + "/" + i;
    if (d === 15) {
      assert.ok(!series.has(key));
      series.set(key, new Uint32Array(15));
    }
    const path = series.get(key);
    if (path) {
      assert.equal(path[d - 15], 0);
      path[d - 15] = prior.cents(p);
    }
  }
  return [...series.values()];
}

function inspect(rows, base, shock) {
  assert.ok(shocks.includes(shock));
  // A separate integer checkout evaluates the label. Cached policy predicates
  // are looked up only for this date, with a separate stale-policy control.
  const oracle = new Map();
  function risk(price, t, f) {
    const key = price + "/" + t + "/" + f;
    if (!oracle.has(key)) {
      const flag = voucher.risk({
        currency: "MYR",
        amount: "1.00",
        price: money(price),
        threshold: money(t),
        fee: money(f),
      });
      const ref = price < 100 ? null : prior.quote(price, t, f).loss;
      assert.equal(flag, ref);
      oracle.set(key, flag === true);
    }
    return oracle.get(key);
  }
  const counts = {
    observed: 0,
    eligible: 0,
    initialEligible: 0,
    lossDays: 0,
    initial: 0,
    firstEver: 0,
    entries: 0,
    adjacent: 0,
    afterGap: 0,
    sameReturn: 0,
    riskReturn: 0,
    policyOnly: 0,
  };
  const runs = Object.fromEntries(
    modes.map((m) => [m, { checks: 0, hits: 0, first: 0, policyHits: 0, unnecessary: 0 }]),
  );
  const days = Array.from({ length: 15 }, () => ({ starts: 0, policyOnly: 0, staleHits: 0 }));
  const rates = days.map((_, i) => terms(base, shock, i));
  for (const prices of rows) {
    assert.ok(prices[0] > 0 && prices.length === 15);
    let last = 0,
      priorRisk = false,
      prevRisk = false,
      prevStale = false,
      previousTruth = false,
      ever = false;
    for (let d = 0; d < prices.length; d++) {
      const p = prices[d];
      if (!p) {
        prevRisk = prevStale = previousTruth = false;
        continue;
      }
      counts.observed++;
      const [t, f] = rates[d],
        eligible = p >= 100;
      counts.eligible += +eligible;
      if (!d) counts.initialEligible += +eligible;
      const active = risk(p, t, f),
        stale = risk(p, base, 300);
      const actual = eligible && p - 100 + (p - 100 < t ? f : 0) > p + (p < t ? f : 0);
      const start = actual && !previousTruth,
        initial = start && !ever;
      const gap = d > 0 && !prices[d - 1];
      const policyOnly = start && d > 0 && prices[d - 1] === p;
      if (actual) counts.lossDays++;
      if (start) {
        counts.entries++;
        counts.firstEver += +initial;
        days[d].starts++;
        if (!d) counts.initial++;
        else if (gap) {
          counts.afterGap++;
          counts.sameReturn += +(last === p);
          counts.riskReturn += +priorRisk;
        } else counts.adjacent++;
        if (policyOnly) {
          counts.policyOnly++;
          days[d].policyOnly++;
        }
        ever = true;
      }
      const changed = p !== last;
      const picks = [
        eligible,
        eligible && changed,
        eligible && (gap || changed),
        active && (gap || changed),
        active && !priorRisk,
        active && !prevRisk,
        (!d && eligible) || (active && !prevRisk),
        stale && !prevStale,
      ];
      for (let i = 0; i < picks.length; i++) {
        if (!picks[i]) continue;
        const r = runs[modes[i]];
        r.checks++;
        r.hits += +start;
        r.first += +initial;
        r.policyHits += +policyOnly;
        r.unnecessary += +!actual;
      }
      if (start && picks.at(-1)) days[d].staleHits++;
      last = p;
      priorRisk = prevRisk = active;
      prevStale = stale;
      previousTruth = actual;
    }
  }
  return { counts, runs, days };
}

function build() {
  const raw = fs.readFileSync(prior.out);
  assert.equal(sha(raw), input);
  const saved = prior.verify(JSON.parse(raw)),
    panels = {};
  for (const [month, digest] of Object.entries(saved.pins)) {
    const rows = load(month, digest);
    const tests = {};
    for (const t of saved.thresholds) {
      const result = {};
      for (const shock of shocks) result[shock] = inspect(rows, t, shock);
      const ref = saved.panels[month].tests[t];
      const { counts, runs } = result.fixed;
      assert.equal(counts.observed, ref.counts.observed);
      assert.equal(counts.initial, ref.counts.initial);
      assert.equal(counts.firstEver, ref.counts.ever);
      assert.equal(runs.changed.checks, ref.schedule.changed.reviews);
      tests[t] = result;
    }
    panels[month] = tests;
  }
  return { source: saved.source, license: saved.license, pins: saved.pins, input, panels };
}

function verify(report) {
  assert.equal(report.input, input);
  assert.deepEqual(Object.keys(report.panels), ["2025-10", "2026-10"]);
  for (const tests of Object.values(report.panels)) {
    for (const t of [500, 1000, 2000])
      for (const shock of shocks) {
        const { counts: c, runs: r, days } = tests[t][shock];
        assert.equal(c.entries, c.initial + c.adjacent + c.afterGap);
        assert.equal(
          c.entries,
          days.reduce((s, d) => s + d.starts, 0),
        );
        assert.equal(
          c.policyOnly,
          days.reduce((s, d) => s + d.policyOnly, 0),
        );
        assert.equal(
          r.stale.hits,
          days.reduce((s, d) => s + d.staleHits, 0),
        );
        assert.equal(c.eligible, r.daily.checks);
        assert.equal(c.entries, r.entry.hits);
        assert.equal(c.entries, r.entry.checks);
        assert.equal(c.entries, r.allFirst.hits);
        assert.equal(r.allFirst.checks, c.initialEligible + c.entries - c.initial);
        assert.equal(c.entries - r.changed.hits, c.policyOnly + c.sameReturn);
        assert.equal(c.entries - r.carry.hits, c.riskReturn);
        assert.equal(c.entries - r.returned.hits, c.policyOnly);
        assert.equal(c.entries - r.changedRisk.hits, c.policyOnly);
        assert.equal(r.entry.policyHits, c.policyOnly);
        assert.equal(r.entry.first, c.firstEver);
        if (shock === "fixed") {
          assert.equal(c.policyOnly, 0);
          assert.deepEqual(r.stale, r.entry);
        }
        for (const m of modes)
          assert.ok(
            r[m].first <= r[m].hits && r[m].hits <= r[m].checks && r[m].checks <= c.eligible,
          );
      }
  }
  return report;
}
if (require.main === module) {
  const mode = process.argv[2] ?? "--check";
  assert.ok(["--record", "--check", "--replay"].includes(mode) && process.argv.length <= 3);
  if (mode === "--record") fs.writeFileSync(out, JSON.stringify(verify(build()), null, 2) + "\n");
  const raw = fs.readFileSync(out),
    saved = verify(JSON.parse(raw));
  if (mode !== "--record") assert.equal(sha(raw), pin);
  assert.equal(sha(fs.readFileSync(prior.out)), input);
  if (mode === "--replay") assert.deepEqual(verify(build()), saved);
  console.log("Voucher events", sha(raw));
}
module.exports = { inspect, terms, verify, out };
