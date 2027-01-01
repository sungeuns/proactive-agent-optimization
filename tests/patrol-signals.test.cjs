"use strict";
// Exercise the local report with only the shipped examples and temporary inputs.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createRequire } = require("node:module");
const vm = require("node:vm");
const { publish, replay, measure } = require("../tools/patrol_signals.cjs");
const { report } = require("../tools/patrol_report.cjs");

test("Public changes omit fees and unchanged frames, preserving revisions across stockouts", () => {
  const track = [[9, 71], [9, 71], [8, 71], [8, 72], null, null, [8, 2]];
  const events = publish(track);
  assert.deepEqual(events, [
    [1, 0, 9, true],
    [2, 2, 8, false],
    [3, 3, 8, true],
    [4, 4, null, true],
    [5, 6, 8, true],
  ]);
  assert.deepEqual(publish([[9, 3], [9, 3], [8, 3], [8, 4], null, null, [8, 0]]), events);
  const calls = [];
  const result = replay(events, 10, (i) => {
    calls.push(i);
    return track[i];
  });
  assert.deepEqual(calls, [0, 3, 6]);
  assert.deepEqual(result, { first: 6, checks: 3 });
  assert.deepEqual(replay(events, 7, assert.fail), { first: -1, checks: 0 });
});

test("A fee change above budget invalidates the cache, and a predicted fit still needs a quote", () => {
  const track = [
    [10, 4],
    [12, 0],
    [10, 0],
    [8, 1],
  ];
  assert.deepEqual(
    replay(publish(track), 10, (i) => track[i]),
    { first: 2, checks: 2 },
  );
  const discounted = [
    [9, 2],
    [8, 2],
    [7, 2],
  ];
  const calls = [];
  const result = replay(publish(discounted), 10, (i) => {
    calls.push(i);
    return i === 0 ? discounted[i] : [discounted[i][0], 3];
  });
  assert.deepEqual(calls, [0, 1, 2]);
  assert.deepEqual(result, { first: 2, checks: 3 });
});

test("Replay stops before quoting across gaps, duplicates, reversed steps or invalid revisions", () => {
  const first = [1, 0, 12, true],
    next = [2, 2, 11, false],
    last = [3, 4, 10, true];
  for (const events of [
    [],
    [next],
    [first, last],
    [first, next, next],
    [first, last, next],
    [first, next, [3, 1, 10, true]],
    [first, next, [3, 2, 10, true]],
    [[1, 1, 10, true]],
    [[1, 0, 10, false]],
    [[1, 0, 10, 1]],
    [first, [2, 288, 10, true]],
    [first, [2, 2, 12, false]],
    [first, [2, 2, null, false]],
    [
      [1, 0, null, true],
      [2, 1, 10, false],
    ],
    [[1, 0, 10, true, 0]],
    [[1, 0, 0, true]],
    [[1, 0, 9.5, true]],
  ]) {
    let called = false;
    assert.throws(() =>
      replay(events, 10, () => {
        called = true;
        return [10, 0];
      }),
    );
    assert.equal(called, false);
  }
});

test("Invalid prices, incomplete tracks and mismatched or missing quotes cannot imply free shipping", () => {
  const events = publish([
    [9, 1],
    [8, 0],
  ]);
  for (const budget of [0, 1e12, -1, 9.5, NaN, "10"]) {
    assert.throws(() => replay(events, budget, () => [9, 0]));
  }
  for (const q of [
    null,
    "?",
    [9, null],
    [9, -0],
    [9, -1],
    [9, "0"],
    [9, 0.1],
    [9, 1e12 - 9],
    [9],
    [9, 0, 0],
    [8, 0],
  ]) {
    assert.throws(() => replay(events, 10, () => q));
    if (q !== null && q[0] !== 8) assert.throws(() => publish([[9, 0], q]));
  }
  for (const t of [[], [null], Array(289).fill(null)]) assert.throws(() => publish(t));
  const full = Array.from({ length: 288 }, (_, i) => [10, (i % 2) + 1]);
  assert.deepEqual(
    replay(publish(full), 10, (i) => full[i]),
    { first: -1, checks: 288 },
  );
});

test("Every complete five-step history matches direct totals and independent checks per fee interval", () => {
  const states = [null, [1, 0], [1, 2], [2, 0], [2, 2]];
  for (let n = 0; n < 5 ** 5; n++) {
    const track = Array.from({ length: 5 }, (_, i) => states[Math.floor(n / 5 ** i) % 5]);
    const events = publish(track);
    for (let b = 1; b <= 4; b++) {
      const first = track.findIndex((q) => q && q[0] + q[1] <= b);
      // Before a hit, each consecutive in-stock interval with a fixed
      // shipping cost requires only the first affordable unit to be quoted.
      const expected = [];
      const end = first < 0 ? track.length : first;
      for (let i = 0; i < end;) {
        let j = i + 1;
        while (j < end && track[j]?.[1] === track[i]?.[1]) j++;
        const offset = track.slice(i, j).findIndex((q) => q && q[0] <= b);
        if (offset >= 0) expected.push(i + offset);
        i = j;
      }
      if (first >= 0) expected.push(first);
      const actual = [];
      const result = replay(events, b, (i) => {
        actual.push(i);
        return track[i];
      });
      assert.deepEqual(actual, expected);
      assert.deepEqual(result, { first, checks: expected.length });
    }
  }
});

test("Missing stock or fee anywhere holds out the entire item while a genuine relisting counts", () => {
  const frames = [
    [[9, 0], [8, 1], null, null],
    ["?", [8, null], null, null],
    [[9, 0], [8, 1], [10, 0], null],
  ];
  const { summary } = measure(frames, 10);
  assert.deepEqual(summary.tally, {
    start: 0,
    listed: 1,
    shipping: 0,
    unit: 0,
    both: 0,
    never: 1,
    unknown: 2,
  });
  assert.equal(summary.edits, 1);
  assert.equal(summary.known, 2);
  assert.deepEqual(summary.flag, { checks: 1, found: 1, timely: 1 });
});

const examples = [1, 2, 3].map((i) =>
  path.join(__dirname, "../examples/patrol/us-" + i + ".jsonl"),
);
// Run the trusted CLI entry point in process, without child processes or pipes.
function cli(...args) {
  const script = require.resolve("../tools/patrol_report.cjs");
  const load = createRequire(script);
  const proc = { argv: ["node", script, ...args], exitCode: 0 };
  const output = { stdout: "", stderr: "" };
  const main = { exports: {} };
  load.main = main;
  vm.runInNewContext(fs.readFileSync(script, "utf8"), {
    require: load,
    module: main,
    process: proc,
    TextDecoder,
    console: {
      log: (line) => {
        output.stdout += line + "\n";
      },
      error: (line) => {
        output.stderr += line + "\n";
      },
    },
  });
  return { ...output, status: proc.exitCode };
}

test("Shipped US examples give an aggregate-only report in supplied file order at exactly $20", () => {
  const args = ["usd", "20.00", ...examples];
  const expected = {
    version: "patrol-report-1",
    format: "usd",
    budgetMinor: 2000,
    counts: { regular: 11, sale: 2, unavailable: 2, unknown: 0, missingFee: 1 },
    size: 5,
    known: 4,
    steps: 3,
    firsts: 4,
    tally: { start: 1, listed: 1, shipping: 1, unit: 1, both: 0, never: 0, unknown: 1 },
    exits: 2,
    repeat: 1,
    anyBudget: 1,
    edits: 6,
    once: { checks: 4, found: 3, timely: 3 },
    changes: { checks: 4, found: 3, timely: 3 },
    complete: { checks: 4, found: 4, timely: 4 },
    flag: { checks: 5, found: 4, timely: 4 },
    best: { step: 2, checks: 4, found: 3, timely: 1 },
    cadence: {
      2: [
        { found: 3, timely: 2 },
        { found: 2, timely: 2 },
      ],
    },
  };
  assert.deepEqual(report(args), expected);
  const proc = cli(...args);
  assert.equal(proc.status, 0);
  assert.equal(proc.stderr, "");
  assert.deepEqual(JSON.parse(proc.stdout), expected);
  assert.equal(report(["usd", "20.00", ...examples.slice().reverse()]).tally.start, 3);
  assert.equal(report(["usd", "19.99", ...examples]).firsts, 2);
});

function temporary(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "patrol-test-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return path.join(dir, "PRIVATE-example");
}

test("Local won traces distinguish the two zones and reject overlapping observations", (t) => {
  const file = temporary(t);
  const trace = [
    "patrol-1",
    [
      [0, 1, [[9700, 301, 301]]],
      [2, 3, [[9700, 300, 301]]],
    ],
  ];
  fs.writeFileSync(file, JSON.stringify(trace));
  assert.equal(report(["special", "10000", file]).tally.shipping, 1);
  assert.equal(report(["default", "10000", file]).tally.never, 1);
  for (const b of ["0", "-1", "010000", "1e4", "10000.00", "1000000000000"]) {
    assert.throws(() => report(["special", b, file]));
  }
  trace[1][1][0] = 1;
  fs.writeFileSync(file, JSON.stringify(trace));
  assert.throws(() => report(["special", "10000", file]));
});

test("Local reports reject ambiguous files and budgets and leave no data on CLI failure", (t) => {
  const file = temporary(t);
  const [a, b] = examples;
  const check = (...files) => report(["usd", "20.00", ...files]);
  for (const raw of ["20", "20.0", "0.00", "-0.01", "020.00", "20.000", "20.00 USD", "1e2"]) {
    assert.throws(() => report(["usd", raw, a, b]));
  }
  assert.throws(() => report(["other", "100", a]));
  assert.throws(() => report(["default", "100", a, b]));
  for (const files of [[a], [a, a], [a, path.dirname(file)], [a, file]])
    assert.throws(() => check(...files));
  const failed = cli("usd", "20.00", a, file);
  assert.equal(failed.status, 1);
  assert.equal(failed.stdout, "");
  assert.match(failed.stderr, /분석 보류/);
  assert.doesNotMatch(failed.stderr, /PRIVATE|ENOENT|jsonl|shop.example/);
  fs.writeFileSync(file, "");
  assert.throws(() => check(a, file));
  const bytes = fs.readFileSync(b);
  bytes[bytes.indexOf("Stoneware")] = 255;
  fs.writeFileSync(file, bytes);
  assert.throws(() => check(a, file));
  fs.writeFileSync(file, fs.readFileSync(a));
  fs.linkSync(file, file + ".duplicate");
  assert.throws(() => check(file, file + ".duplicate"));
});
