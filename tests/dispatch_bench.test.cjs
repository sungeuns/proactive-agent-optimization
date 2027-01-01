"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const {
  fixture,
  trial,
  summary,
  describe,
  verifyBlock,
  cases,
  orders,
  arms,
  stages,
} = require("../optional/dispatch_bench.cjs");
const result = () => require("../results/measured/dispatch-bench.json");

test("Woo replay skips the stockout revision and retains four independent eligible guest totals", async () => {
  const input = await fixture([8, 8, "store"]);
  const { text, registrations } = input;
  assert.equal(JSON.parse(text)[3], 3);
  assert.equal(summary(input).eligible, 4);
  assert.deepEqual(
    registrations.map((r) => r.row[2]),
    [9999, 10000, 10000, 10024, 9999, 10051, 10001, 10300],
  );
  for (const { saved } of registrations) {
    const x = JSON.parse(saved).state;
    assert.equal(x.memory.rev, 1);
    assert.equal(x.spent, 0);
    assert.equal(x.done, false);
  }
  const prior = structuredClone(input);
  for (const arm of arms) {
    const { started, saves, calls, reports } = await trial(input, arm, false);
    assert.deepEqual([started, saves, calls, reports], [8, 12, 4, 4]);
    assert.deepEqual(input, prior);
  }
});

test("More than 16 watches keep their own checkpoints and amounts on both representations", async () => {
  for (const profile of ["spread", "hot", "html", "stamp"]) {
    const input = await fixture([32, 20, profile]);
    const { registrations } = input;
    assert.equal(new Set(registrations.map((r) => r.policy.localId)).size, 20);
    if (profile === "hot") {
      const same = registrations.filter((r) => r.policy.item === "P0");
      assert.equal(same.length, 16);
      assert.equal(new Set(same.map((r) => r.policy.budget)).size, 2);
    }
    for (const arm of arms) {
      const { started, saves, calls, reports } = await trial(input, arm, false);
      assert.deepEqual([started, saves, calls, reports], [20, 25, 5, 5]);
    }
  }
});

test("Benchmark rejects cross-registration state and inaccurate private quotes", async () => {
  for (const arm of arms) {
    const file = await fixture([32, 8]);
    const [first, next] = file.registrations;
    next.saved = first.saved;
    await assert.rejects(trial(file, arm, false));
    const wrong = await fixture([32, 8]);
    wrong.registrations[0].row[2]++;
    await assert.rejects(trial(wrong, arm, false));
  }
});

test("Deadline trial cancels a delayed cart and never reports it", async () => {
  const input = await fixture([1, 1]);
  input.ms = 250;
  const { reports, calls } = await trial(input, "shared", true);
  assert.equal(reports, 0);
  assert(calls <= 1);
});

test("The measured record contains all planned sizes and six orders per case", async () => {
  const raw = result();
  assert.equal(cases.length, 17);
  assert.equal(raw.blocks.length, cases.length);
  assert.equal(raw.limit, 100);
  assert.equal(new Set(orders).size, 6);
  for (const arm of arms)
    for (let p = 0; p < 3; p++) {
      assert.equal(orders.filter((o) => arms[o[p]] === arm).length, 2);
    }
  for (const [i, block] of raw.blocks.entries()) {
    const input = await fixture(cases[i]);
    verifyBlock(block, cases[i], input);
    const { eligible, warmUs, speed, reports } = describe(block);
    assert.equal(eligible, i === 1 ? 4 : Math.ceil(cases[i][1] / 4));
    assert(reports.every((n) => n <= eligible));
    assert.deepEqual(
      speed,
      warmUs.slice(0, 2).map((t) => Number((t / warmUs[2]).toFixed(2))),
    );
    for (const run of block.runs)
      for (const stage of stages) assert.equal(Object.keys(run[stage]).length, 3);
  }
});

test("The verifier refuses incomplete orders, altered inputs, dropped reports or impossible counts", async () => {
  const scenario = cases[1];
  const input = await fixture(scenario);
  for (const edit of [
    (b) => (b.input.sha256 = "a".repeat(64)),
    (b) => b.runs.pop(),
    (b) => (b.runs[0].order = "120"),
    (b) => (b.runs[1].first.chunk.us = 0),
    (b) => b.runs[2].warm.single.reports--,
    (b) => (b.runs[3].deadline.shared.calls = 9),
    (b) => (b.runs[4].deadline.shared.reports = 6),
    (b) => b.runs[5].first.chunk.saves++,
  ]) {
    const candidate = structuredClone(result().blocks[1]);
    edit(candidate);
    assert.throws(() => verifyBlock(candidate, scenario, input));
  }
});
