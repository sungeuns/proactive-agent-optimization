"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {readFileSync,existsSync}=require("node:fs");
const {join}=require("node:path");
const vm=require("node:vm");
const path=k=>join(__dirname,"..",k);
const read=k=>readFileSync(path(k),"utf8");
const html=read("docs/notice.ko.html");
const refs=new Map(Array.from(html.matchAll(/ id="([^"]+)"/g),m=>[m[1],{
 value:"",textContent:"",innerHTML:"",options:[],
 replaceChildren(){this.options=[];},add(o){this.options.push(o.value);},setAttribute(k,v){this[k]=v;}
}]));
function get(k){assert.ok(refs.has(k),k);return refs.get(k);}
for(const [k,x] of Object.entries({month:"all",scope:"higher",devices:"16",batch:"raw",fixed:"0"}))get(k).value=x;
const ctx=vm.createContext({document:{getElementById:get},Option:function(label,value){this.value=value;}});
vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
const report=JSON.parse(vm.runInContext("JSON.stringify(data)",ctx));
test("the page includes all 100 observed paths from separate experiments",()=>{
 let count=0;
 for(const k of ["main","fast","window"]){
  get(k).onclick();
  const set=JSON.parse(read("results/notice-"+(k==="main"?"live":k)+".json"));
  const rows=set.batches.flatMap(b=>b.rows);
  const arms=report.trials[k].total;
  assert.equal(rows.length,k==="main"?48:k==="fast"?16:36);
  for(const raw of rows){
   const r=report.trials[k].cases[raw.case][raw.mode];
   const screen=raw.frames.states.find(pair=>/^[ABC]$/.test(pair[1]));
   assert.equal(r.seen,screen?screen[1]:null);
   assert.equal(r.first,screen?raw.start+raw.frames.ticks[screen[0]]-raw.origin-100:null);
   assert.equal(r.http,raw.traffic.length);
   assert.equal(r.bytes,raw.events.reduce((t,e)=>t+(e.received===null?0:e.size),0));
   get("case").value=raw.case;
   get("case").onchange();
   assert.ok(get("lanes").innerHTML.includes('data-arm="'+raw.mode+'"'));
   count++;
  }
  if(k==="window"){
    assert.deepEqual([arms.pace.hit,arms.pace.wrong,arms.room.hit,arms.room.wrong],[13,2,12,1]);
    get("case").value="silent";get("case").onchange();
    assert.equal(get("lanes").innerHTML.split("잘못 표시").length-1,2);
  }
 }
 assert.equal(count,100);
});
test("separate vs batched corrections and common costs match the published monthly counts",()=>{
 const all=JSON.parse(read("results/notice-history.json"));
 const periods=Object.keys(all).filter(k=>k!=="appliances");
 const later=JSON.parse(read("results/notice-summer.json")).months;
 const groups={all:periods,summer:Object.keys(later),pooled:[...periods,...Object.keys(later)]};
 Object.assign(all,later);
 for(const month of [...Object.keys(groups),...groups.pooled]){
  const sources=(groups[month]||[month]).map(k=>all[k]);
  const sum=fn=>sources.reduce((a,e)=>a+fn(e),0);
  const count=k=>sum(e=>e.panels.triple10.all[k]||0);
  get("month").value=month;
  for(const scope of ["item","higher","direction","group","category","shop"]){
   get("scope").value=scope;
   for(const batch of ["raw","sent"])for(const n of [1,5,15,16,17,20,38,100,1000])for(const fixed of [0,1]){
    get("batch").value=batch;get("devices").value=n;get("fixed").value=fixed;get("fixed").onchange();
    const cost=s=>sum(e=>e.events[batch==="raw"?"items":"shops"])+n*(fixed*count("n")+
      (batch==="raw"?count(s+"_raw"):count(s+"_valid")+count(s+"_unknown")+count(s+"_wrong")))/6;
    assert.ok(get("ratio").textContent.includes((cost("shop")/cost(scope)).toFixed(2)+"배"));
    assert.ok(get("numbers").innerHTML.includes(count(scope+"_valid").toLocaleString("ko-KR")));
   }
  }
 }
});
test("one offline archive, no credentials or network requests",()=>{
 const name="OfferWatch-Notice.zip";
 const file=existsSync(path("artifacts/"+name))?path("artifacts/"+name):path(name);
 assert.deepEqual(Buffer.from(report.kit,"base64"),readFileSync(file));
 assert.doesNotMatch(html,/Cart-Token|X-OfferWatch-|https?:\/\//);
 assert.equal(report.history.all.n,516228);
 assert.equal(report.history.pooled.n,914886);
 assert.equal(report.history.summer.n,398658);
});
