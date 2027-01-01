"use strict";
const assert=require("node:assert/strict");
const test=require("node:test");
const op=require("../docs/opening.js");
const study=require("../results/opening.json");
const confirm=require("../experiments/opening-confirm.cjs");
const guarded=require("../results/opening-confirm.json");
const base={start:32280,duration:120};

test("the two pages differ only by a single matching time announcement",()=>{
  for (const layout of [0,1]) {
    const {a,b,script}=op.pages({...base,layout});
    assert.equal(b.replace(script,""),a);
    assert.ok(!a.includes("application/ld+json"));
    const dates={start:32280,end:32400};
    assert.deepEqual(op.decode(a,"both"),dates);
    assert.deepEqual(op.decode(b,"both"),dates);
    assert.deepEqual(op.decode(a,"single"),layout===0?dates:null);
    assert.equal(op.decode(a,"script"),null);
    assert.deepEqual(op.decode(b,"script"),dates);
    assert.equal(op.decode(b+" "+script,"script"),null);
    assert.deepEqual(op.decode(a,"blind"),op.decode(b,"blind"));
  }
  for(const caseName of ["sibling","conflict"])
    assert.equal(op.decode(op.pages({...base,caseName}).b,"both"),null);
});

test("strong HTML and script-blind controls, named policies and exact gate",()=>{
  for(const [name,p] of Object.entries(study.panels)) {
    for (const [mode,m] of Object.entries(p.rows)) for(const r of Object.values(m)) {
      for (const arm of [r.before,r.after]){
        assert.ok(arm.hit<=p.opportunities);
        assert.ok(arm.reads<=p.pairs*4);
      }
      assert.equal(r.gained-r.lost,r.after.hit-r.before.hit);
      if (mode==="blind" || (mode==="both" && name!=="conflict")) {
        assert.deepEqual(r.before,r.after);
        assert.equal(r.gained+r.lost,0);
      }
    }
  }
  const ordinary=study.panels.twoMinutes.rows;
  assert.equal(ordinary.script.now.before.hit,4);
  assert.equal(ordinary.script.now.after.hit,720);
  assert.equal(ordinary.single.now.before.hit,362);
  assert.equal(ordinary.both.now.before.hit,720);
  assert.equal(study.panels.lag30.rows.script.now.after.hit,0);
  assert.equal(study.panels.lag30.rows.script.delay30.after.hit,720);
  for (const [offset,hit] of [[0,true],[104,true],[105,false],[120,false]])
    assert.equal(op.pair(base,"script",offset).after.hit,hit);
});

test("a fresh confirmation fits in the cap and must still be correct at display",()=>{
  const hint={start:base.start,end:base.start+120};
  const go=extra=>confirm.compare(op.history({...base,...extra}),hint,0);
  const clean=go({}), early=go({caseName:"withdrawn"}), stale=go({caseName:"stale"});
  assert.deepEqual(clean.independent.reads,[10800,32280,32294]);
  assert.equal(clean.independent.display,32295);
  assert.equal(clean.noAnswer.display,null);
  assert.equal(early.lagged.invalid,true);
  assert.equal(early.independent.withheld,true);
  assert.equal(early.same.withheld,true);
  assert.equal(stale.same.invalid,true);
  assert.equal(stale.independent.withheld,true);
  assert.equal(go({caseName:"withdrawn",withdrawAfter:15}).independent.invalid,true);
  assert.deepEqual(go({caseName:"interest"}).independent.reads,[]);
  assert.equal(go({caseName:"revoked"}).independent.confirmedAt,null);
  assert.throws(()=>op.simulate(op.history(base),[1,2,3,4,5]));
});

test("preserve the late slot when allocating a final check",()=>{
  const {panels}=guarded;
  for (const {calls} of Object.values(panels)) for (const r of Object.values(calls)){
    assert.ok(r.reads<=guarded.perPanel*4);
    assert.equal(r.hits-calls.full.hits,r.gained-r.lost);
  }
  assert.equal(panels.sale.calls.independent.hits,86384);
  assert.equal(panels.sale.calls.lastSlot.lost,10785);
  assert.equal(panels.lastSecond.calls.independent.invalid,86384);
  assert.equal(panels.stale.calls.independent.invalid,0);
  assert.equal(panels.wrong12h.calls.independent.lost,105);
});

test("a queued candidate suppresses overlapping checks even when revoked before display",()=>{
  // Each of four regular times can be 1…9 seconds after a new candidate.
  // Permission ends ten seconds after the candidate, before its display.
  let overlaps=0;
  for(const tick of op.ticks) for(let gap=1;gap<10;gap++){
    const start=tick-gap;
    const h=op.history({start,duration:120,caseName:"revoked"});
    const times=op.protectedTimes({start,end:start+120},0);
    assert.ok(times.includes(tick));
    const r=op.simulate(h,times);
    assert.equal(r.display,null);
    assert.equal(r.reads.at(-1),start);
    assert.ok(!r.reads.includes(tick));
    overlaps++;
  }
  assert.equal(overlaps,36);
});
