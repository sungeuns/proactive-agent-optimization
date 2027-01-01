"use strict";

// Frozen additional months. Keep the original order, cost definitions and
// resource limits; assess each month before considering a pooled result.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { inflateSync, deflateSync } = require("node:zlib");
const { source } = require("./twin_queue.cjs");
const { pins } = require("./windowcap_transfer.cjs");
const { encode, scenario, order, run, metrics } = require("./patience_target.cjs");
const out = path.join(__dirname, "../results/patience-replica.json");
const months = ["2025-01", "2026-07"];
const goals = [10, 20],
  fees = ["free", "fixed", "waiver"];
const measures = ["within", "one", "any"];
const modes = ["drop", "zero", "current"];
const limits = [100, 1000];
const size = 10000;
const digest = "f3ed5b64a3f1ded5420d5e04c0cda61bf1ab898817d91bc0f4137f1ed61ef352";
const sha = (x) => createHash("sha256").update(x).digest("hex");

function capture() {
  const panels = {};
  for (const month of months) {
    const { lines } = source(month, pins[month]);
    assert.equal(lines.length, size);
    const raw = Buffer.alloc(size * 12);
    lines.forEach((line, i) => {
      const f = encode(line);
      [0, 1, 4, 5, 6, 7].forEach((k, j) => raw.writeUInt16LE(f[k], 12 * i + 2 * j));
    });
    panels[month] = deflateSync(raw, { level: 9 }).toString("base64");
  }
  return panels;
}
function unpack(panels) {
  assert.deepEqual(Object.keys(panels), months);
  const hashes = [],
    data = {};
  for (const m of months) {
    const raw = inflateSync(Buffer.from(panels[m], "base64"), { maxOutputLength: 12 * size });
    assert.equal(raw.length, 12 * size);
    hashes.push([m, pins[m], sha(raw)]);
    data[m] = Array.from({ length: size }, (_, i) => {
      const f = [];
      for (const [j, k] of [0, 1, 4, 5, 6, 7].entries()) f[k] = raw.readUInt16LE(12 * i + j * 2);
      assert.ok(f[0] < 1 << 14 && !(f[1] & ~f[0]));
      for (const [small, big] of [
        [4, 1],
        [5, 4],
        [6, 4],
        [7, 6],
        [7, 5],
      ])
        assert.equal(f[small] & ~f[big], 0);
      return f;
    });
  }
  assert.equal(sha(JSON.stringify(hashes)), digest);
  return data;
}
function pair(reference, test) {
  const compared = {};
  for (const metric of measures) {
    const before = reference[metric],
      after = test[metric];
    let both = 0;
    for (const id of before) if (after.has(id)) both++;
    compared[metric] = { both, gained: after.size - both, lost: before.size - both };
  }
  return compared;
}
function outcomes(rows, found) {
  const sets = Object.fromEntries(measures.map((k) => [k, new Set()]));
  rows.forEach((r, i) => {
    const d = found[i];
    if (d < 0) return;
    assert.ok(d < 14 && r.actual & (1 << d));
    const labels = metrics(r, d);
    for (const k of measures) if (labels[k]) sets[k].add(i);
  });
  return sets;
}
const sizes = (groups) => Object.fromEntries(measures.map((k) => [k, groups[k].size]));
function compare(rows, approved) {
  const counts = sizes(
    outcomes(
      rows,
      rows.map((r) => r.start),
    ),
  );
  const scores = {},
    hits = {},
    dailyCurrent = {};
  for (const cap of limits)
    for (const mode of modes) {
      const label = mode + cap;
      const trial = run(rows, approved, mode, cap);
      const groups = outcomes(rows, trial.found);
      hits[label] = groups;
      scores[label] = { checks: trial.checks, ...sizes(groups) };
      assert.ok(groups.any.size <= trial.checks && trial.checks <= 14 * cap);
      if (mode === "current") {
        assert.equal(groups.any.size, trial.checks);
        const use = Array(14).fill(0);
        for (const day of trial.found) if (day >= 0) use[day]++;
        assert.ok(use.every((n) => n <= cap));
        dailyCurrent[cap] = use;
      }
    }
  const paired = {};
  for (const reference of ["drop1000", "zero1000"]) {
    const alternatives = Object.keys(hits).filter((k) => k !== reference);
    paired[reference] = Object.fromEntries(
      alternatives.map((k) => [k, pair(hits[reference], hits[k])]),
    );
  }
  return { counts, scores, paired, dailyCurrent };
}
function decision(before, after) {
  const tenfold = after.checks > 0 && before.checks >= 10 * after.checks;
  const retained = measures.every((k) => after[k] >= before[k]);
  return {
    ratio: after.checks > 0 ? Number((before.checks / after.checks).toFixed(4)) : null,
    tenfold,
    retained,
    pass: tenfold && retained,
  };
}
function mark(data) {
  const { scores, paired } = data;
  const verdict = {};
  for (const [reference, alternatives] of Object.entries(paired)) {
    verdict[reference] = {};
    for (const [mode, info] of Object.entries(alternatives)) {
      for (const k of measures) {
        assert.equal(info[k].both + info[k].gained, scores[mode][k]);
        assert.equal(info[k].both + info[k].lost, scores[reference][k]);
      }
      verdict[reference][mode] = decision(scores[reference], scores[mode]);
    }
  }
  return { ...data, verdict };
}
function plus(x, y) {
  if (typeof x === "number") return x + y;
  if (Array.isArray(x)) return x.map((n, i) => n + y[i]);
  return Object.fromEntries(Object.keys(x).map((k) => [k, plus(x[k], y[k])]));
}
function build(panels) {
  const data = unpack(panels);
  const cells = {};
  for (const p of goals)
    for (const fee of fees) {
      const name = p + "_" + fee;
      const samples = months.map((m) =>
        compare(
          data[m].map((f) => scenario(f, p, fee)),
          order(m, 0),
        ),
      );
      const monthly = Object.fromEntries(months.map((m, i) => [m, mark(samples[i])]));
      const bothMonths = months.every((m) => monthly[m].verdict.drop1000.current100.pass);
      const bothAt1000 = months.every((m) => monthly[m].verdict.drop1000.current1000.pass);
      cells[name] = { monthly, pooled: mark(plus(...samples)), bothMonths, bothAt1000 };
    }
  return {
    source: "https://data.gov.my/data-catalogue/pricecatcher",
    license: "CC BY 4.0",
    sha256: Object.fromEntries(months.map((m) => [m, pins[m]])),
    digest,
    size,
    limits,
    cells,
    panels,
  };
}
if (require.main === module) {
  const cmd = process.argv[2] ?? "--check";
  assert.ok(process.argv.length <= 3 && ["--check", "--record", "--replay"].includes(cmd));
  const saved = cmd === "--record" ? null : JSON.parse(fs.readFileSync(out));
  const data = build(cmd === "--check" ? saved.panels : capture());
  if (cmd === "--record") fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  else {
    if (cmd === "--replay") unpack(saved.panels);
    assert.deepEqual({ ...data, panels: null }, { ...saved, panels: null });
  }
  for (const [name, v] of Object.entries(data.cells)) {
    console.log(name, ...months.map((m) => v.monthly[m].verdict.drop1000.current100));
  }
}
module.exports = { capture, unpack, out, pair, outcomes, compare, decision, build };
