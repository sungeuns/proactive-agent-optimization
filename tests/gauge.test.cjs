"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { analyze } = require("../tools/gauge.cjs");

const cli = require.resolve("../tools/gauge.cjs");
const sample = require.resolve("../examples/gauge/quotes.json");
const raw = fs.readFileSync(sample, "utf8");
const text = (...frames) => JSON.stringify({ frames });
const row = (api, method = api, group = 0) => [api, method, group];
const frame = (...rows) => [rows];
const first = frame(row(10001));

test("Two zones and independent scenarios give the hand-counted merchant comparison", () => {
  const r = analyze(raw, 10000);
  const { policies, ...summary } = r;
  assert.deepEqual(summary, {
    budget: 10000,
    frames: 6,
    zones: 2,
    items: 4,
    cases: 40,
    changes: 10,
    entries: 7,
    methodMismatches: 3,
    baselineMismatches: 0,
  });
  for (const [name, probes, flagged, found, extra, entriesFound] of [
    ["one", 10, 8, 5, 3, 2],
    ["byClass", 20, 12, 7, 5, 4],
    ["sweep", 40, 9, 8, 1, 5],
    ["api", 40, 10, 10, 0, 7],
  ]) {
    assert.deepEqual(policies[name], {
      probes,
      flagged,
      found,
      missed: 10 - found,
      extra,
      entriesFound,
      entriesMissed: 7 - entriesFound,
      entryRate: entriesFound / 7,
    });
  }
});

test("Always compare with initial API. Entry coverage does not imply an accurate amount", () => {
  const original = frame(row(10001, 9999));
  const same = frame(row(10001));
  const cut = frame(row(10000, 10002));
  const report = analyze(text(original, cut, cut, same), 10000);
  assert.equal(report.changes, 2);
  assert.equal(report.entries, 2);
  assert.equal(report.baselineMismatches, 1);
  assert.equal(report.methodMismatches, 2);
  assert.equal(report.policies.sweep.entryRate, 1);
  assert.equal(report.policies.sweep.extra, 0);
  const equal = analyze(text(cut, cut), 10000);
  for (const p of Object.values(equal.policies)) assert.equal(p.entryRate, null);
  assert.equal(equal.policies.sweep.extra, 1);
  assert.equal(analyze(text(first, frame(row(0))), 0).entries, 1);
  assert.equal(analyze(text(first, frame(row(1))), 10001).entries, 0);
});

test("Current class membership, private order and zone isolation determine the first API probes", () => {
  const initial = [first[0][0], row(10002), row(10003)];
  const a = [row(10001), row(10002), row(9999, 10003, 1)];
  const b = [row(10001), row(10002), row(9999)];
  const r = analyze(text([initial, initial], [a, b]), 10000);
  assert.equal(r.policies.one.found, 0);
  assert.equal(r.policies.byClass.probes, 3);
  assert.equal(r.policies.byClass.found, 1);
  assert.equal(r.policies.byClass.extra, 2);
  assert.equal(r.policies.byClass.entriesMissed, 1);
  assert.equal(r.policies.sweep.found, 1);
  assert.equal(r.policies.sweep.extra, 0);
});

test("Exhaust all 256 subsets of four independently changing API and seller slots", () => {
  const slots = [0, 1, 2, 3];
  const indices = (mask) => slots.filter((i) => mask & (1 << i));
  for (let api = 0; api < 16; api++)
    for (let seller = 0; seller < 16; seller++) {
      const quote = (i) => row(api & (1 << i) ? 0 : 1, seller & (1 << i) ? 0 : 1, i % 2);
      const r = analyze(
        text(frame(...slots.map((i) => row(1, 1, i % 2))), frame(...slots.map(quote))),
        0,
      );
      assert.equal(r.methodMismatches, indices(api ^ seller).length);
      for (const [name, flagged] of Object.entries({
        one: api & 1 ? 15 : 0,
        byClass: api & 3 ? 15 : 0,
        sweep: seller,
        api,
      })) {
        const p = r.policies[name];
        assert.equal(p.flagged, indices(flagged).length);
        assert.equal(p.found, indices(api & flagged).length);
        assert.equal(p.extra, indices(flagged & ~api).length);
        assert.equal(p.missed, indices(api & ~flagged).length);
        assert.equal(p.entriesFound, p.found);
        assert.equal(p.entriesMissed, p.missed);
      }
    }
});

test("Ragged shapes, extra labels, duplicate keys and coercible numeric spellings are refused", () => {
  const ok = text(first, first);
  for (const value of [
    undefined,
    null,
    [],
    {},
    "\uFEFF" + ok,
    "",
    "{}",
    "null",
    text(first),
    text([], []),
    text([[]], [[]]),
    text(first, [...first, ...first]),
    text(first, frame(row(1), row(2))),
    text(first, frame([10001, 10001])),
    text(first, frame([...row(1), 1])),
    text(first, frame(row(1, 1, 100))),
    text(first, frame(row(1, null))),
    text(...Array(101).fill(first)),
    text(...Array(2).fill(Array(9).fill(first[0]))),
    text(...Array(2).fill(frame(...Array(101).fill(row(1))))),
    '{"frames":[],' + ok.slice(1),
    '{"operator":"DO_NOT_ECHO",' + ok.slice(1),
    '{"frames":["DO_NOT_ECHO",',
    ...["1e4", "10001.00000000000001", "-0", "-1", "1000000000000", "true", "null", '"10001"'].map(
      (x) => ok.replace("10001", x),
    ),
    " ".repeat(8000000) + ok,
  ])
    assert.throws(() => analyze(value, 1), /^Error: 입력 형식/);
  for (const budget of [undefined, NaN, Infinity, -0, -1, "10000", 1.5, null, 1e12, true]) {
    assert.throws(() => analyze(ok, budget), /비교 한도/);
  }
});

test("Largest compact rectangular report and browser-only execution need no runtime dependencies", () => {
  const high = 999999999999;
  const cap = frame(...Array.from({ length: 100 }, (_, i) => row(high, high, i)));
  const full = text(...Array(100).fill(Array(8).fill(cap[0])));
  const r = analyze(full, high);
  assert.equal(r.cases, 79200);
  assert.equal(r.policies.byClass.probes, 79200);
  assert.equal(r.policies.sweep.extra, 0);
  const browser = {};
  vm.runInNewContext(fs.readFileSync(cli, "utf8"), browser);
  assert.deepEqual(Object.keys(browser), ["Gauge"]);
  assert.equal(
    JSON.stringify(browser.Gauge.analyze(raw, 10000)),
    JSON.stringify(analyze(raw, 10000)),
  );
});

test("CLI requires local approval, emits only counts, and keeps invalid input out of diagnostics", (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "gauge-cli-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const invalid = path.join(dir, "DO_NOT_ECHO");
  fs.writeFileSync(invalid, '{"frames":["DO_NOT_ECHO",');
  const link = path.join(dir, "link");
  fs.symlinkSync(sample, link);
  function run(...args) {
    const files = ["out", "err"].map((name) => path.join(dir, name));
    const fds = files.map((file) => fs.openSync(file, "w", 0o600));
    try {
      const result = spawnSync(process.execPath, [cli, ...args], {
        cwd: dir,
        env: {},
        stdio: ["ignore", ...fds],
        timeout: 5000,
      });
      assert.ifError(result.error);
      return [result.status, ...files.map((f) => fs.readFileSync(f, "utf8"))];
    } finally {
      for (const fd of fds) fs.closeSync(fd);
    }
  }
  const allow = "--allow-local";
  const [status, output, err] = run(allow, sample, "10000");
  assert.equal(status, 0);
  assert.equal(err, "");
  assert.deepEqual(JSON.parse(output), analyze(raw, 10000));
  assert.equal(fs.readFileSync(sample, "utf8"), raw);
  assert.match(run("--help")[1], /--allow-local/);
  for (const args of [
    [sample, "10000"],
    [allow, invalid, "10000"],
    [allow, link, "10000"],
    [allow, sample, "1e4"],
    [allow, sample, "010000"],
    [allow, sample, "10000", "DO_NOT_ECHO"],
  ]) {
    const [code, out, error] = run(...args);
    assert.equal(code, 1);
    assert.equal(out, "");
    assert.match(error, /분석 보류/);
    assert.doesNotMatch(error, /DO_NOT_ECHO/);
  }
});
