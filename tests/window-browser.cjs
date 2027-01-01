"use strict";
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {pathToFileURL}=require("node:url");
const {resolve}=require("node:path");
const {execFileSync}=require("node:child_process");
const read=file=>JSON.parse(readFileSync(file));
const report=read("results/end-patch.json");
const hist=read("results/change-history.json");
const source=resolve(process.argv[2]||"docs/window.ko.html");
const expected=JSON.parse(execFileSync("python3",["-B","-c",`
import json
from tools.cart_window import evaluate,DEMO
print(json.dumps({k:{str(n):evaluate(**(v|{"watch":v["watch"]|{"lead":n}}))=="candidate" for n in (90,180,299,300)} for k,v in json.loads(DEMO.read_bytes())["cases"].items()}))
`]));
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
 const page=await browser.newPage({offline:true,serviceWorkers:"block",locale:"ko-KR"});
 const errors=[];
 page.on("pageerror",e=>errors.push(e.message));
 page.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url())});
 await page.goto(pathToFileURL(source).href);
 const $=id=>page.locator("#"+id);
 assert.equal(await $("line").textContent(),"후보");
 assert.equal(await $("old").textContent(),"보류");
 assert.equal(await $("native").textContent(),"후보");
 for(const [key,group] of Object.entries(report)){
   const t=group.total,d=hist[key].before_7d_exclude_public_delta.last_step_only;
   assert.deepEqual(await page.evaluate(key=>panels[key],key),[t.gained+t.lost,d.missed_lost+d.missed_gained,t.gained,t.lost,t.recheck,t.all,t.keyed_best,t.best,t.base_gzip]);
   await page.locator('[data-set="'+key+'"]').click();
   assert.equal(await page.locator('[data-set="'+key+'"]').getAttribute("aria-pressed"),"true");
   assert.ok((await $("missed").textContent()).startsWith((d.missed_lost+d.missed_gained).toLocaleString("ko-KR")+" /"));
 }
 assert.equal(await page.locator("#scenario option").count(),Object.keys(expected).length);
 await page.locator("details").evaluateAll(items=>items.forEach(d=>d.open=true));
 for(const width of [320,390,768,1280]){
  await page.setViewportSize({width,height:820});
  for(const [key,checks] of Object.entries(expected)){
   await $("scenario").selectOption(key);
   for (const [lead,value] of Object.entries(checks)){
    await $("lead").selectOption(lead);
    assert.equal(await $("line").textContent(),value?"후보":"보류",key+" "+lead);
    assert.equal(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),true,key+" "+width);
   }
  }
 }
 assert.deepEqual(errors,[]);
 console.log("48 case/lead combinations × 4 widths, two historical panels and offline controls passed");
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
