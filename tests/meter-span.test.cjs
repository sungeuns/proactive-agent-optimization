"use strict";
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto"),
  { gzipSync } = require("node:zlib");
const test = require("node:test");
const S = require("../optional/meter_span.cjs");
const stored = require("../results/meter-span.json");
const bytes = (x) => Buffer.byteLength(JSON.stringify(x));
function compare(raw, result) {
  const s = JSON.stringify(raw);
  assert.equal(Buffer.byteLength(s), result.bytes);
  if (process.versions.zlib === stored.zlib)
    assert.equal(gzipSync(s, { level: 6 }).length, result.gzip);
}
test("Regenerate every source quote independently and round-trip both lossless archives", () => {
  S.check(stored);
  for (const [name, a] of Object.entries(stored.cases)) {
    const n = name === "crossing" ? 1 : 100,
      frames = name === "crossing" ? 512 : 2016;
    const pairs = Array.from({ length: n }, (_, i) => [10 + i, "S" + String(i).padStart(3, "0")]);
    const changes = [],
      history = [];
    for (let step = 0; step < frames; step++) {
      const seconds = 1800000000 + step * 300;
      const fee =
        name === "steady"
          ? 3000
          : name === "cycle"
            ? 1000 * (1 + (Math.trunc(step / 12) % 6))
            : step * 2;
      const amounts = pairs.map((_, id) =>
        step === 0
          ? 110000
          : name === "steady"
            ? 97000
            : name === "crossing"
              ? 99000 - step
              : 94000 + 1000 * ((id + Math.trunc(step / 36)) % 6),
      );
      const rows = amounts.map((x, i) => [pairs[i][1], String(x), String(step === 0 ? x : x + fee)]);
      history.push([step, seconds * 1000, (seconds + 300) * 1000, rows]);
      if (step < 2 || name === "crossing" || (name === "cycle" && step % 12 === 0))
        changes.push([step, fee, 100000, amounts]);
    }
    assert.equal(changes.length, a.transitions);
    const tape = S.archive(pairs, frames, changes);
    const separated = S.split(tape);
    assert.deepEqual(S.join(separated), tape);
    const hash = (x) => createHash("sha256").update(JSON.stringify(x)).digest("hex");
    assert.equal(hash(history), a.historyKey);
    assert.equal(hash(S.expand(tape)), a.historyKey);
    compare(history, a.full);
    compare(history.at(-1), a.current);
    compare(tape, a.changes);
    compare(separated, a.split);
  }
});
test("Opposing unit and delivered prices really retain each post-enrollment point", () => {
  const row = S.simulate("crossing", 1, 512);
  assert.equal(row.finalPoints, 511);
  assert.equal(row.peakPoints, row.issuedRows);
  assert.equal(row.kept.bytes, stored.cases.crossing.kept.bytes);
  assert.equal(row.stateKey, stored.cases.crossing.stateKey);
});
test("Repeated exact quotes stop after two and future rows never need the last price alone", () => {
  const steady = S.simulate("steady", 100, 120);
  assert.equal(steady.emissions, 2);
  assert.equal(steady.issuedRows, 200);
  assert.equal(steady.finalPoints, 200);
  assert(steady.peakBytes > steady.kept.bytes);
  const prefix = (p) =>
    [0, 1, 2].map((step) => [
      step,
      step,
      step + 1,
      [
        [
          "A",
          String(step === 0 ? 110 : step === 1 ? p : 99),
          String(step === 0 ? 110 : step === 1 ? p : 99),
        ],
      ],
    ]);
  const strong = prefix(90),
    weak = prefix(104);
  assert.deepEqual(strong.at(-1), weak.at(-1));
  const next = [["A", "100", "100"]];
  assert.deepEqual(S.oracle(strong, next), []);
  assert.deepEqual(S.oracle(weak, next), next);
  assert.equal(bytes(strong.at(-1)), bytes(weak.at(-1)));
});
test(
  "A short SQLite run stores the real resumed state using no shop or network",
  { skip: typeof process.getuid !== "function" || Number(process.versions.node.split(".")[0]) < 24 },
  () => {
    const simulated = S.simulate("cycle", 12, 40),
      db = S.disk("cycle", 12, 40);
    assert.equal(db.stateKey, simulated.stateKey);
    assert.equal(db.keptBytes, simulated.kept.bytes);
    assert.equal(db.points, simulated.finalPoints);
    assert(db.bytes >= db.keptBytes && db.peakBytes >= db.bytes);
  },
);
