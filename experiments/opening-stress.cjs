"use strict";
// Frozen full-day stress grids. See research/opening-stress.md for the protocol.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const op = require("../docs/opening.js");

const result = path.join(__dirname, "../results/opening-stress.json");
const starts = 86399;
const durations = [37, 91, 119, 151, 407, 901, 4321, 11617];
const lags = [0, 17, 53, 88, 113];
const seed = 81173;
const names = ["ticks", "nearest", "protect0", "protect90"];
const permute = s => 1 + ((s - 1) * 17389 + 29711) % starts;
const shift = (s, d) => 1 + (s - 1 + d) % starts;

function plans(start, duration) {
  const {a, b, script} = op.pages({start, duration, layout:1});
  assert.equal(b.replace(script, ""), a);
  assert.equal(op.decode(a, "single"), null);
  const hint = op.decode(b, "single");
  assert.equal(hint?.start, start);
  assert.equal(hint.end, start + duration);
  for (const page of [a, b]) {
    // Equal schedule inputs imply equal outcomes for either strong-reader page.
    const strong = op.decode(page, "both");
    assert.equal(strong?.start, hint.start);
    assert.equal(strong.end, hint.end);
  }
  return [op.ticks, op.appointments(hint,0), op.protectedTimes(hint,0), op.protectedTimes(hint,90)];
}

function delta() {
  return {timelyGained:0, timelyLost:0, invalidCreated:0, invalidFixed:0};
}

function panel() {
  const arm = () => ({reads:0, hits:0, timely:0, invalid:0, vsTicks:delta(), vsNearest:delta()});
  return {rows:0, eligible:0, arms:Object.fromEntries(names.map(n=>[n,arm()]))};
}

function compare(d, base, test) {
  d.timelyGained += Number(test.timely && !base.timely);
  d.timelyLost += Number(base.timely && !test.timely);
  d.invalidCreated += Number(test.invalid && !base.invalid);
  d.invalidFixed += Number(base.invalid && !test.invalid);
}

function score(total, schedules, h, delay=15) {
  total.rows++;
  total.eligible += Number(h.eligible);
  const outcomes = schedules.map(times => op.simulate(h, times, delay));
  for (let i=0; i<names.length; i++) {
    const arm = total.arms[names[i]], out = outcomes[i];
    arm.reads += out.reads.length;
    arm.hits += Number(out.hit);
    arm.timely += Number(out.timely);
    arm.invalid += Number(out.invalid);
    compare(arm.vsTicks, outcomes[0], out);
    compare(arm.vsNearest, outcomes[1], out);
  }
}

function run() {
  const panels = {};
  const get = name => panels[name] ??= panel();
  let state = seed;
  function pick(values) {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return values[(state >>> 0) % values.length];
  }
  for (let s=1; s<=starts; s++) {
    const times = plans(s, 120);
    const fixture = (start=s,lag=0,caseName="") => op.history({start,duration:120,lag,caseName});
    const onTime = fixture();
    score(get("punctual"), times, onTime);
    score(get("delivery47"), times, onTime, 47);
    for (const lag of [61,97]) score(get("lag"+lag), times, fixture(s,lag));
    for (const d of [300,43200]) score(get("wrong"+d), times, fixture(shift(s,d)));
    score(get("permuted"), times, fixture(permute(s)));
    for (const kind of ["withdrawn","stale","revoked","interest","cancelled"])
      score(get(kind), times, fixture(s,0,kind));

    const duration = pick(durations), lag = pick(lags);
    const other = plans(s, duration);
    const ready = op.history({start:s,duration});
    score(get("seconds"+duration), other, ready);
    score(get("heldOut"), other, ready);
    score(get("heldOutLag"), other, op.history({start:s,duration,lag}));
  }
  return {
    synthetic:true, seed, starts, durationSeconds:durations, activationLags:lags,
    delaySeconds:15, setupReads:1, maxSubsequentReads:4,
    verifiedPagePairs:starts*2, strongReaderHintDifferences:0, panels
  };
}

if (require.main===module) {
  const report = run();
  const raw = JSON.stringify(report,null,2)+"\n";
  if (process.argv[2]==="--save") fs.writeFileSync(result,raw);
  else assert.equal(fs.readFileSync(result,"utf8")===raw,true,"Recheck timing stress results");
  console.log("panel eligible ticks nearest protect0 protect90 (timely/wrong/reads)");
  for (const [name,p] of Object.entries(report.panels)) {
    console.log(name,p.eligible,...names.map(k=>{
      const x=p.arms[k];
      return [x.timely,x.invalid,x.reads].join("/");
    }));
  }
}

module.exports = {plans, permute, shift, panel, score, run, result, starts, durations};
