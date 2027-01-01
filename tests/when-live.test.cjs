"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { report, load, audit } = require("../optional/when_live.cjs");
const r = report();
test("first eligibility uses all appointments, even when the device never visited", () => {
  for (const n of [1, 2, 4]) {
    for (const pair of ["even", "window"]) {
      const html = r.summary[pair + "Html" + n],
        json = r.summary[pair + "Json" + n];
      assert.equal(html.eligible, 9);
      assert.deepEqual(html, json);
      assert.equal(r.schedules[pair + "Html" + n].length, n);
      for (const c of ["A", "B"])
        for (let i = 0; i < 5; i++)
          assert.deepEqual(
            r.histories[c + i + "-" + pair + "Html" + n],
            r.histories[c + i + "-" + pair + "Json" + n],
          );
    }
  }
  assert.deepEqual(r.summary.evenHtml2, { eligible: 9, first: 2, shown: 7, checks: 7, A: 3, B: 4 });
  assert.deepEqual(r.summary.windowJson2, { eligible: 9, first: 2, shown: 6, checks: 7, A: 5, B: 1 });
  assert.deepEqual(r.histories["B2-windowJson2"].seen, []);
  assert.deepEqual(r.histories["B3-windowJson2"].eligible, [5, 6, 7]);
  assert.deepEqual(r.schedules.windowJson2, [2, 8]);
  assert.equal(r.bounds[2].choices, 45);
  assert.equal(r.bounds[2].hit.best, 7);
  assert.equal(r.summary.windowHtml4.shown, 9);
});
test("two independently captured stores agree without borrowing another run's frames", () => {
  assert.notEqual(r.pins[0], r.pins[1]);
  for (const s of [r, r.repeat]) {
    assert.equal(s.timings.length, 24);
    assert.ok(s.timings.every((x) => x.gap >= 500 && x.remaining > 0));
    assert.equal(s.diagnostics.adjusted, 0);
  }
});
test("reject missing screen observation, wrong price and schedule, and late clearing", () => {
  for (const alter of [
    (x) => (x.screen.first.image = x.screen.cleared.image),
    (x) => (x.screen.second.start = x.screen.first.finish + 499),
    (x) => x.carts.A0.total++,
    (x) => (x.step = 2),
    (x) => x.decision.fill(null),
    (x) => (x.cleared = x.deadline),
    (x) => (x.screen.cleared.image = x.screen.second.image),
  ]) {
    const d = load(0);
    alter(d.scenes.A[1]);
    assert.throws(() => audit(d));
  }
});
