"use strict";
// The observer sees a synthetic storefront, clock and optional hints. Only the
// grader receives the independent eligibility labels in the scenario manifest.
const fs=require("node:fs"),path=require("node:path");
const {grade}=require("../docs/engine.js");
const start=1440, duration=45, until=2880, normal=1000000, deal=700000;
const scenarios=[
  {name:"announced",planned:0,qualifies:true},
  {name:"moved",planned:-60,qualifies:true},
  {name:"surprise",planned:null,qualifies:true},
  {name:"cancelled",planned:0,qualifies:false,cancel:true},
  {name:"other-size",planned:0,qualifies:false,sku:"S"},
  {name:"empty",planned:0,qualifies:false,sold:true},
  {name:"shipping",planned:0,qualifies:false,freight:10000},
  {name:"revocation",planned:0,qualifies:true,withdraw:true}
];
function store(s,t) {
  const active=t>=start && t<start+duration && !s.cancel;
  const total=active ? deal+(s.freight||0) : normal;
  return {sku:s.sku||"Q",stock:!s.sold,total};
}
function observe(s,arm,phase,mode) {
  if (mode!=="watch") return {receipts:[],reads:0};
  const plan=new Set();
  const every=arm==="D"?60:360;
  for(let t=phase%every;t<until;t+=every) plan.add(t);
  if (arm==="C" && s.planned!==null) plan.add(start+s.planned+2);
  // Include an erroneous hint for cancellation and one retry for all events.
  if (arm==="E") {plan.add(start+2);plan.add(start+4);}
  let reads=0;
  const receipts=[];
  for(const t of [...plan].sort((a,b)=>a-b)) {
    if(s.withdraw && t>=start) break;
    reads++;
    const x=store(s,t); // Identical, correct price extraction assumed in all arms.
    if (x.sku==="Q" && x.stock && x.total<=deal && !receipts.length)
      receipts.push({at:t-start,total:x.total,sku:x.sku});
  }
  return {receipts,reads};
}
function run() {
  const summary=[],rows=[];
  for(const arm of ["A","B","C","D","E"]) {
    const group=[];
    let reads=0;
    for(const scenario of scenarios) for(const intent of ["browse","interest","watch"]) {
      for(let phase=0;phase<360;phase+=15) {
        const result=observe(scenario,arm,phase,intent);
        reads+=result.reads;
        group.push({id:[arm,scenario.name,intent,phase].join("-"),
          mode:scenario.withdraw&&intent==="watch"?"revoked":intent,
          sku:"Q",total:scenario.freight?710000:scenario.cancel?normal:deal,
          qualifies:scenario.qualifies,window:duration,receipts:result.receipts});
      }
    }
    const {summary:g,details}=grade(group);
    const counts=scenarios.slice(0,3).map(s=>details.filter(r=>r.id.startsWith(arm+"-"+s.name+"-watch-")&&r.delay!==null).length);
    summary.push({arm,...g,reads,byEvent:counts});
    rows.push(...group);
  }
  return {summary,rows};
}
if (require.main===module) {
  const data=run();
  console.table(data.summary.map(x=>({arm:x.arm,eligible:x.eligible,hits:x.hit,timely:x.timely,neg:x.negative,fp:x.falseWindows,reads:x.reads,events:x.byEvent.join("/")})));
  for (const [name,values] of Object.entries(data)) fs.writeFileSync(path.join(__dirname,"../results/replay-"+name+".json"),JSON.stringify(values,null,2)+"\n");
}
module.exports=run;
