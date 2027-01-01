"use strict";
// Synthetic fixed-cadence storage comparison. No network or WordPress processes.
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const M = require("../tools/meter.cjs");
const file = path.join(__dirname, "../results/meter-span.json");
const plan = path.join(__dirname, "../research/meter-span-plan.ko.md");
const pin = "bc0938337b263edd575431cbc6c46fb14359da56fbe82c0b492b1fb401c90852";
const digest = (raw) => createHash("sha256").update(raw).digest("hex");
const duration = 300000,
  start = 1800000000000;
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const cases = { steady: [100, 2016], cycle: [100, 2016], crossing: [1, 512] };
const at = (step) => start + step * duration;
function config(count) {
  return {
    scope,
    pairs: Array.from({ length: count }, (_, i) => [10 + i, "S" + String(i).padStart(3, "0")]),
    depth: 2,
    approved: true,
    duration,
  };
}
function frame(name, step, pairs) {
  const crossed = name === "crossing",
    dynamic = name === "cycle";
  const fee = crossed ? 2 * step : dynamic ? 1000 + 1000 * (Math.floor(step / 12) % 6) : 3000;
  const threshold = 100000;
  const products = pairs.map(([id, sku], i) => {
    const price = !step
      ? 110000
      : crossed
        ? 99000 - step
        : dynamic
          ? 94000 + 1000 * ((Math.floor(step / 36) + i) % 6)
          : 97000;
    return {
      id,
      sku,
      type: "simple",
      prices: {
        price: String(price),
        currency_code: "KRW",
        currency_minor_unit: 0,
        price_range: null,
      },
      on_sale: price < 110000,
      is_in_stock: true,
      is_purchasable: true,
      is_on_backorder: false,
      has_options: false,
    };
  });
  return { fee, threshold, products };
}
function rowSet(s) {
  return s.products.map(({ sku, prices: { price } }) => [
    sku,
    price,
    String(Number(price) + (Number(price) < s.threshold ? s.fee : 0)),
  ]);
}
const bytes = (value) => Buffer.byteLength(JSON.stringify(value));
function size(value) {
  const raw = JSON.stringify(value);
  return { bytes: Buffer.byteLength(raw), gzip: gzipSync(raw, { level: 6 }).length };
}
function pointCount(state) {
  return state.kept.reduce((sum, rows) => sum + rows.length, 0);
}
// Use the complete, chronological history even if an item was skipped earlier.
function oracle(history, rows) {
  if (!history.length) return [];
  return rows.filter(([, p, t], i) => {
    if (Number(p) >= Number(history[0][3][i][1])) return false;
    let dominated = 0;
    for (let j = 1; j < history.length; j++) {
      const old = history[j][3][i];
      if (Number(old[1]) <= Number(p) && Number(old[2]) <= Number(t) && ++dominated >= 2)
        return false;
    }
    return true;
  });
}
function compact(step, s) {
  return [step, s.fee, s.threshold, s.products.map((p) => Number(p.prices.price))];
}
function archive(pairs, length, changes) {
  return { scope, pairs, start, duration, length, depth: 2, changes };
}
function expand(tape) {
  let i = 0;
  return Array.from({ length: tape.length }, (_, step) => {
    if (tape.changes[i + 1]?.[0] === step) i++;
    const [, fee, threshold, prices] = tape.changes[i];
    const begin = tape.start + step * tape.duration;
    return [
      step,
      begin,
      begin + tape.duration,
      prices.map((p, j) => [tape.pairs[j][1], String(p), String(p + (p < threshold ? fee : 0))]),
    ];
  });
}
// Follow-up: store independent fee and price runs so a fee change does not
// repeatedly carry the same 100 prices. Both streams can be joined by step.
function split(tape) {
  const { changes, ...meta } = tape;
  const rates = [],
    prices = [];
  for (const [step, fee, threshold, row] of changes) {
    if (!rates.length || rates.at(-1)[1] !== fee || rates.at(-1)[2] !== threshold)
      rates.push([step, fee, threshold]);
    if (!prices.length || JSON.stringify(prices.at(-1)[1]) !== JSON.stringify(row))
      prices.push([step, row]);
  }
  return { ...meta, rates, prices };
}
function join({ rates, prices, ...meta }) {
  let r = 0,
    p = 0;
  const changes = [];
  for (let i = 0; i < meta.length; i++) {
    if (rates[r + 1]?.[0] === i) r++;
    if (prices[p + 1]?.[0] === i) p++;
    if (rates[r][0] === i || prices[p][0] === i)
      changes.push([i, rates[r][1], rates[r][2], prices[p][1]]);
  }
  return { ...meta, changes };
}
function simulate(name, count, length) {
  const cfg = config(count),
    history = [],
    changes = [];
  let state = M.start(cfg),
    file = null,
    last = null,
    emissions = 0,
    issuedRows = 0,
    peakPoints = 0,
    peakBytes = 0;
  for (let step = 0; step < length; step++) {
    const s = frame(name, step, cfg.pairs),
      rows = rowSet(s);
    const truth = oracle(history, rows);
    ({ state, file } = M.observe(state, s, at(step)));
    assert.deepEqual(file ? JSON.parse(file)[7] : [], truth);
    if (file) emissions++;
    issuedRows += truth.length;
    history.push([step, at(step), at(step + 1), rows]);
    const item = compact(step, s),
      key = JSON.stringify(item.slice(1));
    if (last !== key) changes.push(item);
    last = key;
    peakPoints = Math.max(peakPoints, pointCount(state));
    peakBytes = Math.max(peakBytes, bytes({ state, file }));
  }
  const tape = archive(cfg.pairs, length, changes);
  const separated = split(tape);
  assert.deepEqual(join(separated), tape);
  const ledger = JSON.stringify(history);
  assert(digest(JSON.stringify(expand(tape))) === digest(ledger));
  return {
    count,
    length,
    emissions,
    issuedRows,
    peakPoints,
    peakBytes,
    finalPoints: pointCount(state),
    stateKey: state.binding,
    historyKey: digest(ledger),
    transitions: changes.length,
    full: size(history),
    current: size(history.at(-1)),
    kept: size({ state, file }),
    changes: size(tape),
    split: size(separated),
  };
}
function build() {
  return {
    plan: digest(fs.readFileSync(plan)),
    zlib: process.versions.zlib,
    cases: Object.fromEntries(Object.entries(cases).map(([k, v]) => [k, simulate(k, ...v)])),
  };
}
function disk(name, count, length) {
  const root = fs.realpathSync(os.tmpdir());
  const tmp = fs.mkdtempSync(path.join(root, "meter-span-"));
  const folder = path.join(tmp, "private"),
    W = require("../tools/meter_watch.cjs");
  try {
    const { pairs } = config(count);
    const db = path.join(folder, "merchant.sqlite");
    let peakBytes = 0;
    for (let step = 0; step < length; step++) {
      const snapshot = () => JSON.stringify(frame(name, step, pairs));
      const result = W.run(
        step
          ? ["poll", folder]
          : [
              "start",
              folder,
              root,
              "shop",
              "winter",
              pairs.map(([id, sku]) => id + "=" + sku).join(","),
              "300",
              "2",
              "--approve",
            ],
        snapshot,
        () => at(step),
      );
      assert.equal(result.step, step);
      peakBytes = Math.max(peakBytes, fs.statSync(db).size);
    }
    const { state, file } = W.read(folder).record;
    assert.equal(state.step, length - 1);
    return {
      count,
      length,
      keptBytes: bytes({ state, file }),
      stateKey: state.binding,
      points: pointCount(state),
      bytes: fs.statSync(db).size,
      peakBytes,
    };
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}
function check(data) {
  assert.equal(data.plan, digest(fs.readFileSync(plan)));
  assert.deepEqual(Object.keys(data.cases), Object.keys(cases));
  for (const [name, [count, length]] of Object.entries(cases)) {
    const a = data.cases[name];
    assert.equal(a.count, count);
    assert.equal(a.length, length);
    assert(a.peakPoints >= a.finalPoints && a.peakBytes >= a.kept.bytes);
    assert(a.issuedRows >= a.peakPoints && a.issuedRows <= count * a.emissions);
    assert(a.transitions >= 2 && a.transitions <= length);
    assert.match(a.historyKey, /^[a-f0-9]{64}$/);
    assert.match(a.stateKey, /^[a-f0-9]{64}$/);
    for (const q of [a.full, a.kept, a.current, a.changes, a.split]) {
      assert(
        Number.isSafeInteger(q.bytes) && q.bytes > 0 && Number.isSafeInteger(q.gzip) && q.gzip > 0,
      );
    }
    const s = frame(name, length - 1, config(count).pairs);
    assert.equal(a.current.bytes, bytes([length - 1, at(length - 1), at(length), rowSet(s)]));
  }
  const { steady, crossing } = data.cases;
  assert.equal(steady.emissions, 2);
  assert.equal(steady.finalPoints, 200);
  assert.equal(crossing.emissions, 511);
  assert.equal(crossing.finalPoints, 511);
}
if (require.main === module) {
  const mode = process.argv[2];
  if (mode === "--record") {
    const result = build();
    check(result);
    fs.writeFileSync(file, JSON.stringify(result, null, 2) + "\n", { flag: "wx" });
  }
  const raw = fs.readFileSync(file);
  const stored = JSON.parse(raw);
  if (mode !== "--record") assert.equal(digest(raw), pin);
  check(stored);
  if (mode === "--replay") {
    const now = build();
    if (now.zlib !== stored.zlib) {
      console.warn("Different zlib. Verifying uncompressed measurements only.");
      for (const item of [stored, now]) {
        delete item.zlib;
        for (const c of Object.values(item.cases))
          for (const key of ["full", "kept", "current", "changes", "split"]) delete c[key].gzip;
      }
    }
    assert.deepEqual(now, stored);
  } else if (mode === "--disk") {
    for (const [k, [count, length]] of Object.entries(cases)) {
      const result = disk(k, count, length);
      assert.equal(result.stateKey, stored.cases[k].stateKey);
      assert.equal(result.keptBytes, stored.cases[k].kept.bytes);
      console.log(k, result);
    }
  } else assert([undefined, "--record"].includes(mode));
  console.log("Meter span", digest(raw));
}
module.exports = {
  config,
  frame,
  rowSet,
  oracle,
  compact,
  archive,
  expand,
  simulate,
  disk,
  check,
  split,
  join,
  build,
};
