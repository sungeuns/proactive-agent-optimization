"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const experiment = require("../optional/mend_live.cjs");
const data = require("../results/mend-live.json");
test("Four fresh captures agree across retries and all overlapping decision arms", () => {
  assert.deepEqual(experiment.report(), data);
  assert.equal(new Set([...data.pins, ...data.prior.pins]).size, 4);
  for (const rows of [data.timings, data.repeat.timings, data.prior.timings, data.prior.repeat]) {
    assert.equal(rows.length, 24);
    assert.ok(rows.every((row) => row.gap >= 500 && row.remaining > 0));
  }
});
test("The same early correction in HTML and JSON yields the same eligible displays", () => {
  const { summary, schedules, bounds } = data;
  for (const n of [1, 2, 4]) {
    assert.deepEqual(summary["earlyHtml" + n], summary["earlyJson" + n]);
    for (const scenario of ["A", "B"])
      for (let i = 0; i < 5; i++)
        assert.deepEqual(
          data.histories[scenario + i + "-earlyHtml" + n],
          data.histories[scenario + i + "-earlyJson" + n],
        );
  }
  assert.equal(bounds[2].choices, 45);
  assert.equal(bounds[2].hit.best, 7);
  assert.equal(summary.earlyJson2.shown, 9);
  assert.equal(summary.even2.shown, 7);
  assert.equal(summary.initial2.shown, 6);
  assert.equal(summary.inside2.shown, 7);
  assert.equal(summary.after52.shown, 6);
  assert.equal(data.prior.summary.after82.shown, 6);
  assert.deepEqual(summary.earlyReset2, summary.earlyJson2);
  assert.deepEqual(summary.inside2, summary.reset2);
  assert.deepEqual(schedules.B.inside2.reads, [2, 6]);
  assert.deepEqual(schedules.B.earlyJson2.reads, [3, 7]);
  assert.equal(schedules.B.earlyJson2.extra, 1);
  assert.equal(schedules.B.inside2.extra, 0);
  assert.equal(schedules.B.inside1.updates, 0);
  assert.ok(schedules.B.inside1.bytes > 0);
});
test("Each budget is shared across five items and cannot reset at revision", () => {
  for (const scene of ["A", "B"])
    for (const [key, log] of Object.entries(data.schedules[scene])) {
      assert.ok(log.reads.length <= Number(key.at(-1)));
      assert.equal(log.reads.length, new Set(log.reads).size);
      assert.ok(log.reads.every((t) => t >= 1 && t <= 10));
      assert.ok(log.updates <= 1);
      if (scene === "A") assert.equal(log.bytes, 0);
    }
});
test("Missing screens, wrong decisions and invalid cart totals break reproduction", () => {
  for (const mutate of [
    (r) => (r.screen.first.image = ""),
    (r) => (r.decision[1] = "1"),
    (r) => (r.carts.A0.total = 100001),
  ]) {
    const d = experiment.load(0);
    mutate(d.scenes.A[2]);
    assert.throws(() => experiment.audit(d));
  }
});
