"use strict";
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");
const read = name => readFileSync(join(__dirname,"..",name),"utf8");
const html = read("docs/scarcity.ko.html");
const fixture = JSON.parse(read("results/scarcity-replay.json"));
const plans = JSON.parse(read("results/scarcity-plan.json")).plans;
const element = () => ({textContent:"",style:{},children:[],
  append(...nodes){this.children.push(...nodes);},
  replaceChildren(){this.children=[];}
});
const refs = new Map(Array.from(html.matchAll(/ id="([^"]+)"/g),m=>[m[1],element()]));
const get = id=>{assert.ok(refs.has(id),id);return refs.get(id);};
for (const [id,x] of Object.entries({first:8,deadline:5000,floor:50,rounds:3,real:50,fallback:1})) get(id).value=x;
const ctx = vm.createContext({document:{getElementById:get,createElement:element}});
vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
test("same 1,515 finite-queue outcomes in shipped page and Python replay",()=>{
  for(const [deadline,arms] of Object.entries(fixture.cases)){
    for(const mode of ["three","rolling","serial","sweep","short"]){
      arms[mode].forEach((values,i)=>{
        assert.deepEqual(Array.from(ctx.run(mode,i+1,+deadline)),values.slice(0,3));
      });
    }
  }
});
test("all 36 plans and 252 probabilities with the exact archived inputs",()=>{
  for(const x of plans){
    for (const [actual,metrics] of Object.entries(x.actual)){
      ctx.preset({floor:x.floor,rounds:x.waves,fallback:+x.sweep,real:actual});
      assert.equal(get("sizes").textContent,x.sizes.map(n=>n+"곳").join(" → "));
      assert.equal(get("mean").textContent,metrics.mean.toFixed(2)+"곳");
      const r=ctx.probability(+actual,x.sizes);
      assert.ok(Math.abs(r.mean-metrics.mean)<1e-8);
      assert.ok(Math.abs(r.chance-metrics.probability)<1e-12);
      assert.deepEqual(JSON.parse(get("params").textContent),[100,x.floor,x.waves,+actual,x.sweep]);
    }
  }
});
test("events, controls and all-negative path",()=>{
  get("reset").onclick();
  assert.equal(get("dots").children.length,100);
  assert.equal(get("mean").textContent,"3.75곳");
  get("stress").onclick();
  assert.equal(get("chance").textContent,"53.33%");
  get("none").onclick();
  assert.match(get("timing").textContent,/알림을 허가하지/);
  get("edge").onclick();
  assert.match(get("timing").textContent,/24개/);
  get("lucky").onclick();
  assert.match(get("timing").textContent,/1개/);
  get("real").value=0;
  get("real").oninput();
  assert.equal(get("chance").textContent,"0.00%");
  assert.doesNotMatch(html, /https?:|fetch\(|localStorage|innerHTML|eval\(/i);
});
