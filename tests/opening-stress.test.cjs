"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const op = require("../docs/opening.js");
const stress = require("../experiments/opening-stress.cjs");
const report = require(stress.result);

test("one replacement, strict end and day boundaries, deterministic ties", () => {
  const noon = {start:43200, end:43321};
  assert.deepEqual(op.protectedTimes(noon,0), [10800,32400,43200,54000]);
  assert.deepEqual(op.appointments(noon,0), [10800,43200,54000,75600]);
  assert.deepEqual(op.protectedTimes(noon), [32400,43290,54000,75600]);
  for (const hint of [null, {start:120, end:210}, {start:86310, end:86700},
    {start:10710, end:10900}]) {
    assert.deepEqual(op.protectedTimes(hint,90), op.ticks);
  }
  for (const start of [1, 37, 10800, 43197, 75660, 86399]) {
    for (const times of stress.plans(start, 119)) {
      assert.equal(times.length, 4);
      assert.equal(new Set(times).size, 4);
      assert.ok(times.filter(t => !op.ticks.includes(t)).length <= 1);
      assert.ok(times.every((t,i) => t < 86400 && (!i || t > times[i-1])));
    }
  }
});

test("nearby fallback helps one delay and trades away distant opportunities", () => {
  const early = stress.plans(10720, 120);
  const delayed = op.history({start:10720, duration:120, lag:61});
  assert.deepEqual(early.map(t => op.simulate(delayed,t).timely), [true,false,true,true]);
  const wrong = stress.plans(53950,120);
  const distant = op.history({start:stress.shift(53950,43200), duration:120});
  assert.deepEqual(wrong.map(t => op.simulate(distant,t).timely), [true,true,false,false]);
  const fast = op.history({start:1200, duration:120});
  const late = stress.plans(1200,120)[3];
  assert.equal(op.simulate(fast,late,29).hit,true);
  assert.equal(op.simulate(fast,late,30).hit,false);
});

test("permuted starts preserve the entire clock distribution", () => {
  const seen = new Set();
  for (let s=1; s<=stress.starts; s++) {
    const x = stress.permute(s);
    assert.ok(x>=1 && x<=stress.starts);
    seen.add(x);
  }
  assert.equal(seen.size,stress.starts);
});

test("paired counts reconcile with both baselines and effective call budget", () => {
  const {panels} = report;
  assert.equal(report.verifiedPagePairs,2*stress.starts);
  assert.equal(stress.durations.reduce((n,d)=>n+panels["seconds"+d].rows,0),stress.starts);
  for (const [name,p] of Object.entries(panels)) {
    if (!name.startsWith("seconds")) assert.equal(p.rows,stress.starts);
    for (const arm of Object.values(p.arms)) {
      assert.ok(arm.hits <= p.eligible && arm.timely <= arm.hits);
      assert.ok(arm.hits + arm.invalid <= p.rows);
      assert.ok(arm.reads <= p.rows*4);
      for (const [delta,baseline] of [[arm.vsTicks,p.arms.ticks],[arm.vsNearest,p.arms.nearest]]) {
        assert.equal(arm.timely-baseline.timely,delta.timelyGained-delta.timelyLost);
        assert.equal(arm.invalid-baseline.invalid,delta.invalidCreated-delta.invalidFixed);
      }
    }
  }
  assert.equal(panels.punctual.arms.ticks.timely,4*(120-15));
  assert.equal(panels.punctual.arms.nearest.timely,stress.starts-15);
  assert.equal(panels.permuted.arms.protect0.vsTicks.timelyGained,105);
  assert.equal(panels.permuted.arms.protect0.vsTicks.timelyLost,105);
  assert.ok(panels.heldOutLag.arms.protect90.vsNearest.timelyLost>0);
});

test("late withdrawal and stale quotes create harms while permission checks suppress", () => {
  const {panels} = report;
  for (const name of ["revoked","interest","cancelled"]) {
    for (const arm of Object.values(panels[name].arms)) {
      assert.equal(arm.hits+arm.invalid,0);
      if (name==="interest") assert.equal(arm.reads,0);
    }
  }
  assert.equal(panels.withdrawn.arms.nearest.vsTicks.invalidCreated,86344);
  assert.equal(panels.stale.arms.protect90.vsTicks.invalidCreated,85874);
});
