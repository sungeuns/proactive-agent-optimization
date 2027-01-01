"use strict";
// Offline viewer must report the recorded modeled costs for every catalog and sequence.
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {resolve}=require("node:path");
const {pathToFileURL}=require("node:url");
const {chromium}=require("playwright");
const file=resolve(__dirname,"../docs/refresh-report.ko.html");
const url=pathToFileURL(file).href;
const source=JSON.parse(readFileSync(resolve(__dirname,"../results/price-refresh.json"),"utf8"));
const windows=JSON.parse(readFileSync(resolve(__dirname,"../results/terms-windows.json"),"utf8"));
const num=n=>n.toLocaleString("ko-KR");

async function verify(browser,width){
  const context=await browser.newContext({viewport:{width,height:960},offline:true,serviceWorkers:"block"});
  const errors=[];
  context.on("request",r=>{if(r.url()!==url) errors.push(r.url());});
  const page=await context.newPage();
  page.on("pageerror",e=>errors.push(e.message));
  page.on("console",m=>{if(m.type()==="error") errors.push(m.text());});
  await page.goto(url);
  for(const mode of ["cold","archive"]){
    await page.locator("#start").selectOption(mode);
    const rows = source.archive.pairs, initial=source.panels["10000"].initial;
    const totals=["conditional","reset_on_missing","delta","dictionary"].map(k=>num(
      rows.reduce((sum,r)=>sum+r.costs[k].total+(mode==="cold"?initial[k].total:0),0)));
    assert.deepEqual(await page.locator("#archive td").allTextContents(),totals);
  }
  for(const item of ["99999","100000"]){
    await page.locator("#item").selectOption(item);
    for(const state of ["terms","lost"]){
      await page.locator("#signal").selectOption(state);
      const outcome=await page.locator("#shipping td:last-child").allTextContents();
      assert.deepEqual(outcome,item==="99999"?Array(4).fill("정상 보류"):["22번 관측","기회 놓침",state==="terms"?"22번 관측":"기회 놓침",state==="terms"?"22번 관측":"24번 관측"]);
    }
  }
  await page.locator("#size").press("Home");
  assert.equal(await page.locator("#size").inputValue(),"100");
  for(const [size,group] of Object.entries(source.panels)){
    await page.locator("#size").selectOption(size);
    for(const [name,record] of Object.entries(group.cases)){
      await page.locator("#change").selectOption(name);
      const costs=Object.entries(record.costs).filter(([key])=>key!=="reset_on_missing").sort((a,b)=>a[1].total-b[1].total);
      const minimum=costs[0][1].total;
      const view=await page.evaluate(()=>({
        minimum:document.querySelector("#minimum").textContent,
        scope:document.querySelector("#scope").textContent,
        columns:Array.from(document.querySelectorAll("#comparison .line"),e=>[
          e.dataset.key,e.querySelector("b").textContent,e.querySelector("span").textContent,
          e.querySelector("small").textContent,e.classList.contains("best"),e.querySelectorAll("rect").length
        ]),
        overflow:document.documentElement.scrollWidth>innerWidth
      }));
      assert.equal(view.overflow,false);
      assert.equal(view.minimum,num(minimum)+"바이트");
      assert.ok(view.scope.includes("가격 변경 "+num(record.changes)+"개 · 목록 제외 "+num(record.missing)+"개"));
      assert.deepEqual(view.columns,costs.map(([key,c])=>[key,num(c.total),num(c.requests)+"회",
        "본문 "+num(c.body)+" · 기타 "+num(c.total-c.body),c.total===minimum,2]));
    }
  }
  for(const trial of source.sequences){
    await page.locator("#series").selectOption(String(trial.products));
    const fields=trial.prefixes.flatMap(p=>[p.reads+"회",...["conditional","delta","dictionary"].map(k=>num(p.including_initial[k]))]);
    assert.deepEqual(await page.locator("#timeline th,#timeline td").allTextContents(),fields);
    assert.ok((await page.locator("#loss").textContent()).includes(num(trial.delta_with_one_loss)+"바이트"));
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  for(const sample of windows){
    await page.locator("#duration").selectOption(String(sample.duration));
    await page.locator("#gap").selectOption(String(sample.missing));
    await page.locator("#zone").selectOption(sample.unrelated?"other":"same");
    const cells=["fixed","pulse","revision","scoped","periodic","always"].flatMap(key=>{
      const r=sample.paths[key];
      return [num(r.hits)+" / "+num(r.opportunities),num(100*r.hits/r.opportunities)+"%",num(r.positive_carts/r.opportunities)+"회"];
    });
    assert.deepEqual(await page.locator("#windows td").allTextContents(),cells);
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  assert.deepEqual(errors,[]);
  await context.close();
}
(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for(const width of [360,1100]) await verify(browser,width);
    console.log("Verified 24 price cases, two cumulative series and 48 shipping scenarios offline at each width.");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
