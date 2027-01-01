"use strict";
// No packages or network. Score a distinct paired fixture at each minute.
const fs=require("node:fs");
const path=require("node:path");
const assert=require("node:assert/strict");
const op=require("../docs/opening.js");
const result=path.resolve(__dirname,"../results/opening.json");
const policies={now:[0,false],delay30:[30,false],delay60:[60,false],second:[0,true]};
const panels={
  twoMinutes:[120,0], quarterHour:[900,0], twoHours:[7200,0],
  lag30:[120,30], lag60:[120,60], lag90:[120,90],
  staleSchedule:[7200,2700], cancelled:[120,0], high:[120,0],
  sibling:[120,0], interest:[120,0], revoked:[120,0], withdrawn:[120,0],
  stale:[120,0], conflict:[120,0]
};

function counter(){
  const arm=()=>({hit:0,timely:0,invalid:0,reads:0});
  return {before:arm(),after:arm(),gained:0,lost:0};
}

function enter(count,a,b){
  for (const [sum,outcome] of [[count.before,a],[count.after,b]]) {
    sum.reads+=outcome.reads.length;
    for(const metric of ["hit","timely","invalid"]) sum[metric]+=Number(outcome[metric]);
  }
  count.gained+=Number(b.hit&&!a.hit);
  count.lost+=Number(a.hit&&!b.hit);
}

function grid(caseName, duration, lag) {
  const rows={};
  for(const mode of op.modes)
    rows[mode]=Object.fromEntries(Object.keys(policies).map(k=>[k,counter()]));
  const trigger=counter();
  let opportunities=0;
  for(let phase=0;phase<360;phase++) for(const layout of [0,1]) {
    const start=21600+60*phase;
    const input={start,duration,caseName,lag,layout};
    const {a,b,script}=op.pages(input);
    assert.equal(b.replace(script,""),a);
    const h=op.history(input);
    opportunities+=Number(h.eligible);
    // Positive control. Assume delivery 600 seconds after the price actually
    // changes. A callback can move only an unspent check.
    const event=h.begin+600;
    const changed= !["sibling","cancelled","interest"].includes(caseName);
    const scheduled=op.ticks.filter(t=>t<event);
    if (changed && scheduled.length<4 && !op.ticks.includes(event))
      scheduled.push(event);
    const callback=[...new Set([...scheduled,...op.ticks])].sort((x,y)=>x-y).slice(0,4);
    enter(trigger,op.simulate(h,op.ticks),op.simulate(h,callback));
    for(const mode of op.modes) {
      const left=op.decode(a,mode), right=op.decode(b,mode);
      for(const [policy,[offset,retry]] of Object.entries(policies)) {
        const run=hint=>op.simulate(h,op.appointments(hint,offset,retry));
        const prev=run(left), next=run(right);
        if(mode==="blind" || (mode==="both" && caseName!=="conflict"))
          assert.deepEqual(prev,next);
        enter(rows[mode][policy],prev,next);
      }
    }
  }
  return {duration,lag,pairs:720,opportunities,trigger,rows};
}

function run() {
  const out={synthetic:true,readsAfterSetup:4,displayDelaySeconds:15,panels:{}};
  for(const [name,[duration,lag]] of Object.entries(panels))
    out.panels[name]=grid(name,duration,lag);
  return out;
}
if (require.main===module) {
  const report=run();
  const data=JSON.stringify(report,null,2)+"\n";
  if (process.argv[2]==="--save") fs.writeFileSync(result,data);
  else assert.equal(fs.readFileSync(result,"utf8")===data,true,"Recheck scheduled results");
  for(const [name,r] of Object.entries(report.panels)) {
    const metric=x=>[x.hit,x.invalid].join("/");
    console.log(name,r.opportunities,...[r.trigger.before, r.trigger.after,
      r.rows.script.now.after,r.rows.script.delay30.after,r.rows.script.delay60.after,
      r.rows.script.second.after,r.rows.single.now.before,r.rows.single.now.after].map(metric));
  }
}
module.exports={run,grid};
