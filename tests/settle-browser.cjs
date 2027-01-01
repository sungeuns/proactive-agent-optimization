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
  await p.goto(pathToFileURL(join(__dirname,"../docs/settle.ko.html")).href);
  for(const width of [320,390,768,1280]){
   await p.setViewportSize({width,height:920});
   await p.selectOption("#build","control");
   await p.click("#slow");
   assert.match(await p.textContent('#lanes [data-policy="guard"]'),/B · 적중/);
   await p.click("#short");
   assert.match(await p.textContent('#lanes [data-policy="guard"]'),/편집 확인 실패/);
   await p.click("#lost");
   assert.match(await p.textContent('#lanes [data-policy="guard"]'),/오류/);
   await p.selectOption("#build","release");
   await p.selectOption("#metric","strict");
   assert.equal(await p.locator("#lanes .lane").count(),5);
   await p.selectOption("#reserve","-1");
   assert.match(await p.textContent("#budget"),/113건/);
   await p.selectOption("#reserve","350");
   assert.match(await p.textContent("#budget"),/시작 0건/);
   await p.selectOption("#slots","4");
   await p.selectOption("#deadline","950");
   assert.match(await p.textContent('#queue [data-policy="device"]'),/17 \/ 24/);
   await p.selectOption("#deadline","1050");
   assert.match(await p.textContent('#queue [data-policy="hold"]'),/24 \/ 24/);
   await p.selectOption("#period","first");
   await p.selectOption("#scope","all_three");
   assert.match(await p.textContent("#numbers"),/75,515/);
   assert.match(await p.textContent("#ratio"),/4.12/);
   await p.selectOption("#scope","sku");
   assert.match(await p.textContent("#ratio"),/11.84/);
   await p.selectOption("#period","additional");
   assert.match(await p.textContent("#ratio"),/13.89/);
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   console.log("offline",width,"ok");
  }
  const [file]=await Promise.all([p.waitForEvent("download"),p.click("#download")]);
  assert.equal(file.suggestedFilename(),"OfferWatch-Settle.zip");
  const root=join(__dirname,".."),local=join(root,"artifacts",file.suggestedFilename());
  const expected=fs.readFileSync(fs.existsSync(local)?local:join(root,file.suggestedFilename()));
  assert.deepEqual(fs.readFileSync(await file.path()),expected);
  const [extra]=await Promise.all([p.waitForEvent("download"),p.click("#extras")]);
  assert.equal(extra.suggestedFilename(),"OfferWatch-Settle-Extras.zip");
  const bytes=await p.evaluate(()=>data.extra);
  assert.deepEqual(fs.readFileSync(await extra.path()),Buffer.from(bytes,"base64"));
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
