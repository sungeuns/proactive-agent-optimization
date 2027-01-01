"use strict";
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const cli = require.resolve("../docs/downloads/offerwatch_flight.js");
const { evaluate } = require(cli);

// Independently partition arrivals by removing a complete group at a time.
function check(times, wait, carts) {
  const pending = [...times].sort((a, b) => b - a);
  let reads = 1,
    queued = 0;
  while (pending.length) {
    const start = pending.pop(),
      width = wait * 1000;
    const group = [start];
    while (pending.at(-1) < start + width) group.push(pending.pop());
    reads++;
    queued += group.length * (start + width) - group.reduce((a, b) => a + b);
  }
  const input = times.map((t) => (t / 1000).toFixed(3)).join("\t");
  const result = evaluate(input, String(wait), String(carts));
  assert.deepEqual(result, {
    arrivals: times.length,
    wait_ms: wait,
    cart_checks: carts,
    reads_before: 1 + times.length,
    reads_after: reads,
    total_before: 1 + times.length + carts,
    total_after: reads + carts,
    queued_us: queued,
  });
  return result;
}

const sample = check([1000, 999, 0, 0, 2001], 1, 3);
assert.equal(sample.reads_after, 4);
assert.equal(sample.queued_us, 4001);
assert.equal(check([0, 0, 1], 0, 0).reads_after, 4);
assert.equal(check(Array(1000).fill(999999999), 1000, 1000).queued_us, 1e9);
for (const text of [
  "",
  " ",
  "00",
  ".5",
  "1.0001",
  "1e3",
  "-1",
  "1000000",
  "0 ".repeat(1001),
]) {
  assert.throws(() => evaluate(text, "1", "0"));
}

function run(input, ...args) {
  const result = spawnSync(process.execPath, [cli, ...args], {
    input,
    encoding: "utf8",
  });
  if (result.error) throw result.error;
  return result;
}
const ok = run("1 0.999\r\n0 0\t2.001", "1", "3");
assert.equal(ok.status, 0, ok.stderr);
assert.deepEqual(JSON.parse(ok.stdout), sample);
for (const args of [
  ["0", "1"],
  ["0", "1001", "0"],
  ["0", "1", "2"],
  ["0", "1.0", "0"],
  ["PRIVATE_INPUT", "1", "0"],
  ["0" + " ".repeat(24000), "0", "0"],
]) {
  const bad = run(...args);
  assert.equal(bad.status, 1);
  assert.equal(bad.stdout, "");
  assert.match(bad.stderr, /WAIT_MS/);
  assert(!bad.stderr.includes("PRIVATE_INPUT"));
}

const primary = ["postage", "price", "missed", "stable"];
const trials = ["first", "repeat"].flatMap((run) => {
  const trace = require("../results/measured/markup-flight-" + run + ".json");
  assert.equal(trace.run, run);
  assert.equal(trace.rows.length, 40);
  return primary.flatMap((name) => {
    const rows = trace.rows.filter((r) => r.name === name);
    assert.deepEqual(rows.map((r) => r.method).sort(), [
      "batch",
      "join",
      "solo",
      "version",
    ]);
    return rows.map(({ arrivals }) => {
      assert.equal(arrivals.length, 24);
      assert(arrivals.every((t) => Number.isSafeInteger(t) && t > 0));
      const first = Math.min(...arrivals);
      return arrivals.map((t) => t - first);
    });
  });
});
assert.equal(trials.length, 32);
const rows = [];
for (const scale of [1, 10, 100]) {
  for (const wait_ms of [0, 1, 2, 5, 10, 20, 50, 100]) {
    const row = {
      scale,
      wait_ms,
      trials: trials.length,
      reads: 0,
      with_carts: 0,
      tenfold: 0,
      queued_us: 0,
    };
    for (const offsets of trials) {
      const result = check(
        offsets.map((t) => t * scale),
        wait_ms,
        3,
      );
      row.reads += result.reads_after;
      row.with_carts += result.total_after;
      row.tenfold += Number(10 * result.reads_after <= 25);
      row.queued_us += result.queued_us;
    }
    rows.push(row);
  }
}
const plan = readFileSync(
  path.join(__dirname, "../research/markup-flight-window-plan.ko.md"),
);
const plan_sha256 = createHash("sha256").update(plan).digest("hex");
assert.deepEqual(require("../results/markup-flight-window.json"), {
  plan_sha256,
  rows,
});
console.log(
  "Verified CLI limits, half-open windows and 768 projections from 32 arrival traces.",
);
