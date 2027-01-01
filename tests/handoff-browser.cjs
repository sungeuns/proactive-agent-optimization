"use strict";
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {join} = require("node:path");

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    const p = await browser.newPage({offline:true,locale:"ko-KR"});
    const errors = [];
    p.on("pageerror",e=>errors.push(e.message));
    p.on("request",r=>{if(!r.url().startsWith("file:"))errors.push(r.url());});
    await p.goto(pathToFileURL(join(__dirname,"../docs/handoff.ko.html")).href);
    for(const width of [320,390,768,1280]){
      await p.setViewportSize({width,height:890});
      await p.click("#control");
      await p.selectOption("#scene","waive");
      assert.equal(await p.locator("#observed .row").count(),4);
      assert.match(await p.textContent("#observed"),/B · 잘못 표시/);
      await p.click("#release");
      assert.equal(await p.locator("#observed .good").count(),2);
      await p.click("#race");
      assert.equal(await p.locator("#observed .bad").count(),2);
      await p.selectOption("#scene","leave");
      assert.match(await p.textContent("#observed"),/요청 1회/);
      await p.click("#counter");
      assert.equal(await p.textContent('#timing [data-key="address"] .bad'),"35");
      await p.click("#normal");
      assert.equal(await p.textContent('#timing [data-key="address"] .good'),"50");
      await p.selectOption("#method","early");
      assert.equal(await p.textContent('#media [data-key="cart"] .bad'),"50");
      await p.selectOption("#method","address");
      assert.equal(await p.textContent('#media [data-key="cart"] .bad'),"0");
      await p.selectOption("#cap","100");
      await p.selectOption("#delay","100");
      assert.match(await p.textContent("#trade"),/8건을 놓칩니다/);
      await p.selectOption("#delay","0");
      assert.match(await p.textContent("#trade"),/0건을 놓칩니다/);
      assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
      console.log("offline",width,"ok");
    }
    const [file] = await Promise.all([p.waitForEvent("download"),p.click("#download")]);
    assert.equal(file.suggestedFilename(),"OfferWatch-Handoff.zip");
    const fs = require("node:fs");
    const hash = require("node:crypto").createHash("sha256").update(fs.readFileSync(await file.path())).digest("hex");
    assert.equal(hash,require("../results/handoff-release.json").launcher);
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
