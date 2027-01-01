"use strict";
// Additional sensitivity analysis after the stale and early withdrawal failures.
const op=require("../docs/opening.js");
const fs=require("node:fs");
const assert=require("node:assert/strict");
const result=require("node:path").resolve(__dirname,"../results/opening-confirm.json");
const scenarios=["sale","lag61","withdrawn","lastSecond","stale","late","wrong12h","revoked"];
const outcomes=["full","lastSlot","same","independent","lagged","noAnswer"];
const totals=()=>({hits:0,invalid:0,timely:0,reads:0,confirmed:0,withheld:0,gained:0,lost:0});

function compare(h, hint, offset) {
  const schedule=op.protectedTimes(hint,offset);
  const reduced=op.reserve(schedule,hint,offset);
  const test=verify=>op.simulate(h,reduced,15,verify);
  return {
    full:op.simulate(h,schedule,15),
    lastSlot:op.simulate(h,schedule.slice(0,3),15,h.confirm),
    same:test(t=>h.current(t).total),
    independent:test(h.confirm),
    lagged:test(t=>h.confirm(Math.max(0,t-5))),
    noAnswer:test(()=>null)
  };
}
function run() {
  const panels={};
  for (const k of scenarios){
    const calls=Object.fromEntries(outcomes.map(name=>[name,totals()]));
    let eligible=0;
    for(let s=1;s<86400;s++) {
      const start=k==="wrong12h"?1+(s-1+43200)%86399:s;
      const h=op.history({start,duration:120,lag:k==="lag61"?61:0,
        caseName:k==="lastSecond"?"withdrawn":k,withdrawAfter:k==="lastSecond"?15:10});
      const hint={start:s,end:s+120};
      eligible+=Number(h.eligible);
      const trials=compare(h,hint,k==="late"?90:0);
      for(const key of outcomes) {
        const r=trials[key], stats=calls[key];
        assert.ok(r.reads.length<=4);
        if(r.display!==null && key!=="full") assert.equal(r.confirmedAt,r.display-1);
        stats.hits+=Number(r.hit);
        stats.invalid+=Number(r.invalid);
        stats.timely+=Number(r.timely);
        stats.reads+=r.reads.length;
        stats.confirmed+=Number(r.confirmedAt!==null);
        stats.withheld+=Number(r.withheld);
        stats.gained+=Number(r.hit&&!trials.full.hit);
        stats.lost+=Number(!r.hit&&trials.full.hit);
      }
    }
    panels[k]={eligible,calls};
  }
  return {synthetic:true,perPanel:86399,delay:15,maxReadsAfterSetup:4,panels};
}
if(require.main===module){
  const report=run();
  const data=JSON.stringify(report,null,2)+"\n";
  if(process.argv[2]==="--save") fs.writeFileSync(result,data);
  else assert.ok(fs.readFileSync(result,"utf8")===data,"Recheck confirmation sensitivity");
  for (const [key,p] of Object.entries(report.panels))
    console.log(key,...Object.values(p.calls).map(s=>s.hits+"/"+s.invalid+"/"+s.reads));
}
module.exports={compare,run};
