// One extra read per trial for both policies. Compare an advertised start at
// 12:00 + 2 min with a blind read placed uniformly in the same calendar day.
// Cross this extra-read minute with all 360 phases of a six-hour poller.
const fs = require("node:fs"), path=require("node:path");
function compare(shift, duration=45) {
  const start=720+shift, end=start+duration, plannedRead=722;
  let base=0, blind=0, schedule=0, n=0;
  for(let phase=0;phase<360;phase++){
    const next=start+((phase-start)%360+360)%360;
    const polled=next<end;
    for(let minute=0;minute<1440;minute++){
      n++;
      if(polled)base++;
      if(polled || (minute>=start && minute<end))blind++;
      if(polled || (plannedRead>=start && plannedRead<end))schedule++;
    }
  }
  return {shift,duration,n,base,blind,schedule,deltaPP:100*(schedule-blind)/n};
}
if(require.main===module) {
  const rows=[-60,-43,-42,-15,0,2,3,15,60].map(shift=>compare(shift));
  console.table(rows);
  fs.writeFileSync(path.join(__dirname,"../results/matched.json"),JSON.stringify(rows,null,2)+"\n");
}
module.exports=compare;
