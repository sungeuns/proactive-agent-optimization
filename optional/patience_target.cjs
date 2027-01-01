"use strict";

// No shop keys or prices in the saved artifact. --record and --replay rebuild
// each numerical decision with the actual price rule from the source CSVs.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { deflateSync, inflateSync } = require("node:zlib");
const { source, pins } = require("./twin_queue.cjs");
const { rule } = require("../tools/patience.js");
const { queue } = require("../tools/twin_agent.cjs");
const out = path.join(__dirname, "../results/patience-target.json");
const months = ["2025-07", "2026-08", "2026-11"];
const pct = [5, 10, 20],
  fees = ["free", "fixed", "waiver"],
  strategies = ["drop", "zero", "estimate", "current"];
const size = 10000,
  days = 14,
  limit = 100,
  iterations = 8;
const waived = [3, 6, 9, 12];
const exemptions = waived.reduce((x, d) => x | (1 << (d - 1)), 0);
const pin = "f6cd98631350e1a8399c24ba883ddee234eedf4f032cf7edb0a27de5c15279dd";
const sha = (s) => createHash("sha256").update(s).digest("hex");
const range = (n) => Array.from({ length: n }, (_, i) => i);
const bit = (m, d) => Boolean(m & (1 << d));
const money = (x) => Math.floor(x / 100) + "." + String(x % 100).padStart(2, "0");

function terms(base, p) {
  assert.ok(Number.isSafeInteger(base) && base > 0 && base <= 2147483647 && pct.includes(p));
  return {
    ceiling: Math.floor((base * (100 - p)) / 100),
    charge: Math.floor((base * 5 + 50) / 100),
  };
}
function encode(line) {
  assert.equal(line.length, days + 1);
  const initial = line[0],
    flags = new Array(8).fill(0);
  const rules = pct.flatMap((p) => {
    const { ceiling, charge } = terms(initial, p);
    return [0, charge].map((fee) => ({
      ceiling,
      fee,
      policy: rule("MYR", { ceiling: money(ceiling), minFee: money(fee) }),
    }));
  });
  for (let d = 0; d < days; d++) {
    const current = line[d + 1];
    if (!current) continue;
    flags[0] |= 1 << d;
    if (current >= initial) continue;
    flags[1] |= 1 << d;
    const price = money(current);
    rules.forEach(({ ceiling, fee, policy }, i) => {
      const allowed = policy.permits(price);
      assert.equal(allowed, current + fee <= ceiling);
      assert.equal(
        allowed,
        policy.verify(price, {
          currency: "MYR",
          quantity: 1,
          available: true,
          price,
          extra: money(fee),
          total: money(current + fee),
        }),
      );
      if (allowed) flags[i + 2] |= 1 << d;
    });
  }
  return flags;
}
function extract(month) {
  const { lines } = source(month, pins[month]);
  assert.equal(lines.length, size);
  const bytes = Buffer.alloc(size * 16);
  lines.forEach((line, i) =>
    encode(line).forEach((mask, k) => bytes.writeUInt16LE(mask, 16 * i + k * 2)),
  );
  return deflateSync(bytes, { level: 9 }).toString("base64");
}
function unpack(panels) {
  assert.deepEqual(Object.keys(panels), months);
  const hashes = [],
    data = {};
  for (const month of months) {
    const bytes = inflateSync(Buffer.from(panels[month], "base64"), { maxOutputLength: 16 * size });
    assert.equal(bytes.length, 16 * size);
    hashes.push([month, pins[month], sha(bytes)]);
    data[month] = range(size).map((i) => {
      const flags = range(8).map((k) => bytes.readUInt16LE(16 * i + 2 * k));
      assert.ok(flags[0] < 1 << days && !(flags[1] & ~flags[0]));
      for (let k = 2; k < 8; k++) {
        assert.equal(flags[k] & ~flags[k % 2 ? k - 1 : 1], 0);
        if (k >= 4) assert.equal(flags[k] & ~flags[k - 2], 0);
      }
      return flags;
    });
  }
  const digest = sha(JSON.stringify(hashes));
  assert.equal(digest, pin);
  return data;
}
function capture() {
  return Object.fromEntries(months.map((m) => [m, extract(m)]));
}
function event(seen, actual) {
  assert.ok(Number.isInteger(actual) && actual >= 0 && actual < 1 << days && !(actual & ~seen));
  if (!actual) return { start: -1, end: -1, loose: false, strict: false, window: 0 };
  let start = 0;
  while (!bit(actual, start)) start++;
  let end = start;
  while (bit(actual, end)) end++;
  const loose = end < days && bit(seen, end),
    strict = loose && !(~seen & ((1 << start) - 1));
  return { start, end, strict, loose, window: (1 << end) - (1 << start) };
}
function scenario(flags, p, fee) {
  const k = 2 + 2 * pct.indexOf(p);
  assert.ok(k >= 2 && fees.includes(fee));
  const [seen, drop] = flags;
  const zero = flags[k],
    estimate = flags[k + 1];
  // Actual cost is a separate synthetic outcome. A shop can provide the
  // current unavoidable fee, without disclosing future eligibility to the queue.
  const actual =
    fee === "free" ? zero : fee === "fixed" ? estimate : estimate | (zero & exemptions);
  let current = 0;
  for (let day = 1; day <= days; day++) {
    const noFee = fee === "free" || (fee === "waiver" && waived.includes(day));
    if (bit(noFee ? zero : estimate, day - 1)) current |= 1 << (day - 1);
  }
  assert.equal(actual, current);
  return { drop, zero, estimate, current, actual, ...event(seen, actual) };
}
function order(month, seed, n = size) {
  const ids = range(n).map((i) => i + 1);
  if (!seed) return ids;
  return ids
    .map((id) => [sha("patience/target/v1/" + month + "/" + seed + "/" + id), id])
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map((x) => x[1]);
}

function run(rows, approved, mode, cap = limit) {
  assert.ok(strategies.includes(mode));
  const watch = queue(approved),
    previous = new Set();
  const found = new Int16Array(rows.length).fill(-1);
  let checks = 0;
  for (let d = 0; d < days; d++) {
    const eligible = new Set();
    for (let i = 0; i < rows.length; i++)
      if (found[i] < 0 && bit(rows[i][mode], d)) eligible.add(i + 1);
    const picks = watch.prioritize(eligible, cap, previous);
    assert.ok(picks.length <= cap && new Set(picks).size === picks.length);
    for (const id of eligible) previous.add(id);
    for (const id of picks) {
      checks++;
      assert.ok(eligible.has(id) && found[id - 1] === -1);
      if (bit(rows[id - 1].actual, d)) {
        found[id - 1] = d;
        assert.ok(watch.remove(id));
      }
    }
  }
  return { found, checks };
}
function metrics(r, d) {
  const any = d >= 0;
  const hit = any && r.loose && d >= r.start && d < r.end;
  const oneDay = r.end === r.start + 1;
  return {
    any,
    within: hit && r.strict,
    same: hit && r.strict && d === r.start,
    one: hit && r.strict && oneDay,
    withGaps: hit,
    sameWithGaps: hit && d === r.start,
    oneWithGaps: hit && oneDay,
  };
}
function score(rows, trial, reference, mode) {
  const totals = { checks: trial.checks, hiddenAny: 0, hiddenWithin: 0, hiddenOne: 0 };
  const gain = {},
    loss = {};
  rows.forEach((r, i) => {
    if (r.actual && !(r.actual & r[mode])) totals.hiddenAny++;
    if (r.strict && !(r.window & r[mode])) {
      totals.hiddenWithin++;
      if (r.end === r.start + 1) totals.hiddenOne++;
    }
    const hit = metrics(r, trial.found[i]),
      baseline = metrics(r, reference.found[i]);
    for (const k of Object.keys(hit)) {
      totals[k] = (totals[k] || 0) + Number(hit[k]);
      gain[k] = (gain[k] || 0) + Number(hit[k] && !baseline[k]);
      loss[k] = (loss[k] || 0) + Number(!hit[k] && baseline[k]);
    }
  });
  totals.failed = totals.checks - totals.any;
  assert.ok(
    totals.failed >= 0 && totals.within <= totals.withGaps && totals.withGaps <= totals.any,
  );
  if (mode === "current") assert.equal(totals.failed, 0);
  if (mode !== "estimate") assert.equal(totals.hiddenAny + totals.hiddenWithin, 0);
  return { ...totals, gain, loss };
}
function study(rows, approved) {
  const trials = {};
  for (const mode of strategies) {
    const result = run(rows, approved, mode);
    trials[mode] = result;
  }
  const counts = {};
  rows.forEach((r) => {
    const label = metrics(r, r.start);
    for (const k of ["any", "within", "one", "withGaps", "oneWithGaps"])
      counts[k] = (counts[k] || 0) + Number(label[k]);
  });
  const runs = Object.fromEntries(
    strategies.map((mode) => [mode, score(rows, trials[mode], trials.drop, mode)]),
  );
  const againstZero = {};
  for (const mode of ["estimate", "current"]) {
    const { gain, loss } = score(rows, trials[mode], trials.zero, mode);
    againstZero[mode] = { gain, loss };
  }
  return { counts, runs, againstZero };
}
function pool(rows) {
  if (typeof rows[0] === "number") return rows.reduce((a, b) => a + b, 0);
  return Object.fromEntries(Object.keys(rows[0]).map((k) => [k, pool(rows.map((r) => r[k]))]));
}
function build(panels) {
  const data = unpack(panels);
  const monthly = {},
    totals = {},
    seeds = range(iterations).map((i) => i + 1);
  const orders = Object.fromEntries(
    months.map((m) => [m, range(iterations + 1).map((i) => order(m, i))]),
  );
  for (const p of pct) {
    const combined = (totals[p] = {});
    for (const fee of fees) {
      const byMonth = {};
      const shuffled = seeds.map(() => []);
      for (const m of months) {
        const rows = data[m].map((flags) => scenario(flags, p, fee));
        byMonth[m] = study(rows, orders[m][0]);
        if (p === 10) {
          for (const seed of seeds) {
            const runs = {};
            for (const mode of strategies) {
              const trial = run(rows, orders[m][seed], mode);
              let any = 0,
                within = 0,
                one = 0;
              trial.found.forEach((d, i) => {
                const result = metrics(rows[i], d);
                any += Number(result.any);
                within += Number(result.within);
                one += Number(result.one);
              });
              runs[mode] = { checks: trial.checks, any, within, one };
            }
            shuffled[seed - 1].push(runs);
          }
        }
      }
      combined[fee] = pool(Object.values(byMonth));
      if (p === 10) combined[fee].orders = shuffled.map(pool);
      monthly[p + "_" + fee] = byMonth;
    }
  }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    pins,
    pin,
    days,
    size,
    limit,
    waived,
    seeds,
    totals,
    monthly,
    panels,
  };
}
if (require.main === module) {
  const action = process.argv[2] ?? "--check";
  assert.ok(["--check", "--record", "--replay"].includes(action) && process.argv.length <= 3);
  const saved = action === "--record" ? null : JSON.parse(fs.readFileSync(out));
  const data = build(action === "--check" ? saved.panels : capture());
  if (action === "--record") fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  else {
    if (action === "--replay") unpack(saved.panels);
    assert.deepEqual({ ...data, panels: null }, { ...saved, panels: null });
  }
  for (const fee of fees) {
    const t = data.totals[10][fee];
    console.log(
      fee,
      t.counts,
      strategies.map((mode) => t.runs[mode].one),
    );
  }
}
module.exports = {
  capture,
  unpack,
  encode,
  terms,
  out,
  event,
  scenario,
  order,
  run,
  metrics,
  study,
  build,
};
