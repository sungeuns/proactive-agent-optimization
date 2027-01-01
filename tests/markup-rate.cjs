// node tests/markup-rate.cjs
"use strict";
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const rate = require("../docs/markup-rate.js");
const published = require("../results/markup-versions.json").panels;
assert.deepEqual(Object.keys(rate.revisions), ["1", "2", "woo"]);
for (const [id, group] of Object.entries(rate.revisions)) {
  const { watches, policies } = published[id];
  const expected = { watches, eligible: policies.retry.eligible };
  for (const key of ["retry", "version", "version_lag"]) {
    const counts = policies[key];
    assert.equal(counts.eligible, expected.eligible);
    expected[key] = [counts.checks, counts.first_hit];
  }
  assert.deepEqual(group, expected);
}
const cli = path.resolve(__dirname, "../docs/downloads/offerwatch_rate.py");
function run(input, ...args) {
  const result = spawnSync("python3", ["-I", "-B", "-S", cli, ...args], {
    input,
    encoding: "utf8",
  });
  if (result.error) throw result.error;
  return result;
}
const { sample } = rate;
const header = sample.split("\n")[0];
function check(csv) {
  const bytes = Buffer.from(csv);
  const result = run(bytes);
  assert.equal(result.status, 0, result.stderr);
  const report = rate.analyze(bytes);
  assert.deepEqual(report, JSON.parse(result.stdout));
  assert(!result.stdout.includes("NOT_PUBLIC"));
  return report;
}

assert.equal(sample, run("", "--example-csv").stdout);
const demo = check(sample);
assert.deepEqual(demo, JSON.parse(run("", "--demo").stdout));
assert.deepEqual(
  check("\uFEFF" + sample.trimEnd().replaceAll("\n", "\r\n")),
  demo,
);
assert.equal(demo.quote_mismatches, 1);

// Waiting once for a lower fee rescues one watch. Assuming a high fee loses another.
const known = check(
  [
    header,
    "NOT_PUBLIC,2,0,100,101,0,120",
    "x,1,0,100,101,3,104",
    "NOT_PUBLIC,2,1,100,95,18,113",
    "NOT_PUBLIC,2,2,100,95,1,96",
    "x,1,1,100,95,6,99",
  ].join("\n"),
);
assert.deepEqual(known.current_vs_registered_gap, { gained: 1, lost: 1 });
assert.equal(known.policies.reserve.hits, 2);
assert.equal(known.policies.reserve.checks, 2);
assert.equal(known.policies.second.hits, 1);
assert.equal(known.policies.last_known.hits, 2);
assert.equal(known.policies.retry.checks, 3);
assert.equal(known.policies.retry.first_hit, 2);
assert.equal(Object.keys(known.policies).length, 14);
assert.equal(known.policies.unit_cache.hits, 1);
assert.equal(known.policies.version_once.hits, 1);
assert.deepEqual(known.policies.version_retry, known.policies.retry);
assert.deepEqual(known.policies.version, known.policies.retry);
assert.equal(known.policies.version_lag.hits, 2);
assert.equal(known.policies.version_lag.checks, 2);

// A repriced cart with the same quote can fool a cache. The lagged version
// sees enrollment first, then a different quote and can retry at the same price.
const repeated = check(
  [
    header,
    "a,2,0,100,101,0,101",
    "a,2,1,100,95,7,102",
    "a,2,2,100,95,7,100",
  ].join("\n"),
).policies;
assert.equal(repeated.version_retry.hits, 1);
assert.equal(repeated.version.hits, 0);
assert.equal(repeated.version.checks, 1);
assert.deepEqual(repeated.unit_cache, repeated.version);
assert.deepEqual(repeated.version_lag, repeated.version_retry);

// The enrollment gap is 12 but the quoted shipping is 10. A later change
// unlocks a check only if the unit price itself is still within budget.
const delayed = check(
  [
    header,
    "a,2,0,100,101,10,113",
    "a,2,1,100,95,10,100",
    "a,2,2,100,95,8,100",
    "b,1,0,100,101,10,113",
    "b,1,1,100,101,0,101",
  ].join("\n"),
).policies;
assert.deepEqual(delayed.version, {
  eligible: 1,
  checks: 1,
  hits: 1,
  first_hit: 0,
});
assert.equal(delayed.version_lag.checks, 0);
assert.equal(delayed.unit_cache.first_hit, 1);

// Sweep enrollment gaps, per-read cost, stale quotes and budget boundaries.
const mixed = [header];
for (let i = 0; i < 700; i++) {
  const reads = i % 3 === 0 ? 1 : 2;
  const prefix = "a-" + i + "," + reads + ",";
  mixed.push(prefix + "0,100,101," + (i % 4) + "," + (101 + (i % 9)));
  for (let j = 1; j <= reads; j++) {
    const unit = 92 + ((i + j * 5) % 10);
    mixed.push(
      prefix + [j, 100, unit, (i * j + 1) % 7, unit + ((i + j) % 8)].join(","),
    );
  }
}
check(mixed.join("\n"));
const max = [header];
for (let i = 0; i < 5000; i++) {
  max.push(i + ",1,0,1,999999999999,0,999999999999", i + ",1,1,1,1,0,1");
}
assert.equal(check(max.join("\n")).policies.current.hits, 5000);
const invalid = [
  Buffer.from([0xff]),
  Buffer.alloc(rate.maxBytes + 1),
  max.join("\n") + "\nextra,1,0,1,2,0,2",
  "\uFEFF\uFEFF" + sample,
  sample + "\n",
  sample.trimEnd() + "\r",
  sample.replace("watch", "NOT_PUBLIC"),
  sample.replaceAll("sample1", "NOT_PUBLIC@"),
  sample.replaceAll("sample1", "n".repeat(41)),
  sample.replace("2,1,100000", "2,1,100001"),
  sample.replace("2,1,100000", "1,1,100000"),
  sample.replace("2,1,100000", "2,2,100000"),
  sample.replace("111000,0,111000", "95000,0,100000"),
  sample.replace("111000,0,111000", "111000,-1,111000"),
  sample.replace("111000,0,111000", "111000,00,111000"),
  sample.replace("111000,0,111000", "111000,0,110999"),
  sample.replace("111000,0,111000", "111000,0,111000,"),
  sample.trimEnd().split("\n").slice(0, -1).join("\n"),
];
for (const bad of invalid) {
  const bytes = Buffer.from(bad);
  assert.throws(() => rate.analyze(bytes));
  const result = run(bytes);
  assert.equal(result.status, 2);
  assert.equal(result.stdout, "");
  assert(!result.stderr.includes("NOT_PUBLIC"));
}
console.log(
  "Browser and Python cart reports match on 14 rules, demo, paired outcomes, modeled versions, 700 mixed and 5,000 boundary histories and",
  invalid.length,
  "invalid inputs.",
);
