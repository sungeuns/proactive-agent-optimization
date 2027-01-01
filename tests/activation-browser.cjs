"use strict";
// Offline browser vs actual Woo response counts and both public ZIP entry points.
const {chromium}=require("playwright"), assert=require("node:assert/strict");
const {readFileSync,mkdtempSync,writeFileSync,rmSync}=require("node:fs");
const {join,resolve}=require("node:path"),{tmpdir}=require("node:os"),{pathToFileURL}=require("node:url");
const {execFileSync}=require("node:child_process");
const source=resolve(process.argv[2]||"docs/activation.ko.html");
const bundle=resolve(process.argv[3]||"artifacts/OfferWatch-Card.zip");
const trial=JSON.parse(readFileSync("results/activation-batch.json"));
const run=(...args)=>JSON.parse(execFileSync("python3",["-B","-I",bundle,"watch",...args]));
(async()=>{
 const browser=await chromium.launch({headless:true});
 const folder=mkdtempSync(join(tmpdir(),"ow-activation-"));
 try{
 const p=await browser.newPage({offline:true,timezoneId:"America/Toronto",serviceWorkers:"block"});
 const errors=[];p.on("pageerror",e=>errors.push(e.message));p.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url())});
 await p.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{writeText:async s=>{window.copied=s}}}));
 await p.goto(pathToFileURL(source).href);
 const $=id=>p.locator("#"+id), contents=id=>$(id).textContent();
 const times=()=>p.locator("#agenda li").allTextContents();
 const dates=async d=>{for(const [id,v] of Object.entries(d))await $(id).fill("2027-01-18T09:"+v)};
 for(const [n,phase] of [[0,"idle"],[1,"one"],[10,"ten"],[100,"all"]]){
   await p.locator('[data-n="'+n+'"]').click();
   for(const [id,method] of [["all","ids"],["cap","budget"],["sale","sale"]]){
      const rows=trial.waves[phase].reads[method].row.values;
      const matched=rows.filter(r=>r.is_in_stock&&r.is_purchasable&&!r.is_on_backorder&&+r.prices.price<=98000);
      assert.equal(await contents(id),matched.length+" / 80");
   }
 }
 await dates({open:"00",end:"01:10",now:"00",expires:"02"});
 assert.deepEqual(await times(),[0,4,8].map(s=>"2027-01-18 09:00:0"+s));
 await $("checks").selectOption("1");assert.equal((await times()).length,1);
 await $("checks").selectOption("2");assert.equal((await times()).length,2);
 await dates({now:"00:08"});assert.equal((await times()).length,1);
 await dates({now:"00:09"});assert.match(await contents("agenda"),/보류/);
 await $("late").click();assert.equal((await times()).length,3);
 await $("lead").fill("-1");assert.equal((await times()).length,0);
 await $("reset").click();assert.equal((await times()).length,3);
 await $("hundred").click();
 for(const width of [320,360,390,520,650,690,768,900,1024,1440]){
   await p.setViewportSize({width,height:910});
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width));
 }
 const path=await contents("path");
 assert.ok(!/START|98000|on_sale|max_price/.test(path));
 await $("copy").click();assert.equal(await p.evaluate(()=>window.copied),path);
 const [download]=await Promise.all([p.waitForEvent("download"),$("save").click()]);
 const watches=await download.path(),rows=JSON.parse(readFileSync(watches));
 assert.equal(rows.length,100);
 assert.deepEqual(rows.map(r=>r.id),trial.prepared.row.rows.map(r=>r[1]));
 assert.deepEqual(run("plan",watches).requests,[path]);
 const page=join(folder,"page.json");
 for(const step of ["before","idle","one","ten","all"]){
   writeFileSync(page,JSON.stringify(trial.waves[step].reads.ids.row.values));
   const got=run("review",watches,page);
   assert.equal(got.confirm_cart.length,step==="before"?0:80);assert.deepEqual(got.unknown,[]);
 }
 await download.delete();
 await $("ceiling").fill("60000");assert.equal(await contents("path"),path);
 await $("reduction").fill("10000");assert.equal(await contents("path"),path);
 for(const text of ["","1,a\n1,b","1,a\n2,A","15,x<script>","01,A","2,ABC,10","5,x\n\n6,y","1,a\n".repeat(101)]){
   await $("rows").fill(text);assert.equal(await contents("path"),"");assert.ok(await $("save").isDisabled());
 }
 await $("single").click();
 await $("ceiling").fill("0");assert.ok(await $("save").isDisabled());
 assert.deepEqual(errors,[]);
 console.log("4 measured filter states, 10 widths, timing, offline ZIP plan & review of 500 item observations passed");
 }finally{await browser.close();rmSync(folder,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exitCode=1});
