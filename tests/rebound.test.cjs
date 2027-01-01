"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { schedule, simulate } = require("../tools/rebound.cjs");
const cli = require.resolve("../tools/rebound.cjs");
const example = require.resolve("../examples/rebound/prices.json");
const { totals } = require(example);

test("A later, higher total reaches the simulated buyer without a receipt or a published budget", () => {
  const input = Object.freeze([...totals]);
  assert.deepEqual(simulate(input, 1, 10000, [[1, 2]]), {
    sent: [0, 1],
    eligible: [1, 3, 4, 6],
    received: [0],
    first: null,
  });
  assert.deepEqual(simulate(input, 2, 10000, [[1, 2]]), {
    sent: [0, 1, 3, 6],
    eligible: [1, 3, 4, 6],
    received: [0, 3, 6],
    first: 3,
  });
  assert.equal(simulate(input, 2, 9999, [[1, 2]]).first, 6);
  assert.equal(simulate(input, 3, 10000, [[1, 3]]).first, 4);
  // Three eligible intervals starting from step 1 are blocked. The last
  // still-eligible tick is a repeated low and k=1 does not send again.
  assert.equal(simulate(input, 1, 10000, [[1, 5]]).first, null);
  assert.equal(
    simulate(input, 3, 10000, [
      [4, 6],
      [0, 3],
      [1, 4],
    ]).first,
    null,
  );
  assert.deepEqual(simulate(input, 2, 0).sent, simulate(input, 2, 10000, [[0, 6]]).sent);
});

test("Compare every length-six series over four symbols to a complete prefix count", () => {
  const symbols = [null, 0, 1, 2];
  for (let n = 0; n < 4096; n++) {
    const series = Array.from({ length: 6 }, (_, i) => symbols[(n >> (2 * i)) & 3]);
    for (let k = 1; k <= 4; k++) {
      const expected = [];
      for (let t = 0; t < series.length; t++) {
        const p = series[t];
        if (p !== null && series.slice(0, t).filter((x) => x !== null && x <= p).length < k)
          expected.push(t);
      }
      const actual = schedule(series, k);
      assert.deepEqual(actual, expected);
      for (let cap = 0; cap <= 2; cap++) {
        const earliest = series.flatMap((v, i) => (v !== null && v <= cap ? [i] : [])).slice(0, k);
        assert(earliest.every((i) => actual.includes(i)));
      }
    }
  }
});

test("Ties, free delivery, missing records, cohort boundary and the 64th opportunity", () => {
  assert.deepEqual(schedule([null, 0, 0, 0, 1, null], 2), [1, 2]);
  assert.deepEqual(schedule([null, null], 64), []);
  assert.deepEqual(schedule([], 1), []);
  assert.equal(simulate([0], 1, 0).first, 0);
  assert.equal(simulate([null, 0], 1, 0, [[1, 1]]).first, null);
  assert.equal(simulate([10, 10, 10], 2, 10, [[0, 1]]).first, null);
  assert.deepEqual(schedule([8, 12, 10, 9], 2), [0, 1, 2, 3]);
  assert.deepEqual(schedule([11, 9, 12, 11, 8], 2), [0, 1, 4]);
  assert.deepEqual(
    schedule(Array(100000).fill(999999999999), 64),
    Array.from({ length: 64 }, (_, i) => i),
  );
});

test("Bounds and integer syntax guard accidental interpretation as a valid price or blackout", () => {
  for (const k of [null, 0, -0, -1, 65, 1.5, Infinity, NaN, "2", true])
    assert.throws(() => schedule(totals, k));
  for (const bad of [-1, -0, false, 1.1, NaN, Infinity, "1", {}, [], undefined, 1e12]) {
    assert.throws(() => schedule([0, bad], 1));
    assert.throws(() => simulate([0], 1, bad));
  }
  for (const series of [null, 1, "12", {}, Array(2), Array(100001).fill(null)])
    assert.throws(() => schedule(series, 1));
  for (const gaps of [
    1,
    {},
    [1],
    [[0, 1, 2]],
    [[2, 1]],
    [[0, -1]],
    [[0, 7]],
    [[0, 1.5]],
    [[null, 1]],
    [[0, "1"]],
  ])
    assert.throws(() => simulate(totals, 2, 1, gaps));
});

test("Browser script agrees without Node, storage, timer or network globals", () => {
  const context = vm.createContext({});
  vm.runInContext(fs.readFileSync(cli, "utf8"), context);
  assert(Object.isFrozen(context.Rebound));
  const value = context.Rebound.simulate(totals, 2, 10000, [[1, 2]]);
  assert.deepEqual(JSON.parse(JSON.stringify(value)), simulate(totals, 2, 10000, [[1, 2]]));
});

test("Local CLI prints positions only and rejects malformed or private input without echo", (t) => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rebound-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const file = path.join(folder, "private-secret.json");
  function run(...args) {
    const paths = ["stdout", "stderr"].map((name) => path.join(folder, name));
    const files = paths.map((name) => fs.openSync(name, "w", 0o600));
    try {
      const child = spawnSync(process.execPath, [cli, ...args], {
        env: {},
        stdio: ["ignore", ...files],
        timeout: 5000,
      });
      assert.ifError(child.error);
      const [stdout, stderr] = paths.map((name) => fs.readFileSync(name, "utf8"));
      return { status: child.status, stdout, stderr };
    } finally {
      files.forEach((fd) => fs.closeSync(fd));
    }
  }
  assert.equal(run().status, 0);
  assert.match(run("--help").stdout, /--allow-local/);
  const ok = run("--allow-local", example, "2");
  assert.equal(ok.status, 0);
  assert.deepEqual(JSON.parse(ok.stdout), { depth: 2, ticks: 7, sent: [0, 1, 3, 6] });
  const rejected = (...args) => {
    const r = run(...args);
    assert.equal(r.status, 1);
    assert.equal(r.stdout, "");
    assert.doesNotMatch(r.stderr, /private|secret|\d{4}|node:/);
  };
  rejected(example, "2");
  rejected("--allow-local", example, "02");
  rejected("--allow-local", folder, "2");
  const link = path.join(folder, "link");
  fs.symlinkSync(example, link);
  rejected("--allow-local", link, "2");
  for (const raw of [
    '{"totals":[]}',
    '{"totals":[1e4]}',
    '{"totals":[1.00]}',
    '{"totals":[1],"totals":[2]}',
    '{"totals":[9999],"budget":10000}',
    '{"totals":["secret"]}',
    "invalid secret",
    Buffer.from([255]),
  ]) {
    fs.writeFileSync(file, raw);
    rejected("--allow-local", file, "2");
  }
});
