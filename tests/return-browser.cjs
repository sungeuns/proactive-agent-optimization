"use strict";
const {chromium}=require("playwright"),assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {pathToFileURL}=require("node:url"),{resolve}=require("node:path");
const source=resolve(process.argv[2]||"docs/return.ko.html");
const sample=JSON.parse(readFileSync("results/return-card-paired.json"));
const expected=JSON.parse(require("node:child_process").execFileSync("python3",["-B","-c",[
 "import json","from optional.return_card import cards,PAIRED","print(json.dumps(cards(json.loads(PAIRED.read_bytes())['base'],False)))"
].join("\n")]));
const day=t=>new Date((t+32400)*1000).toISOString().slice(0,19);
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
 const p=await browser.newPage({offline:true,timezoneId:"America/New_York",locale:"ko-KR",serviceWorkers:"block"});
 const errors=[];p.on("pageerror",e=>errors.push(e.message));p.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url())});
 await p.addInitScript(()=>Object.defineProperty(navigator,"clipboard",{value:{writeText:async s=>{window.last=s}}}));
 await p.goto(pathToFileURL(source).href);
 const $=id=>p.locator("#"+id),msg=()=>$("outcome").textContent();
 assert.equal(await $("save").isEnabled(),true);
 await $("start").fill(day(sample.base-3600));
 await $("end").fill(day(sample.base+240));
 for(const [key,html] of Object.entries(expected)){
   const [lang,style,kind]=key.split("-");
   await $("language").selectOption(lang);
   await $("style").selectOption(style);
   await $("event").fill(kind==="next"?"event-5":"event-4");
   await $("end").fill(day(sample.base+(kind==="late"?40:240)));
   assert.equal(await $("code").inputValue(),html,key);
   for(const role of ["admin","author"]){
     const body=sample.fresh[role+"-"+key].body;
     await $("returned").fill(body);
     assert.match(await msg(),/여섯 값이 일치/,role+key);
     if(role==="admin")assert.match(await msg(),/선택한 양식도 유지/);
   }
 }
 await $("style").selectOption("both");
 for(const width of [320,360,390,550,768,912,1024,1440]){
   await p.setViewportSize({width,height:840});
   await $("sample").click();assert.match(await msg(),/양식도 유지/);
   await $("author").click();assert.match(await msg(),/원래 양식과 다릅니다/);
   await $("text").click();assert.match(await msg(),/문장만으로/);
   await $("wrong").click();assert.match(await msg(),/보류/);
   await $("markup").evaluate(el=>{el.open=true});
   assert.ok(await p.evaluate(()=>document.body.scrollWidth<=innerWidth),String(width));
 }
 await $("copy").click();assert.equal(await p.evaluate(()=>window.last),await $("code").inputValue());
 const [download]=await Promise.all([p.waitForEvent("download"),$("save").click()]);
 assert.equal(readFileSync(await download.path(),"utf-8"),await $("code").inputValue());
 await $("file").setInputFiles(await download.path());
 await p.waitForFunction(()=>document.getElementById("outcome").textContent.includes("양식도 유지"));
 await download.delete();
 await $("style").selectOption("cue");
 await $("language").selectOption("ko");
 await $("event").fill("95000");
 assert.equal(await $("cueHelp").isVisible(),true);
 assert.ok((await $("code").inputValue()).includes("행사 #<span>95000</span>"));
 await $("text").click();assert.match(await msg(),/문장만으로/);
 await $("author").click();assert.match(await msg(),/선택한 양식도 유지/);
 const live=()=>$("liveResult").textContent();
 await $("drift").click();assert.match(await live(),/연습용 값.*종료 시각 불일치/);
 await $("livePrice").fill("97000");assert.match(await live(),/할인가 불일치/);
 assert.equal(await $("liveEnd").inputValue(),"");
 await $("livePrice").fill("95000");assert.match(await live(),/종료 시각이 아직/);
 await $("liveEnd").fill(await $("end").inputValue());assert.match(await live(),/1단계와 일치/);
 await $("livePrice").fill("9.5");assert.match(await live(),/정수/);
 await $("event").fill("event-4");assert.equal(await $("liveEnd").inputValue(),"");
 await $("drift").click();await $("resetLive").click();
 await $("language").selectOption("custom");
 assert.ok(await $("editor").isVisible());
 assert.ok(await $("style").isDisabled());
 const custom=JSON.parse(require("node:child_process").execFileSync("python3",["-B","-c",[
    "from optional.unseen_extra import templates","import json","print(json.dumps(dict(templates())))"
 ].join("\n")]));
 const saved=JSON.parse(readFileSync("results/unseen-store.json")).rows;
 const keys={sku:"상품",identifier:"행사",price:"가격",priceCurrency:"통화",validFrom:"시작",validThrough:"마감"};
 await $("sku").fill("LT-83");await $("event").fill("105000");await $("cost").fill("105000");
 await $("start").fill("2027-03-01T18:00");await $("end").fill("2027-03-02T20:00:10");
 for(const [slug,template] of Object.entries(custom)){
   await $("phrase").fill(template.replace(/\{(\w+)\}/g,(_,name)=>"{"+keys[name]+"}"));
   assert.equal(await $("code").inputValue(),saved[slug].cue.start.html,slug);
   await $("returned").fill(saved[slug].cue.start.html);assert.match(await msg(),/양식도 유지/);
 }
 const [base]=await Promise.all([p.waitForEvent("download"),$("reference").click()]);
 const html=readFileSync(await base.path(),"utf-8");
 assert.ok(html.includes('data-ow-field="price">105000</span>'));
 await base.delete();
 await $("text").click();assert.match(await msg(),/문장만으로/);
 await $("wrong").click();assert.match(await msg(),/보류/);
 for(const phrase of ["{상품}", "<img onerror=run>","{행사} {행사} {상품} {가격} {통화} {시작} {마감}", "{행사} {상품} {가격} {통화} {시작} {마감}\u202e"]){
   await $("phrase").fill(phrase);assert.equal(await $("code").inputValue(),"");assert.ok(await $("save").isDisabled());
 }
 await $("restorePhrase").click();assert.ok(await $("save").isEnabled());
 for(const width of [320,390,960,1440]){
   await p.setViewportSize({width,height:800});
   assert.ok(await p.evaluate(()=>document.body.scrollWidth<=innerWidth),String(width));
 }
 await $("returned").fill('<img src=x onerror="window.run=true">');
 assert.match(await msg(),/보류/);assert.equal(await p.evaluate(()=>window.run),undefined);
 await $("file").setInputFiles({name:"large.txt",mimeType:"text/plain",buffer:Buffer.alloc(8193)});
 assert.match(await msg(),/8,192/);
 for(const [key,value] of [["event","SALE-UPPER"],["sku","<bad>"],["end",day(sample.base-3600)],["cost","1.2"]]){
  const original=await $(key).inputValue();
  await $(key).fill(value);assert.equal(await $("save").isDisabled(),true,key);assert.equal(await $("code").inputValue(),"");
  await $(key).fill(original);assert.equal(await $("save").isDisabled(),false);
 }
 assert.deepEqual(errors,[]);
 console.log("60 snippets, 120 real saved bodies, 8 widths, read-only review, export, input and offline checks passed");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
