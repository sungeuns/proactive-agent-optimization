"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const { audit } = require("../tools/basis.cjs");
const { fromCSV } = require("../tools/gauge.cjs");

const cli = require.resolve("../tools/basis.cjs");
const csv = require.resolve("../examples/gauge/quotes.csv");
const json = require.resolve("../examples/gauge/woocommerce.json");
const read = (file) => fs.readFileSync(file, "utf8");
const data = (...prices) =>
  JSON.stringify({ frames: prices.map((row) => [row.map((v) => [v, 0, 0])]) });

test("Charge the entire starting snapshot, each rotating sample and only unread fallback rows", () => {
  const raw = data(
    [101, 101, 101, 101],
    [100, 100, 100, 101],
    [101, 101, 100, 101],
    [101, 101, 101, 100],
  );
  const {
    policies: { one, guard, api },
    ...summary
  } = audit(raw, 100);
  assert.deepEqual(summary, {
    budget: 100,
    frames: 4,
    zones: 1,
    items: 4,
    cases: 12,
    entries: 5,
    baseline: 4,
    full: 16,
    groups: 3,
    divergent: 3,
  });
  assert.deepEqual(one, {
    probes: 3,
    fallback: 0,
    checks: 7,
    saved: 9,
    fallbacks: 0,
    disagreements: 0,
    mismatches: 3,
    entriesFound: 3,
    entriesMissed: 2,
    falseEntries: 1,
    entryRate: 3 / 5,
  });
  assert.deepEqual(guard, {
    probes: 6,
    fallback: 4,
    checks: 14,
    saved: 2,
    fallbacks: 2,
    disagreements: 2,
    mismatches: 1,
    entriesFound: 5,
    entriesMissed: 0,
    falseEntries: 1,
    entryRate: 1,
  });
  assert.equal(api.checks, 16);
  assert.equal(api.mismatches + api.entriesMissed + api.falseEntries + api.saved, 0);
});

test("Independently score every four-item cut, unchanged price, and surcharge combination", () => {
  for (let code = 0; code < 256; code++) {
    const values = [0, 1, 2, 3].map((i) => 99 + ((code >> (i * 2)) & 3));
    const result = audit(data([101, 101, 101, 101], values, values, values), 100);
    const changed = values.filter((v) => v !== values[0]).length;
    const eligible = values.filter((v) => v <= 100).length;
    assert.equal(result.entries, 3 * eligible);
    assert.equal(result.divergent, changed ? 3 : 0);
    for (const k of ["one", "guard", "api"]) {
      const p = result.policies[k];
      const full = k === "api" ? 3 : k === "guard" ? changed : 0;
      const partial = 3 - full;
      const probeWidth = k === "guard" ? 2 : 1;
      assert.equal(p.checks, 4 + 4 * full + partial * probeWidth);
      assert.equal(p.mismatches, partial * changed);
      assert.equal(p.entriesMissed, values[0] > 100 ? partial * eligible : 0);
      assert.equal(p.falseEntries, values[0] <= 100 ? partial * (4 - eligible) : 0);
      assert.equal(p.entriesFound + p.entriesMissed, result.entries);
      assert.equal(p.saved + p.checks, result.full);
      if (!eligible) assert.equal(p.entryRate, null);
    }
  }
});

test("Use current groups and per-item initial totals within each zone, even after reassignment", () => {
  const row = (v, k) => [v, 999, k];
  const frames = [
    [
      [row(8, 0), row(9, 1), row(11, 1)],
      [row(12, 0), row(13, 1), row(14, 1)],
    ],
    [
      [row(7, 0), row(8, 0), row(11, 1)],
      [row(10, 0), row(11, 0), row(12, 1)],
    ],
    [
      [row(6, 0), row(7, 0), row(9, 1)],
      [row(12, 0), row(13, 0), row(14, 1)],
    ],
  ];
  const report = audit(JSON.stringify({ frames }), 10);
  assert.equal(report.entries, 2);
  assert.equal(report.divergent, 0);
  assert.equal(report.groups, 8);
  assert.equal(report.policies.one.mismatches, 0);
  assert.equal(report.policies.one.entriesFound, 2);
  assert.equal(report.policies.one.checks, 14);
  assert.equal(report.policies.guard.checks, 18);
});

test("A zero charge is valid, impossible projections force a full group without clipping", () => {
  const max = 999999999999;
  for (const raw of [data([3, 4, 1], [0, 1, 1]), data([1, 2, max], [2, 3, max])]) {
    const { one, guard } = audit(raw, 0).policies;
    for (const p of [one, guard]) {
      assert.equal(p.fallbacks, 1);
      assert.equal(p.disagreements, 0);
      assert.equal(p.checks, 6);
      assert.equal(p.mismatches, 0);
      assert.equal(p.falseEntries + p.entriesMissed, 0);
    }
  }
});

test("Measured fixture keeps the cost of the first full round and charges mixed cells", () => {
  const r = audit(read(json), 10000);
  assert.deepEqual(
    [r.full, r.baseline, r.entries, r.groups, r.divergent],
    [2688, 192, 478, 104, 30],
  );
  const fields = ({
    checks,
    probes,
    fallback,
    fallbacks,
    mismatches,
    entriesFound,
    entriesMissed,
    falseEntries,
  }) => [
    checks,
    probes,
    fallback,
    fallbacks,
    mismatches,
    entriesFound,
    entriesMissed,
    falseEntries,
  ];
  assert.deepEqual(fields(r.policies.one), [296, 104, 0, 0, 282, 412, 66, 0]);
  assert.deepEqual(fields(r.policies.guard), [664, 208, 264, 12, 122, 460, 18, 0]);
  assert.deepEqual(fields(r.policies.api), [2688, 2496, 0, 0, 0, 478, 0, 0]);
});

test("Shared browser API processes approved CSV locally and reproduces aggregate JSON", () => {
  const context = vm.createContext({});
  vm.runInContext(read(require.resolve("../tools/gauge.cjs")), context);
  vm.runInContext(read(cli), context);
  const raw = context.Gauge.fromCSV(read(csv));
  const actual = JSON.parse(JSON.stringify(context.Basis.audit(raw, 10000)));
  assert.deepEqual(actual, audit(raw, 10000));
  assert.deepEqual([actual.groups, actual.divergent, actual.entries], [20, 5, 7]);
  assert.equal(actual.policies.one.entriesFound, 3);
  assert.equal(actual.policies.guard.entriesFound, 7);
  assert.equal(actual.policies.guard.fallbacks, 0);
  assert.equal(actual.policies.guard.checks, 48);
});

test("Validation rejects unsafe money, malformed rows, duplicate keys and private text", () => {
  const raw = data([1], [0]);
  for (const amount of [null, "1", NaN, 1e12, -0, 0.5]) assert.throws(() => audit(raw, amount));
  for (const bad of [
    raw.replace("[1,", "[1.0,"),
    raw.replace("[1,", "[1e0,"),
    raw.replace("{", '{"frames":[],'),
    raw.replace("[0,0,0]", "[0,0,100]"),
    raw.replace("[0,0,0]", "[]"),
    "private-merchant",
  ]) {
    assert.throws(
      () => audit(bad, 1),
      (e) => !e.message.includes("private-merchant"),
    );
  }
});

test("CLI takes only explicit local input and does not echo malformed data or paths", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "basis-private-"));
  const bad = path.join(dir, "private-merchant.json");
  const output = path.join(dir, "stdout");
  const errors = path.join(dir, "stderr");
  fs.writeFileSync(bad, "private-merchant");
  t.after(() => {
    for (const file of [bad, output, errors]) fs.unlinkSync(file);
    fs.rmdirSync(dir);
  });
  function run(...args) {
    const out = fs.openSync(output, "w", 0o600);
    const err = fs.openSync(errors, "w", 0o600);
    try {
      const result = spawnSync(process.execPath, [cli, ...args], {
        env: {},
        stdio: ["ignore", out, err],
        timeout: 5000,
      });
      assert.ifError(result.error);
      return { status: result.status, stdout: read(output), stderr: read(errors) };
    } finally {
      fs.closeSync(out);
      fs.closeSync(err);
    }
  }
  assert.match(run("--help").stdout, /--allow-local/);
  for (const args of [
    [csv, "10000"],
    ["--allow-local", dir, "1"],
    ["--allow-local", bad, "1"],
    ["--allow-local", csv, "1e4"],
  ]) {
    const result = run(...args);
    assert.equal(result.status, 1);
    assert.equal(result.stdout, "");
    assert.doesNotMatch(result.stderr, /private|merchant|quotes|1e4|node:/);
  }
  for (const [file, raw] of [
    [csv, fromCSV(read(csv))],
    [json, read(json)],
  ]) {
    const result = run("--allow-local", file, "10000");
    assert.equal(result.status, 0);
    assert.equal(result.stderr, "");
    assert.deepEqual(JSON.parse(result.stdout), audit(raw, 10000));
  }
});

test("Two-probe exceptions identify locations and decisions without prices or limits", () => {
  const { inspect } = require("../tools/basis.cjs");
  const { report, exceptions } = inspect(read(json), 10000);
  assert.deepEqual(report, audit(read(json), 10000));
  assert.deepEqual(exceptions.columns, [
    "round",
    "zone",
    "item",
    "shipping_class",
    "primary",
    "second",
    "reason",
  ]);
  assert.equal(exceptions.rows.length, 122);
  assert.equal(exceptions.rows.filter((r) => r.at(-1) === "missed").length, 18);
  assert.deepEqual(
    exceptions.rows.find((r) => r.at(-1) === "missed"),
    [7, 2, 24, 0, 2, 14, "missed"],
  );
  for (const [t, z, i, c, a, b, issue] of exceptions.rows) {
    assert(i !== a && i !== b && a !== b);
    assert([t, z, i, c, a, b].every((n) => Number.isInteger(n) && n >= 0 && n <= 48));
    assert(["amount", "missed"].includes(issue));
  }
  assert.deepEqual(inspect(data([101, 101, 101], [100, 100, 102]), 100).exceptions.rows, [
    [2, 1, 3, 0, 1, 2, "false"],
  ]);
  assert.deepEqual(inspect(fromCSV(read(csv)), 10000).exceptions.rows, []);
  assert.throws(() => inspect("{}", 1));
});
