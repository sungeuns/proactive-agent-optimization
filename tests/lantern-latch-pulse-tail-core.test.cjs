"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const lab = require("../tools/lantern_latch_pulse_tail.js");
const root = path.resolve(__dirname, "..");

function python(program, input = null) {
  return JSON.parse(
    execFileSync("python3", ["-B", "-c", program, JSON.stringify(input)], {
      cwd: root,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
      maxBuffer: 8 * 1024 * 1024,
      timeout: 30000,
    }),
  );
}

function crosscheck(cases) {
  const results = python(
    String.raw`
import json,sys
from tools import lantern_latch_pulse_tail_cli as cli

def compare(rows,caps,skip):
    names = [f"P{i:04d}" for i in range(len(caps))]
    budgets = {name:v for name,v in zip(names,caps,strict=True) if v is not None}
    def files():
        for t,values in enumerate(rows):
            yield ("id,price,shipping,availability,observed_at\n" + "".join(
                f"{name},{price} KRW,KR:::0 KRW,in_stock,2025-01-10T12:{t:02d}:00Z\n"
                for name,price in zip(names,values,strict=True)
            )).encode()
    return cli.compare(files(),budgets,skip)

print(json.dumps([compare(*case) for case in json.loads(sys.argv[1])]))
`,
    cases,
  );
  assert.equal(results.length, cases.length);
  cases.forEach((input, i) =>
    assert.deepEqual(lab.compute(...input), results[i], "Python case " + i),
  );
}

test("demo agrees with all Python arms and browser globals without a DOM", () => {
  const fixture = python(`
import json
from tools import lantern_latch_pulse_tail_cli as cli
print(json.dumps(dict(texts=[b.decode() for b in cli.examples()], report=cli.demo())))
`);
  const texts = fixture.texts.reverse();
  const rows = lab.fromTexts(texts);
  const caps = Array(4).fill(100000);
  const skip = [3, 2];
  assert.deepEqual(rows[0], [110000, 99000, 110000, 110000]);
  assert.deepEqual(lab.compute(rows, caps, skip), fixture.report);
  assert.deepEqual(skip, [3, 2]);
  const context = vm.createContext({ TextEncoder, texts, caps, skip });
  for (const filename of [
    "twin",
    "launch",
    "lantern_latch_feed",
    "lantern_latch_pulse_pool",
    "lantern_latch_pulse_tail",
  ]) {
    vm.runInContext(
      fs.readFileSync(path.join(root, "tools", filename + ".js"), "utf8"),
      context,
    );
  }
  const result = vm.runInContext(
    "JSON.stringify(TailLab.compute(TailLab.fromTexts(texts),caps,skip))",
    context,
  );
  assert.deepEqual(JSON.parse(result), fixture.report);
  assert.doesNotMatch(result, /BOOK|TEA|BAG|MUG|2025-01-|110000/);
});

test("every five-tick binary path and every omission pattern agree with Python", () => {
  const cases = [];
  for (let prices = 0; prices < 32; prices++) {
    const rows = Array.from({ length: 5 }, (_, i) => [
      100 + ((prices >> i) & 1),
    ]);
    for (let mask = 0; mask < 16; mask++) {
      cases.push([
        rows,
        [100],
        [2, 3, 4, 5].filter((i) => mask & (1 << (i - 2))),
      ]);
    }
  }
  crosscheck(cases);
});

test("large integer totals, multi-byte indices, mixed caps and the full gap", () => {
  const values = [
    1, 127, 128, 16383, 16384, 2097151, 2097152, 268435455, 268435456,
    34359738367, 34359738368, 999999999999,
  ];
  const caps = Array.from({ length: 131 }, (_, i) =>
    i % 6 === 0 ? null : values[i % values.length],
  );
  const rows = Array.from({ length: 33 }, (_, t) =>
    Array.from({ length: caps.length }, (_, i) =>
      t === 0
        ? 999999999999
        : t === 1
          ? 1
          : values[(5 * t + i) % values.length],
    ),
  );
  const skip = Array.from({ length: 31 }, (_, i) => i + 2);
  crosscheck([
    [rows, caps, skip],
    [rows, caps, []],
    [rows, caps, [2, 4, 5, 7, 8, 9, 22, 31, 32, 33]],
  ]);
  const long = lab.compute(
    [[101], ...Array.from({ length: 32 }, () => [100])],
    [100],
    skip,
  );
  assert.equal(long.arms.auto.delay_ticks_sum, 31);
  assert.equal(long.arms.tail32.exact_start, 1);
  assert.equal(long.arms.tail8.missed_open, 1);
});

test("a quiet pull still sends a request, proof and stamp, a skipped pull sends nothing", () => {
  const rows = [[101], [101], [102]];
  const report = lab.compute(rows, [100], [2]);
  const auto = report.arms.auto;
  assert.equal(auto.frames, 1);
  assert.equal(auto.payload_bytes, 6);
  assert.equal(auto.bytes, 22);
  assert.equal(auto.with64, 86);
  assert.equal(auto.dropped_bytes, 0);
  assert.equal(report.arms.direct.bytes, 0);
  assert.equal(report.arms.tail32.bytes, 0);
  assert.equal(lab.compute(rows, [100], [2, 3]).arms.auto.bytes, 0);
});

test("an unobserved expired entry is never credited or repeated", () => {
  const rows = [110, 98, 105, 99, 98, 97].map((price) => [price]);
  const report = lab.compute(rows, [100], [2, 3, 4]);
  assert.equal(report.episodes, 2);
  assert.equal(report.vanished_before_arrival, 1);
  for (const arm of Object.values(report.arms)) {
    assert.equal(arm.missed_expired, 1);
    assert.equal(arm.detected + arm.missed_open, 1);
  }
  assert.equal(report.arms.auto.exact_start, 1);
  assert.equal(report.arms.auto.delay_ticks_sum, 1);
  assert.equal(report.arms.current.detected, 1);
  assert.equal(report.arms.current.exact_start, 0);
  const guess = lab.compute([[110], [110], [99]], [100], [2]).arms.current;
  assert.equal(guess.optimistic_start, 1);
  assert.equal(guess.exact_start, 0);
});

test("local CSV/TSV reader checks complete identities, chronology and lexical item order", () => {
  const stamp = "2025-01-02T00:00:00+09:00";
  const early = "2025-01-01T23:59:59+09:00";
  const header = "id,price,shipping,availability,observed_at,brand\n";
  const first =
    header +
    "a,100 KRW,KR:::5 KRW,in_stock," +
    early +
    ",Shop\n" +
    "Z,300 KRW,KR:::10 KRW,in_stock," +
    early +
    ",Shop\n";
  const last =
    header +
    "Z,200 KRW,KR:::5 KRW,in_stock," +
    stamp +
    ",Shop\n" +
    "a,90 KRW,KR:::10 KRW,in_stock," +
    stamp +
    ",Shop\n";
  const texts = Object.freeze([last.replaceAll(",", "\t"), first]);
  assert.deepEqual(lab.fromTexts(texts), [
    [310, 105],
    [205, 100],
  ]);
  for (const bad of [
    first,
    last.replace("Shop", "Other"),
    last.replace("a,90", "m,90"),
    last.replace(stamp, early),
    last.replace("in_stock", "out_of_stock"),
    last.replace("KRW", "USD"),
  ]) {
    assert.throws(() => lab.fromTexts([first, bad]));
  }
  assert.throws(() => lab.fromTexts([first]));
});

test("bad prices, sparse arrays, missing budgets and impossible skips fail closed", () => {
  const rows = [[1], [2]];
  for (const value of [0, -1, 1.5, NaN, Infinity, 1e12, "2", true, undefined]) {
    assert.throws(() => lab.compute([[1], [value]], [1]));
    assert.throws(() => lab.compute(rows, [value]));
  }
  for (const caps of [[null], [], [1, 2], Array(1), {}, null])
    assert.throws(() => lab.compute(rows, caps));
  for (const bad of [
    [],
    [[1]],
    [[1], []],
    Array(2),
    Array(34).fill([1]),
    [Array(1), [1]],
  ]) {
    assert.throws(() => lab.compute(bad, [1]));
  }
  for (const skip of [[1], [3], ["2"], [2.1], [2, 2], {}, null])
    assert.throws(() => lab.compute(rows, [1], skip));
});
