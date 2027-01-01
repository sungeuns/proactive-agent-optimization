"use strict";

// Local, pinned PriceCatcher replay. Only aggregate counts leave this process.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const proof = require("../tools/catch-proof.js");
const root = path.resolve(__dirname, "..");
const result = path.join(root, "results/measured/catch-proof-retail.json");
const pin = "2dba9d71dde2ee502ff767d542fc6d21112e9ef4a0c3634ab1fafea9ab5097b4";
const sha = (data) => createHash("sha256").update(data).digest("hex");
const files = {
  "2026-02": "52930a276cec1df442336837fba4f28f7e110ca3df277d2f8067a72d5fa3afc4",
  "2026-12": "0e70f45cd89c62039b97fae25fbfffe75f40e8cfac4a8238492ccf1c86b111cf",
};
const calendar = Array.from({ length: 28 }, (_, i) => i + 1);
const methods = ["ends", "last2", "last7", "changes", "proof", "all"];
const tests = ["initial", "oneLess", "boundaries"];
const index = (names, fn) => Object.fromEntries(names.map((k) => [k, fn(k)]));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

function sources() {
  const names = [
    "research/catch-proof-retail-plan.ko.md",
    "research/catch-proof-retail-follow.ko.md",
    "tools/catch-proof.js",
    "tools/catch-proof-naver.js",
    "tools/twin.js",
    "tools/patience.js",
  ];
  const code = fs
    .readFileSync(__filename, "utf8")
    .replace(`const pin = "${pin}";`, "");
  return {
    analysis: sha(code),
    ...index(names, (f) => sha(fs.readFileSync(path.join(root, f)))),
  };
}

function read(month) {
  const file = "pricecatcher_" + month + ".csv";
  const raw = fs.readFileSync(
    path.join(root, "artifacts/prices-grocery", file),
  );
  assert.equal(sha(raw), files[month], file);
  const shops = new Map();
  const daily = Array(28).fill(0);
  const first = raw.indexOf(10);
  assert.equal(
    raw.toString("ascii", 0, first),
    "date,premise_code,item_code,price",
  );
  let ignored = 0;
  for (let start = first + 1; start < raw.length;) {
    const end = raw.indexOf(10, start);
    assert.ok(end > start);
    const m = /^(\d{4}-\d{2})-(\d\d),(\d+),(\d+),(\d+)(?:\.(\d{1,2}))?$/.exec(
      raw.toString("utf8", start, end),
    );
    assert.equal(m?.[1], month);
    start = end + 1;
    const day = Number(m[2]);
    assert.ok(day > 0 && day <= 31);
    if (day > 28) {
      ignored++;
      continue;
    }
    daily[day - 1]++;
    const cents = Number(m[5] + (m[6] || "").padEnd(2, "0"));
    assert.ok(Number.isSafeInteger(cents) && cents <= 2147483647);
    if (!shops.has(m[3])) shops.set(m[3], new Map());
    const items = shops.get(m[3]);
    if (!items.has(m[4])) items.set(m[4], new Int32Array(29));
    const row = items.get(m[4]);
    // 0 = absent, -1 = ambiguous/invalid, including duplicate equal prices.
    row[day] = row[day] || !cents ? -1 : cents;
  }
  return {
    shops,
    daily,
    ignored,
    rows: sum(daily) + ignored,
    sha256: files[month],
    url: "https://storage.data.gov.my/pricecatcher/" + file,
  };
}

function windows(daily) {
  const periods = [{ kind: "calendar", days: calendar }];
  const observed = calendar.filter((day) => daily[day - 1] > 0);
  if (observed.length === calendar.length) return periods;
  const runs = [];
  for (const day of observed) {
    if (runs.at(-1)?.at(-1) !== day - 1) runs.push([]);
    runs.at(-1).push(day);
  }
  for (const days of runs)
    if (days.length >= 2) periods.push({ kind: "continuous", days });
  if (observed.length >= 2) periods.push({ kind: "observed", days: observed });
  return periods;
}

// Scan forward in original observation order. Enrollment is not an entry.
// A later over-budget observation cancels even a previously valid entry.
function forward(prices, order, cap) {
  let inside = prices[0] <= cap;
  let at = null;
  for (const i of order) {
    if (prices[i] > cap) {
      at = null;
      inside = false;
    } else if (!inside) {
      at = i;
      inside = true;
    }
  }
  return at;
}

function metric() {
  return {
    match: 0,
    missed: 0,
    early: 0,
    late: 0,
    extra: 0,
    neither: 0,
    fresh: 0,
    freshMatch: 0,
    freshLost: 0,
    staleAsFresh: 0,
    extraFresh: 0,
  };
}

function score(counts, expected, got, cut) {
  if (expected === null) counts[got === null ? "neither" : "extra"]++;
  else if (got === null) counts.missed++;
  else if (got < expected) counts.early++;
  else if (got > expected) counts.late++;
  else counts.match++;
  if (expected !== null && expected >= cut) {
    counts.fresh++;
    if (got === null || got < cut) counts.freshLost++;
    if (got === expected) counts.freshMatch++;
  } else if (got !== null && got >= cut) {
    counts[expected === null ? "extraFresh" : "staleAsFresh"]++;
  }
}

function blank() {
  return {
    rows: 0,
    files: 0,
    allCapsCorrect: 0,
    activeCorrect: 0,
    tenfoldItems: 0,
    tenfoldWithEntry: 0,
    tenfoldStores: 0,
    ...index(tests, metric),
  };
}

function evaluate(stats, row, union) {
  const p = row.prices,
    n = p.length;
  const all = [...p.keys()];
  const ends = [0, n - 1];
  const plans = {
    ends,
    last2: all.filter((i) => !i || i >= n - 2),
    last7: all.filter((i) => !i || i >= n - 7),
    changes: all.filter((i) => !i || i === n - 1 || p[i] !== p[i - 1]),
    proof: row.keep,
    all,
  };
  const amounts = new Set(p);
  const caps = new Set(amounts);
  for (const price of amounts) if (price > 1n) caps.add(price - 1n);
  stats.probes += caps.size;
  if (p[0] > 1n) stats.oneLess++;
  if (row.bands.length) stats.withEntry++;
  // Validate every interval on its whole domain by requiring its endpoints
  // to be observed prices and checking both sides of all observed boundaries.
  let lo = p.at(-1);
  for (const band of row.bands) {
    assert.ok(band.lo === lo && amounts.has(band.hi) && band.hi > lo);
    assert.ok(row.keep.includes(band.at - 1) && row.keep.includes(band.at));
    lo = band.hi;
  }
  const truth = new Map([...caps].map((c) => [c, forward(p, all, c)]));
  for (const [cap, at] of truth) {
    const answer = proof.replay(row, cap);
    assert.equal(answer.all, at);
    assert.equal(answer.endPoints, forward(p, ends, cap));
  }
  for (const name of methods) {
    const keep = plans[name],
      counters = stats.methods[name];
    assert.equal(keep[0], 0);
    assert.equal(keep.at(-1), n - 1);
    let correct = true;
    counters.rows += keep.length;
    for (const [j, i] of keep.entries()) {
      assert.ok(Number.isInteger(i) && (!j || i > keep[j - 1]));
      union[name].add(i);
    }
    for (const [cap, at] of truth) {
      const actual = forward(p, keep, cap);
      if (actual !== at) correct = false;
      score(counters.boundaries, at, actual, n - 3);
      if (cap === p[0]) score(counters.initial, at, actual, n - 3);
      if (cap === p[0] - 1n) score(counters.oneLess, at, actual, n - 3);
    }
    if (correct) {
      counters.allCapsCorrect++;
      if (row.bands.length) counters.activeCorrect++;
      if (keep.length * 10 <= n) {
        counters.tenfoldItems++;
        if (row.bands.length) counters.tenfoldWithEntry++;
      }
    }
    if (!correct) union.inexact.add(name);
  }
}

const header =
  "Handle,Variant SKU,Published,Status,Variant Price,Variant Compare At Price," +
  "Option1 Name,Option1 Value,Variant Inventory Tracker,Variant Inventory Qty,Variant Requires Shipping";
function compare(batch, days, stats) {
  // Opaque, batch-local IDs. Neither store nor item codes reach the tool or result.
  const texts = days.map((day) =>
    [
      header,
      ...batch.map(({ values }, i) => {
        const n = values[day];
        const amount =
          Math.floor(n / 100) + "." + String(n % 100).padStart(2, "0");
        return `item-${i},SKU${i},true,active,${amount},,Title,Default Title,shopify,5,true`;
      }),
    ].join("\n"),
  );
  const report = proof.compare(texts, "shopify", "MYR", true);
  assert.equal(report.held, 0);
  assert.equal(report.rows.length, batch.length);
  assert.equal(new Set(report.rows.map((r) => r.id)).size, batch.length);
  for (const row of report.rows) {
    const i = Number(row.id.slice(3));
    assert.equal(row.id, "SKU" + i);
    const { values, union } = batch[i];
    assert.deepEqual(
      row.prices,
      days.map((day) => BigInt(values[day])),
    );
    evaluate(stats, row, union);
  }
}

function panel(shops, { kind, days }) {
  const sample = {
    kind,
    days,
    seen: 0,
    heldInvalid: 0,
    heldMissing: 0,
    eligible: 0,
    stores: 0,
  };
  const stats = {
    probes: 0,
    oneLess: 0,
    withEntry: 0,
    methods: index(methods, blank),
  };
  const unions = [];
  let batch = [];
  for (const items of shops.values()) {
    let union;
    for (const values of items.values()) {
      if (!days.some((d) => values[d])) continue;
      sample.seen++;
      if (days.some((d) => values[d] < 0)) sample.heldInvalid++;
      else if (days.some((d) => !values[d])) sample.heldMissing++;
      else {
        if (!union) {
          union = { ...index(methods, () => new Set()), inexact: new Set() };
          unions.push(union);
        }
        sample.eligible++;
        batch.push({ values, union });
        if (batch.length === 2000) {
          compare(batch, days, stats);
          batch = [];
        }
      }
    }
  }
  if (batch.length) compare(batch, days, stats);
  for (const union of unions) {
    sample.stores++;
    for (const name of methods) {
      const kept = union[name].size;
      stats.methods[name].files += kept;
      if (!union.inexact.has(name) && kept * 10 <= days.length)
        stats.methods[name].tenfoldStores++;
    }
  }
  sample.stats = sample.eligible ? stats : null;
  return sample;
}

function measure() {
  const data = index(Object.keys(files), (month) => {
    const { shops, ...meta } = read(month);
    return { ...meta, panels: windows(meta.daily).map((w) => panel(shops, w)) };
  });
  return {
    credit: "PriceCatcher, KPDN and DOSM, Malaysia. CC BY 4.0. Derived counts.",
    catalogue: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "https://creativecommons.org/licenses/by/4.0/",
    sources: sources(),
    data,
  };
}

module.exports = { measure };

function verifyPanel(sample) {
  const { days, seen, heldInvalid, heldMissing, eligible, stores, stats } =
    sample;
  assert.equal(seen, heldInvalid + heldMissing + eligible);
  assert.ok(stores <= eligible && !!stores === !!eligible);
  if (eligible === 0) return assert.equal(stats, null);
  const n = days.length;
  assert.ok(stats.probes >= eligible && stats.probes <= 2 * n * eligible);
  assert.ok(stats.oneLess <= eligible && stats.withEntry <= eligible);
  const full = stats.methods.all;
  assert.equal(full.rows, n * eligible);
  assert.equal(full.files, n * stores);
  assert.deepEqual(Object.keys(stats.methods), methods);
  for (const [name, method] of Object.entries(stats.methods)) {
    assert.ok(method.rows >= 2 * eligible && method.rows <= full.rows);
    assert.ok(method.files >= 2 * stores && method.files <= full.files);
    assert.ok(
      method.tenfoldItems <= method.allCapsCorrect &&
        method.tenfoldStores <= stores,
    );
    assert.ok(method.tenfoldWithEntry <= method.tenfoldItems);
    assert.ok(method.activeCorrect <= stats.withEntry);
    assert.equal(
      method.allCapsCorrect - method.activeCorrect,
      eligible - stats.withEntry,
    );
    if (n < 20) assert.equal(method.tenfoldItems + method.tenfoldStores, 0);
    for (const key of tests) {
      const v = method[key];
      const entries = v.match + v.missed + v.early + v.late;
      assert.equal(entries, full[key].match);
      assert.equal(
        entries + v.extra + v.neither,
        key === "boundaries"
          ? stats.probes
          : key === "initial"
            ? eligible
            : stats.oneLess,
      );
      assert.equal(v.fresh, full[key].fresh);
      assert.ok(v.freshMatch + v.freshLost <= v.fresh && v.fresh <= entries);
      assert.ok(v.staleAsFresh <= v.late && v.extraFresh <= v.extra);
      if (["all", "changes", "proof"].includes(name)) {
        assert.equal(v.missed + v.early + v.late + v.extra, 0);
        assert.equal(v.fresh, v.freshMatch);
        assert.equal(method.allCapsCorrect, eligible);
      }
    }
  }
}

function verify(result) {
  assert.deepEqual(result.sources, sources());
  assert.deepEqual(Object.keys(result.data), Object.keys(files));
  for (const [month, entry] of Object.entries(result.data)) {
    const { sha256, rows, ignored, daily, panels } = entry;
    assert.equal(sha256, files[month]);
    assert.equal(daily.length, 28);
    assert.equal(sum(daily) + ignored, rows);
    const expected = windows(daily);
    assert.deepEqual(
      panels.map(({ kind, days }) => ({ kind, days })),
      expected,
    );
    for (const sample of panels) {
      if (sample.days.some((d) => !daily[d - 1]))
        assert.equal(sample.eligible, 0);
      verifyPanel(sample);
    }
  }
}

// A synthetic store runs through the same CSV conversion even without raw data.
function selfTest() {
  const shops = new Map([
    [
      1,
      new Map([
        [1, [0, 1200, 1500, 1100, 1100, 1100, 1100]],
        [2, [0, 1, 1, 1, 1, 1, 1]],
        [3, [0, 2, 2, 0, 2, 2, 2]],
        [4, [0, -1, 3, 3, 3, 3, 3]],
      ]),
    ],
  ]);
  const sample = panel(shops, { kind: "example", days: [1, 2, 3, 4, 5, 6] });
  verifyPanel(sample);
  const { methods: m, oneLess } = sample.stats;
  assert.equal(sample.heldMissing, 1);
  assert.equal(sample.heldInvalid, 1);
  assert.equal(oneLess, 1);
  assert.equal(m.ends.initial.missed, 1);
  assert.equal(m.ends.oneLess.staleAsFresh, 1);
  assert.equal(m.proof.initial.match, 1);
  assert.equal(m.proof.files, 4);
  assert.equal(m.proof.rows, 6);
}

if (require.main === module) {
  const flags = process.argv.slice(2);
  assert.ok(
    !flags.length || (flags.length === 1 && flags[0] === "--replay"),
    "Usage: node optional/catch_proof_retail.cjs [--replay]",
  );
  selfTest();
  const raw = fs.readFileSync(result);
  assert.equal(sha(raw), pin, "Unexpected retail aggregate");
  const aggregate = JSON.parse(raw);
  verify(aggregate);
  if (flags.length) assert.deepEqual(measure(), aggregate);
  console.log(
    "catch-proof-retail OK",
    flags.length ? "raw replay" : "aggregate and synthetic replay",
  );
}
