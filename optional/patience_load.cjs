"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const base = require("./windowcap.cjs");
const extra = require("./windowcap_transfer.cjs");
const folder = path.join(__dirname, "../results");
const out = path.join(folder, "patience-load.json");
const days = 14,
  budget = 1400;
const range = (n) => Array.from({ length: n }, (_, i) => i);
const sum = (values) => values.reduce((a, b) => a + b, 0);
const decimal = (x) => Math.round(x * 1e6) / 1e6;
const arms = [
  "fixed",
  "split4",
  "repeat4",
  ...[200, 300, 400].flatMap((n) => ["early" + n, "reserve" + n]),
];
const rankLimits = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 10000];

function pool(rows) {
  const first = rows[0];
  if (typeof first === "number") return sum(rows);
  if (Array.isArray(first)) return first.map((_, i) => pool(rows.map((r) => r[i])));
  return Object.fromEntries(Object.keys(first).map((k) => [k, pool(rows.map((r) => r[k]))]));
}

// Hypergeometric probability by the ratio of consecutive masses. Daily
// cohorts are disjoint, so their relative orders in one random permutation
// are independent. No replacement and no Monte Carlo seed selection.
function mass(n, k, draws) {
  assert.ok(
    [n, k, draws].every(Number.isInteger) && n >= 0 && k >= 0 && k <= n && draws >= 0 && draws <= n,
  );
  const low = Math.max(0, draws + k - n),
    high = Math.min(k, draws);
  const p = Array(high + 1).fill(0);
  p[low] = 1;
  for (let i = low; i < high; i++)
    p[i + 1] = (p[i] * (k - i) * (draws - i)) / ((i + 1) * (n - k - draws + i + 1));
  const total = sum(p);
  return p.map((x) => x / total);
}
function randomOrder(daily, key) {
  let pmf = [1],
    mean = 0;
  for (const t of daily) {
    const n = t.first,
      m = Math.min(100, n),
      k = t[key];
    if (!n) continue;
    mean += (m * k) / n;
    const p = mass(n, k, m),
      out = Array(pmf.length + p.length - 1).fill(0);
    pmf.forEach((a, i) =>
      p.forEach((b, j) => {
        out[i + j] += a * b;
      }),
    );
    pmf = out;
  }
  assert.ok(Math.abs(sum(pmf) - 1) < 1e-8);
  assert.ok(Math.abs(sum(pmf.map((p, i) => i * p)) - mean) < 1e-8);
  const observed = sum(daily.map((t) => t[key + "Hit"]));
  const q = (point) => {
    let s = 0;
    return pmf.findIndex((x) => (s += x) >= point);
  };
  return {
    observed,
    mean: decimal(mean),
    interval95: [q(0.025), q(0.975)],
    atLeastObserved: decimal(sum(pmf.slice(observed))),
  };
}

function allowance(arm, day, remaining, first) {
  if (["fixed", "repeat4", "split4"].includes(arm)) return 100;
  const left = days - day;
  const ceiling = Number(arm.slice(-3));
  if (arm.startsWith("early")) return Math.min(remaining, ceiling);
  assert.ok(arm.startsWith("reserve"));
  const target = Math.max(Math.ceil(remaining / left), Math.ceil(first / 2));
  return Math.min(ceiling, remaining - 50 * (left - 1), target);
}

function run(rows, arm) {
  assert.ok(arms.includes(arm));
  const n = rows.length;
  const ever = new Uint8Array(n);
  const found = new Int16Array(n).fill(-1);
  const use = [],
    arrivals = [];
  const repeat = arm === "repeat4" ? 4 : 1;
  const compare =
    arm === "fixed" || arm === "repeat4" ? base.worker(n, "unseen", 100 / repeat) : null;
  let remaining = budget;
  for (let d = 0; d < days; d++) {
    const flag = (k) => rows.map((r) => Boolean(r[k] & (1 << d)));
    const today = { lower: flag("lower"), seen: flag("seen"), down: flag("down") };
    const first = [],
      old = [];
    for (let i = 0; i < n; i++)
      if (today.lower[i] && found[i] === -1) {
        (ever[i] ? old : first).push(i);
        ever[i] = 1;
      }
    arrivals.push(first);
    const cap = allowance(arm, d, remaining, first.length);
    let picked = first.concat(old).slice(0, cap);
    if (arm === "split4") {
      // A fixed day-level ranking, four equal batches; no new information.
      const queue = first.concat(old);
      picked = range(4).flatMap(() => queue.splice(0, 25));
    }
    if (compare) {
      const original = range(repeat).flatMap(() => compare(today));
      if (arm === "fixed") assert.deepEqual(original, picked);
      picked = original;
    }
    assert.ok(cap >= 0 && picked.length <= cap && picked.length <= remaining);
    for (const i of picked) {
      assert.ok(found[i] === -1 && today.lower[i]);
      found[i] = d;
    }
    remaining -= picked.length;
    use.push(picked.length);
  }
  return { found, use, arrivals };
}

function labels(e, d) {
  const within = e.closed && d >= e.start && d < e.end;
  return {
    any: d >= 0,
    same: within && d === e.start,
    within,
    one: within && e.one,
    nextReturn: e.nextReturn && d === e.start,
    long: within && !e.one,
    gapSame: e.gapFirst && d === e.start,
    gapAny: e.gapFirst && d >= 0,
  };
}
function score(events, found, reference) {
  const total = {},
    gain = {},
    loss = {};
  events.forEach((e, i) => {
    const a = labels(e, found[i]),
      b = labels(e, reference[i]);
    for (const key of Object.keys(a)) {
      total[key] = (total[key] || 0) + Number(a[key]);
      gain[key] = (gain[key] || 0) + Number(a[key] && !b[key]);
      loss[key] = (loss[key] || 0) + Number(!a[key] && b[key]);
    }
  });
  assert.equal(total.within, total.one + total.long);
  return { ...total, gain, loss };
}

function study(month, rows) {
  const events = rows.map((r) => extra.classify(r));
  const ref = run(rows, "fixed");
  const daily = ref.arrivals.map((ids, d) => {
    const t = {
      day: d + (month === "2026-06" ? 4 : 2),
      first: ids.length,
      one: 0,
      oneHit: 0,
      nextReturn: 0,
      nextReturnHit: 0,
      miss: 0,
      later: 0,
    };
    t.byRank = rankLimits.map(() => 0);
    ids.forEach((i, j) => {
      const e = events[i],
        hit = ref.found[i] === d;
      assert.equal(e.start, d);
      assert.equal(hit, j < 100);
      for (const key of ["one", "nextReturn"])
        if (e[key]) {
          t[key]++;
          if (hit) t[key + "Hit"]++;
        }
      if (e.one) {
        t.byRank[rankLimits.findIndex((limit) => j < limit)]++;
        if (!hit) {
          t.miss++;
          if (ref.found[i] > d) t.later++;
        }
      }
    });
    return t;
  });
  const checks = {},
    scores = {};
  for (const arm of arms) {
    const trial = arm === "fixed" ? ref : run(rows, arm);
    checks[arm] = trial.use;
    if (arm === "split4") assert.deepEqual(trial.found, ref.found);
    scores[arm] = score(events, trial.found, ref.found);
    assert.equal(scores[arm].any, sum(trial.use));
  }
  return {
    daily,
    checks,
    scores,
    counts: {
      first: events.filter((e) => e.low).length,
      one: events.filter((e) => e.one).length,
      nextReturn: events.filter((e) => e.nextReturn).length,
      closed: events.filter((e) => e.closed).length,
      gap: events.filter((e) => e.gapFirst).length,
    },
  };
}

function summary(months, panels) {
  const groups = months.map((m) => panels[m]);
  const all = months.flatMap((month) => panels[month].daily.map((t) => ({ month, ...t })));
  const ordered = all.slice().sort((a, b) => b.first - a.first);
  const totals = (list) => ({
    days: list.length,
    first: sum(list.map((d) => d.first)),
    one: sum(list.map((d) => d.one)),
    miss: sum(list.map((d) => d.miss)),
  });
  const ceiling = (k) => sum(all.map((t) => Math.min(100, t[k])));
  const count = pool(groups.map((g) => g.counts)),
    scores = pool(groups.map((g) => g.scores));
  return {
    months,
    count,
    scores,
    firstDayChecks: ceiling("first"),
    ranks: pool(all.map((t) => t.byRank)),
    missedLater: sum(all.map((d) => d.later)),
    all: totals(all),
    firstThree: totals(groups.flatMap((g) => g.daily.slice(0, 3))),
    busiest: ordered
      .slice(0, 5)
      .map(({ month, day, first, one, miss }) => ({ month, day, first, one, miss })),
    over: [100, 200, 300, 400, 500].map((limit) => ({
      limit,
      ...totals(all.filter((t) => t.first > limit)),
    })),
    oracle: { one: ceiling("one"), nextReturn: ceiling("nextReturn") },
    random: { one: randomOrder(all, "one"), nextReturn: randomOrder(all, "nextReturn") },
  };
}
function build() {
  const original = base.read(),
    file = JSON.parse(fs.readFileSync(extra.out));
  const addition = extra.inspect(file.panels);
  const panels = {};
  for (const [name, rows] of Object.entries({ ...original, ...addition }))
    panels[name] = study(name, rows);
  const main = summary(Object.keys(original), panels);
  assert.deepEqual(
    [main.all.one, main.all.miss, main.scores.fixed.one, main.count.nextReturn],
    [1015, 674, 341, 1406],
  );
  return {
    masks: {
      original: JSON.parse(fs.readFileSync(path.join(folder, "twin-queue.json"))).digest,
      transfer: extra.digest,
    },
    days,
    budget,
    rankLimits,
    main,
    transfer: summary(["2025-01", "2026-07"], panels),
    june: summary(["2026-06"], panels),
    panels,
  };
}

if (require.main === module) {
  const outdata = build();
  if (process.argv.length === 3 && process.argv[2] === "--record")
    fs.writeFileSync(out, JSON.stringify(outdata, null, 2) + "\n");
  else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(outdata, JSON.parse(fs.readFileSync(out)));
  }
  console.log("Daily arrivals", outdata.main.all, outdata.main.random.one);
}
module.exports = { out, build, mass, randomOrder, allowance, run, study };
