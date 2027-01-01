"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const lab = require("../tools/lantern_latch_pulse_spare.js");
const root = path.resolve(__dirname, "..");

function python(program) {
  return JSON.parse(
    execFileSync("python3", ["-B", "-c", program], {
      cwd: root,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
      maxBuffer: 8 * 1024 * 1024,
      timeout: 30000,
    }),
  );
}

const { model, texts, rows, demo } = python(`
import json
from tools import lantern_latch_pulse_spare_cli as cli
from tools import lantern_latch_pulse_spare_policy as policy
model = cli.load_model()
files = list(cli.examples())
rows, caps = cli.catalogs(files)
print(json.dumps(dict(model=model, texts=[f.decode() for f in files], rows=rows,
                      demo=policy.compare(rows, caps, model, 4))))
`);

test("browser globals and CommonJS match Python on all seven arms and trial numbers", () => {
  const sheets = texts.map((text, i) => {
    if (!(i % 2)) return text;
    const [header, ...products] = text.trimEnd().split("\n");
    return (
      "\uFEFF" +
      [header, ...products.reverse()].join("\r\n").replaceAll(",", "\t")
    );
  });
  assert.deepEqual(lab.fromTexts(sheets), rows);
  sheets.reverse();
  assert.deepEqual(lab.fromTexts(sheets), rows);
  assert.deepEqual(lab.compare(rows, model), demo);
  const context = vm.createContext({ TextEncoder, sheets, model });
  for (const filename of [
    "twin",
    "launch",
    "lantern_latch_feed",
    "lantern_latch_pulse_pool",
    "lantern_latch_pulse_tail",
    "lantern_latch_pulse_spare",
  ]) {
    vm.runInContext(
      fs.readFileSync(path.join(root, "tools", filename + ".js"), "utf8"),
      context,
    );
  }
  const report = vm.runInContext(
    "JSON.stringify(SpareLab.compare(SpareLab.fromTexts(sheets), model))",
    context,
  );
  assert.deepEqual(JSON.parse(report), demo);
  assert.doesNotMatch(report, /ITEM|2025-01-|101000/);
  const replay = vm.runInContext(
    "JSON.stringify(SpareLab.signals(SpareLab.fromTexts(sheets), model, 8, [8], [7, 10]))",
    context,
  );
  assert.deepEqual(
    JSON.parse(replay),
    lab.signals(rows, model, 8, [8], [7, 10]),
  );
});

test("all budgets match the Python policy on sparse and dense changes and variable failures", () => {
  const cases = python(`
import json, random
from tools import lantern_latch_pulse_spare_cli as cli
from tools import lantern_latch_pulse_spare_policy as policy
from tools.lantern_latch_pulse_spare import OPTIONAL
model = cli.load_model()
rng = random.Random(617182225)
cases = []
for i in range(18):
    rows = [[2, 19, 20, 21, 99, 100, 101, 2000, 100000000000, 999999999999]]
    caps = [v * 95 // 100 for v in rows[0]]
    for t in range(2, 26):
        row = rows[-1][:]
        for j, cap in enumerate(caps):
            if rng.randrange(18) < i:
                row[j] = max(1, rng.choice([cap * 9 // 10, cap * 95 // 100,
                                            cap - 1, cap, cap + 1, rows[0][j]]))
        rows.append(row)
    checks = []
    for budget in range(16):
        blocked = [t for t in OPTIONAL if rng.randrange(4) < (budget+i)%5]
        rng.shuffle(blocked)
        checks.append([budget, blocked, policy.compare(rows,caps,model,budget,blocked)])
    cases.append([rows, checks])
print(json.dumps(cases))
`);
  for (const [index, [catalog, checks]] of cases.entries()) {
    for (const [budget, blocked, expected] of checks) {
      const report = lab.compare(catalog, model, budget, blocked);
      assert.deepEqual(report, expected, "path " + index + " budget " + budget);
      const signals = lab.signals(catalog, model, budget, blocked, []);
      for (const arm of Object.values(signals)) {
        assert.deepEqual(arm, expected.arms.learned);
      }
      for (const arm of Object.values(report.arms)) {
        assert.ok(
          arm.found >= report.primary_found && arm.found <= report.oracle_found,
        );
        assert.equal(arm.found + arm.missed, report.episodes);
        assert.ok(arm.attempts <= budget);
      }
    }
  }
});

function flat() {
  return Array.from({ length: 25 }, () => Array(10).fill(100));
}

test("three signal formats agree with ab.tries on HTML and JSON under isolated and burst losses", () => {
  const fixtures = python(`
import json
from tools import lantern_latch_pulse_spare_cli as cli
from optional import lantern_latch_pulse_spare_ab as ab
model = cli.load_model()
hand = [[100] * 10 for _ in range(25)]
for i, times in enumerate(((8,10), (12,13), (17,18,19), (24,25))):
    for t in times:
        hand[t-1][i] = 85
fixtures = []
for rows, caps in (cli.catalogs(cli.examples()), (hand, [95] * 10)):
    catalog = ab.policy.Catalog(rows, caps)
    for missing in ([], [6,16], [9,12,17,18,25], list(range(10,15)), list(ab.policy.TICKS)):
        for blocked in ([], [8,10,12,19]):
            results = {}
            for kind in ab.EVIDENCE:
                frames = {fmt:{} for fmt in ab.FORMATS}
                for t in ab.policy.TICKS:
                    prev = None if kind == "current" else rows[t-2]
                    for fmt, cols, size in ab.table(t, rows[t-1], prev):
                        frames[fmt][t] = cols
                plans = [ab.tries(c,rows[4],caps,kind,missing,model) for c in frames.values()]
                assert plans[0] == plans[1]
                results[kind] = catalog.score(plans[0],blocked) | {"trials": list(plans[0])}
            fixtures.append([rows,blocked,missing,results])
print(json.dumps(fixtures))
`);
  for (const [catalog, blocked, missing, expected] of fixtures) {
    assert.deepEqual(
      lab.signals(catalog, model, 8, blocked, missing),
      expected,
    );
  }
});

test("loss of a signal leaves mandatory visits intact and differs from failed optional delivery", () => {
  const data = flat();
  for (const t of [8, 10]) data[t - 1][0] = 95;
  for (const t of [12, 13]) data[t - 1][1] = 95;
  for (const t of [17, 18, 19]) data[t - 1][2] = 95;
  const missing = [9, 12, 17, 18];
  const report = lab.signals(data, model, 15, [10], missing);
  assert.deepEqual(report.current.trials, [8, 13, 19]);
  assert.deepEqual(report.pair.trials, [8, 10]);
  assert.deepEqual(report.union.trials, [8, 10, 13, 19]);
  assert.equal(report.union.failures, 1);
  assert.equal(report.union.found, 3);
  assert.equal(report.union.early, 2);
  assert.equal(report.union.delay_sum, 1);
  const all = Array.from({ length: 20 }, (_, i) => i + 6);
  const primary = lab.compare(data, model).arms.primary;
  for (const arm of Object.values(lab.signals(data, model, 15, [], all))) {
    assert.deepEqual(arm, primary);
  }
});

test("signal loss mask uses unique absolute ticks 6 through 25", () => {
  for (const missing of [
    [5],
    [26],
    [7, 7],
    [6.1],
    ["7"],
    [true],
    new Array(2),
    null,
    "7",
  ]) {
    assert.throws(() => lab.signals(rows, model, 8, [], missing));
  }
  assert.throws(() => lab.signals(rows, model, 8, [7], [7]));
  assert.throws(() => lab.signals(rows, model, -1, [], [7]));
});

test("ended and simultaneous entries remain distinct, and an attempted failure costs one visit", () => {
  const data = flat();
  data[5][2] = 95; // gone by the primary check at 7
  for (const t of [8, 9, 10]) data[t - 1][0] = data[t - 1][1] = 95;
  data[11][0] = 95; // re-entry
  const report = lab.compare(data, model, 3, [8, 6]);
  assert.equal(report.episodes, 4);
  assert.equal(report.primary_found, 0);
  assert.equal(report.oracle_found, 3);
  assert.deepEqual(report.arms.first.trials, [6, 8, 12]);
  assert.deepEqual(report.arms.retry, {
    found: 2,
    missed: 2,
    early: 0,
    delay_sum: 2,
    attempts: 3,
    failures: 2,
    trials: [6, 8, 9],
  });
  const failed = lab.compare(data, model, 4, new Set([6, 8, 9]));
  assert.deepEqual(failed.arms.retry.trials, [6, 8, 9, 12]);
  assert.equal(failed.arms.retry.failures, 3);
  assert.equal(failed.arms.retry.found, 1);
  assert.equal(failed.oracle_found, 3);
});

test("a primary check clears retry, and a drop without a new crossing triggers only bell", () => {
  const data = flat();
  for (let i = 4; i < 25; i++) data[i][0] = 95; // already inside at registration
  data[5][1] = 95;
  data[8][0] = 94;
  const report = lab.compare(data, model, 4, [6]);
  assert.equal(report.episodes, 1);
  assert.equal(report.oracle_found, 0);
  assert.deepEqual(report.arms.retry.trials, [6]);
  assert.deepEqual(report.arms.bell.trials, [6, 9]);
  assert.deepEqual(report.arms.first.trials, [6]);
});

test("learned policy uses the discount band, tie tolerance and credits remaining", () => {
  const data = flat(),
    custom = structuredClone(model);
  data[5][0] = 95;
  data[5][1] = 90;
  data[5][2] = 85;
  data[7][3] = 95;
  custom.risks[0] = [0.1, 0.2, 0.4];
  custom.thresholds[0][2] = 0.7 + 5e-13;
  custom.risks[1] = [0.1, 0, 0];
  custom.thresholds[1][1] = 0.2;
  custom.thresholds[1][2] = 0.1;
  assert.deepEqual(lab.compare(data, custom, 2, [6]).arms.learned.trials, [6]);
  custom.thresholds[0][2] = 0.7 + 1e-11;
  assert.deepEqual(lab.compare(data, custom, 2, [6]).arms.learned.trials, [8]);
});

test("hold malformed catalogs, identity changes, duplicate times and unsafe totals", () => {
  const different = [...texts];
  different[4] = different[3];
  const changed = (fn) => texts.map((text, i) => (i === 0 ? fn(text) : text));
  for (const sheets of [
    texts.slice(1),
    [...texts, texts[0]],
    different,
    changed((s) => s.replace("ITEM01", "item01")),
    changed((s) => s.replace("ITEM01", "ITEM02")),
    changed((s) => s.replace("ITEM01", "NEWID")),
    changed((s) => s.replace("in_stock", "out_of_stock")),
    changed((s) =>
      s
        .replace("observed_at", "brand,observed_at")
        .replaceAll("in_stock,", "in_stock,new,"),
    ),
    changed((s) => s.replace("98000 KRW,KR:::3000 KRW", "1 KRW,KR:::0 KRW")),
    changed((s) => s.replace("98000 KRW", "999999999999 KRW")),
    changed((s) => s.replace("2025-01-01", "2025-01-02")),
    texts.map((s) => s.replace(/ITEM01.*\n/, "")),
    new Array(25),
  ])
    assert.throws(
      () => lab.fromTexts(sheets),
      (e) => !/ITEM|NEWID/.test(e.message),
    );
});

test("reject invalid budgets, unavailable primary checks, broken models and noninteger totals", () => {
  for (const budget of [-1, 16, 0.5, "4", true, null]) {
    assert.throws(() => lab.compare(rows, model, budget));
  }
  for (const blocked of [
    [7],
    [17],
    [18],
    [22],
    [25],
    [6, 6],
    ["6"],
    [5],
    [26],
    [6.1],
    null,
    "6",
  ]) {
    assert.throws(() => lab.compare(rows, model, 4, blocked));
  }
  for (const value of [1, 0, -1, 1.2, NaN, Infinity, "100", null, true, 1e12]) {
    const data = flat();
    data[0][0] = value;
    assert.throws(() => lab.compare(data, model));
  }
  for (const input of [
    new Array(25),
    rows.slice(1),
    rows.map((r) => r.slice(1)),
  ]) {
    assert.throws(() => lab.compare(input, model));
  }
  for (const broken of [
    null,
    {},
    { ...model, risks: [] },
    { ...model, thresholds: [] },
    { ...model, fixed: { 4: [6, 6, 7, 8] } },
  ]) {
    assert.throws(() => lab.compare(rows, broken));
  }
  const trial = lab.compare(rows, model).arms.fixed.trials;
  trial.length = 0;
  assert.deepEqual(lab.compare(rows, model), demo);
});
