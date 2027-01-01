"use strict";
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {join} = require("node:path");
const fs=require("node:fs");
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  const p=await browser.newPage({offline:true,locale:"ko-KR"});
  const errors=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url());});
  await p.goto(pathToFileURL(join(__dirname,"../docs/notice.ko.html")).href);
  for(const width of [320,390,768,1280]){
   await p.setViewportSize({width,height:920});
   await p.click("#main");
   await p.selectOption("#case","raise");
   assert.match(await p.textContent('#lanes [data-arm="notice"]'),/B · 적중/);
   await p.click("#fast");
   await p.click("#lost");
   assert.match(await p.textContent('#summary'),/5 \/ 7/);
   await p.click("#window");
   await p.selectOption("#case","silent");
   assert.equal(await p.locator("#lanes .bad").count(),2);
   await p.click("#live");
   assert.match(await p.textContent('#lanes [data-arm="room"]'),/짧은 표시/);
   await p.selectOption("#month","pooled");
   await p.selectOption("#scope","higher");
   await p.selectOption("#batch","raw");
   assert.match(await p.textContent("#ratio"),/9.75/);
   await p.selectOption("#month","summer");
   assert.match(await p.textContent("#ratio"),/9.14/);
   await p.selectOption("#month","all");
   await p.selectOption("#scope","item");
   assert.match(await p.textContent("#numbers"),/15,217/);
   await p.selectOption("#scope","higher");
   await p.selectOption("#batch","raw");
   assert.match(await p.textContent("#ratio"),/10.22/);
   await p.selectOption("#batch","sent");
   assert.doesNotMatch(await p.textContent("#ratio"),/10.22/);
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   console.log("offline",width,"ok");
  }
  const [file]=await Promise.all([p.waitForEvent("download"),p.click("#download")]);
  assert.equal(file.suggestedFilename(),"OfferWatch-Notice.zip");
  const root=join(__dirname,".."),local=join(root,"artifacts",file.suggestedFilename());
  const expected=fs.readFileSync(fs.existsSync(local)?local:join(root,file.suggestedFilename()));
  assert.deepEqual(fs.readFileSync(await file.path()),expected);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
