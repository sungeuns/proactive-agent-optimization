"use strict";
// Verify every recorded size and reader type in the offline Korean viewer.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const report = resolve(__dirname,"../docs/price-report.ko.html");
const url = pathToFileURL(report).href;
const evidence = JSON.parse(fs.readFileSync(resolve(__dirname,"../results/woo-prices.json"),"utf8"));
const trials = evidence.stores.flatMap(s=>["before","after"].map(phase=>s.sets.at(-1)[phase]));
const widths = JSON.parse(fs.readFileSync(resolve(__dirname,"../results/woo-price-width.json"),"utf8"));

async function visit(browser,width) {
  const ctx = await browser.newContext({viewport:{width,height:920},offline:true,serviceWorkers:"block"});
  const errors = [];
  ctx.on("request",req=>{ if(req.url()!==url) errors.push(req.url()); });
  const page=await ctx.newPage();
  page.on("pageerror",err=>errors.push(err.message));
  page.on("console",m=>{ if(m.type()==="error") errors.push(m.text()); });
  await page.goto(url);
  assert.equal(await page.locator("#timed tr").count(),8);
  assert.equal(await page.locator("#timed td.cut").count(),4);
  assert.equal(await page.locator("#timed tr td:last-child").filter({hasText:"표시 없음"}).count(),8);
  assert.equal(await page.locator("#size").inputValue(),"100");
  await page.locator("#size").press("Home");
  assert.equal(await page.locator("#amount").textContent(),"1개");
  for (const limit of [4096,20000]) {
    await page.locator('[data-limit="'+limit+'"]').click();
    assert.deepEqual(await page.locator("#widths td:last-child").allTextContents(),
      widths.map(x=>x.reader.limits[limit].prices_text.complete+"개"));
    assert.equal(await page.locator("button[aria-pressed=true]").getAttribute("data-limit"),String(limit));
    for (const [i,trial] of trials.entries()) {
      await page.locator("#sample").selectOption({index:i});
      const tests=await page.evaluate(({trial,limit})=>{
        const find=s=>document.querySelector(s);
        const num=n=>n.toLocaleString("ko-KR");
        const costs=["native","prices"].flatMap(k=>["bytes","gzip","queries"].map(col=>num(trial[k][col])));
        if (costs.join()!==Array.from(document.querySelectorAll("#cost td"),e=>e.textContent).join()) return "cost";
        for(let n=1;n<=100;n++){
          find("#size").value=n;
          find("#size").dispatchEvent(new Event("input"));
          for(const [key,info] of Object.entries(trial.reader.limits[limit])){
            const row=find("#"+key);
            if(row.querySelector(".result").textContent!==info.complete+"개" ||
              row.querySelector(".status").textContent!==(n<=info.complete?"전체 읽음":"잘림") ||
              row.querySelector(".status+small").textContent!==num(info.lengths[n-1])+"자" ||
              row.querySelectorAll(".ok").length!==info.complete ||
              !row.querySelector(".track").children[n-1].classList.contains("mark")) return key+" "+n;
          }
        }
        return document.documentElement.scrollWidth>innerWidth?"overflow":"ok";
      },{trial,limit});
      assert.equal(tests,"ok");
    }
  }
  assert.deepEqual(errors,[]);
  await ctx.close();
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for(const width of [360,1152]) await visit(browser,width);
    console.log("Verified 3,200 offline price results at each viewport.");
  } finally { await browser.close(); }
})().catch(e=>{ console.error(e); process.exitCode=1; });
