"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {readFileSync,existsSync}=require("node:fs");
const {join}=require("node:path");
const vm=require("node:vm");
const file=name=>join(__dirname,"..",name);
const read=name=>readFileSync(file(name),"utf8");
const html=read("docs/settle.ko.html");
const refs=new Map(Array.from(html.matchAll(/ id="([^"]+)"/g),m=>[m[1],{
 value:"",textContent:"",innerHTML:"",options:[],
 add(o){this.options.push(o.value);}
}]));
function get(k){assert.ok(refs.has(k),k);return refs.get(k);}
for(const [k,x] of Object.entries({reserve:"0",build:"release",metric:"hit",period:"first",scope:"all_three",length:"4000",room:"1500",slots:"4",deadline:"950"}))get(k).value=x;
const ctx=vm.createContext({document:{getElementById:get},Option:function(label,value){this.value=value;}});
vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
const report=JSON.parse(vm.runInContext("JSON.stringify(data)",ctx));
function choose(id,value){get(id).value=String(value);get(id).onchange();}
test("all 120 paths bind to the actual watched image and response sizes",()=>{
 for(const key of ["control","release"]){
   choose("build",key);
   const d=report.live[key];
   const source=JSON.parse(read("results/settle-"+(key==="control"?"live":"release")+".json"));
   const records=source.batches.flatMap(b=>b.rows);
   assert.equal(records.length,60);
   assert.equal(get("case").options.length,12);
   for(const raw of records){
     choose("case",raw.case);
     const m=d.cases[raw.case][raw.mode];
     const first=raw.frames.states.find(x=>/^[ABC]$/.test(x[1]));
     assert.equal(m.seen,first?first[1]:null);
     assert.equal(m.first,first?raw.start+raw.frames.ticks[first[0]]-raw.origin-100:null);
     assert.equal(m.list,raw.traffic[0].body);
     assert.equal(m.bytes,raw.traffic.reduce((n,x)=>n+x.request+x.headers+x.body,0));
     assert.ok(get("lanes").innerHTML.includes('data-policy="'+raw.mode+'"'));
     assert.doesNotMatch(get("lanes").innerHTML,/NaN|undefined/);
   }
   for(const metric of ["hit","strict"]){
     choose("metric",metric);
     for(const m of Object.values(d.total))assert.ok(get("summary").innerHTML.includes(m[metric]+" / "+m.opportunity));
   }
 }
 choose("build","control");
 get("slow").onclick();
 assert.match(get("goal").textContent,/B/);
 get("lost").onclick();
 assert.equal(get("case").value,"lost");
 get("short").onclick();
 assert.match(get("lanes").innerHTML,/편집 확인 실패/);
});
test("server queue numbers survive all deadline and concurrency choices",()=>{
 const res=JSON.parse(read("results/settle-load.json")).summary;
 for(const n of [1,4,12]){
   choose("slots",n);
   for(const deadline of [600,850,900,950,1000,1050,1600]){
     choose("deadline",deadline);
     for(const mode of ["hold","async","d50","device","retry","spread"]){
       const r=res["base/"+n+"/"+mode];
       const metric=deadline===600?r.hits[0]:deadline===1600?r.hits[2]:r.exploratory[deadline];
       const row=get("queue").innerHTML.split('data-policy="'+mode+'"')[1].split('class="load"')[0];
       assert.ok(row.includes(metric+" / 24"));
     }
   }
 }
});
test("timing calculations agree with the two separate price datasets",()=>{
 const res=JSON.parse(read("results/settle-history-wait.json"));
 for(const [period,t] of Object.entries(res)){
   choose("period",period);
   for(const [key,table] of Object.entries(t.timing)){
     const [len,room]=key.split("/");
     choose("length",len);choose("room",room);
     for(const id of ["all_three","shop","sku","category","fallback16"]){
       choose("scope",id);
       for(const k of ["lost_valid","restarted_valid"]){
         assert.ok(get("numbers").innerHTML.includes(Math.round(table[id][k]).toLocaleString("ko-KR")));
       }
       assert.doesNotMatch(get("ratio").textContent,/NaN|undefined|Infinity/);
     }
   }
 }
});
test("embedded release has the same bytes as the recorded client",()=>{
 const name="OfferWatch-Settle.zip";
 const bytes=Buffer.from(report.kit,"base64");
 const candidate=file("artifacts/"+name);
 assert.deepEqual(bytes,readFileSync(existsSync(candidate)?candidate:file(name)));
 const seen=JSON.parse(read("results/settle-release.json")).launcher;
 assert.equal(require("node:crypto").createHash("sha256").update(bytes).digest("hex"),seen);
 assert.ok(html.includes("connect-src 'none'"));
});

test("all 27 follow-up paths and 1440-case dispatch totals",()=>{
 const raw=JSON.parse(read("results/settle-slack.json"));
 assert.equal(raw.batches[0].rows.length,27);
 for(const r of raw.batches[0].rows){
   assert.equal(report.slack.cases[r.case][r.policy].request,r.server[2][0]-r.launch);
 }
 const records=JSON.parse(read("results/settle-limit.json"));
 assert.deepEqual(report.limit,records);
 for(const [key,r] of Object.entries(records)){
   choose("reserve",key);
   assert.ok(get("budget").textContent.includes("시작 "+r.late+"건"));
   assert.ok(get("budget").textContent.includes("적중 "+r.hit+"건"));
 }
});
