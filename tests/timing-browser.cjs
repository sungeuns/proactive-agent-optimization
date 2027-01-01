"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const op = require("../docs/opening.js");
const prefix = path.resolve(__dirname, "..");

async function check(browser, packed) {
  const context = await browser.newContext({offline:true,serviceWorkers:"block",locale:"en-US"});
  const browserPage = await context.newPage();
  const errors = [];
  const source=pathToFileURL(path.join(prefix,packed?"artifacts/OfferWatch-Timing.ko.html":"docs/timing.html"));
  const files = new Set([source.href]);
  if (!packed) {
    for (const name of ["audit-core.js","offer.js","window.js","opening.js","timing-ui.js","site.css","timing.css"])
      files.add(new URL(name,source).href);
  }
  browserPage.on("pageerror",e=>errors.push(e.message));
  browserPage.on("request",r=>{if(!files.has(r.url())) errors.push(r.url());});
  browserPage.on("console",m=>{if (m.type()==="error") errors.push(m.text());});
  await browserPage.goto(source.href);
  browserPage.setDefaultTimeout(4000);
  const txt=sel=>browserPage.textContent("#"+sel);
  const input=(id,n)=>browserPage.locator("#"+id).fill(String(n));
  const choose=(id,v)=>browserPage.selectOption("#"+id,v);
  for(const ko of [packed,!packed]) {
    const locale=ko?"ko":"en";
    assert.equal(await browserPage.getAttribute("html","lang"),locale);
    assert.equal(await txt("sweep"),"2 → 360");
    assert.equal(await txt("b-score"),ko?"정확":"Correct");
    assert.equal(await txt("a-score"),ko?"놓침":"Missed");
    for (const width of [1440, 1024, 800, 780, 580, 412, 375, 320]) {
      await browserPage.setViewportSize({width,height:960});
      assert.equal(await browserPage.evaluate(()=>document.body.scrollWidth<=innerWidth),true,"overflow "+width);
      if(packed && ko && process.argv.includes("--capture") && [1440,375].includes(width))
        await browserPage.screenshot({path:path.join(prefix,"artifacts","timing-"+width+".png"),fullPage:true});
    }
    await input("lag",30);
    assert.equal(await txt("sweep"),"1 → 0");
    await input("wait",30);
    assert.equal(await txt("sweep"),"1 → 360");
    await input("wait",105);
    assert.equal(await txt("b-score"),ko?"놓침":"Missed");
    await choose("move","far");
    assert.equal(await txt("sweep"),"1 → 1");
    await input("wait",90);
    await choose("reader","both");
    assert.equal(await txt("sweep"),"360 → 360");
    await choose("reader","blind");
    assert.equal(await txt("sweep"),"1 → 1");
    await browserPage.click("#reset");
    await choose("scenario","withdrawn");
    assert.equal(await txt("b-score"),ko?"오알림":"Incorrect");
    for (const scenario of ["interest","revoked","cancelled"]) {
      await choose("scenario",scenario);
      assert.equal(await txt("sweep"),"0 → 0");
      assert.equal(await txt("b-score"),scenario==="revoked"?(ko?"취소됨":"Revoked"):(ko?"조용함":"Quiet"));
    }
    await choose("scenario","stale");
    assert.equal(await txt("b-score"),ko?"오알림":"Incorrect");
    await choose("verify","same");
    assert.equal(await txt("b-score"),ko?"오알림":"Incorrect");
    await choose("verify","separate");
    assert.equal(await txt("b-score"),ko?"표시 보류":"Blocked");
    await choose("scenario","sale");
    assert.equal(await txt("b-score"),ko?"정확":"Correct");
    assert.match(await txt("b-text"),/08:58:14/);
    await browserPage.click("#reset");
    await browserPage.click("#own summary");
    await browserPage.click("#check");
    assert.match(await txt("dates"),/2029-12-31T23:58:00Z/);
    await input("sku","wrong");
    assert.equal(await txt("dates"),"");
    await browserPage.click("#check");
    assert.doesNotMatch(await txt("dates"),/2029/);
    await input("sku","Q");
    await input("raw",'<img src="https://example.invalid/image">');
    await browserPage.click("#check");
    assert.doesNotMatch(await txt("dates"),/2029/);
    await input("raw",JSON.stringify(op.period(32280,32400)));
    await browserPage.click("#own summary");
    await browserPage.click("#lang");
  }
  // Read the actual document tree for both synthetic markup layouts.
  for(const layout of [0,1]) {
    const {a,b}=op.pages({start:32280,duration:120,layout});
    const dom = await browserPage.evaluate(([a,b])=>[a,b].map(s=>{
      const doc=new DOMParser().parseFromString(s,"text/html");
      return [doc.body.textContent,doc.querySelectorAll("script[type='application/ld+json']").length];
    }),[a,b]);
    assert.equal(dom[0][0],dom[1][0]);
    assert.deepEqual(dom.map(r=>r[1]),[0,1]);
  }
  await context.close();
  assert.deepEqual(errors,[]);
  console.log("PASS",packed?"packed":"source","2 languages, 8 widths, checkout boundaries, controls, raw inputs and DOM parity");
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try{await check(browser,true); await check(browser,false);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
