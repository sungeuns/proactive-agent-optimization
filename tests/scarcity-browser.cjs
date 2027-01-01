"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const path=require("node:path");

(async()=>{
  const browser=await chromium.launch({headless:true});
  const errors=[];
  try {
    const p=await browser.newPage({offline:true,locale:"ko-KR"});
    p.on("pageerror",e=>errors.push(e.message));
    p.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url());});
    await p.goto(pathToFileURL(path.resolve(__dirname,"../docs/scarcity.ko.html")).href);
    for(const width of [320,390,768,1280]){
      await p.setViewportSize({width,height:850});
      await p.click("#reset");
      assert.equal(await p.textContent("#mean"),"3.75곳");
      assert.equal(await p.locator("#dots i").count(),100);
      await p.click("#edge");
      assert.match(await p.textContent("#timing"),/24개/);
      await p.click("#stress");
      assert.equal(await p.textContent("#chance"),"53.33%");
      await p.selectOption("#floor","1");
      await p.selectOption("#fallback","1");
      assert.match(await p.textContent("#sizes"),/33곳 → 33곳 → 34곳/);
      await p.click("#none");
      assert.match(await p.textContent("#timing"),/허가하지/);
      assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      console.log("offline",width,"ok");
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
