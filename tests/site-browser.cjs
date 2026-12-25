"use strict";
// Optional. Use the Playwright setup in research/bindings.md, then run this script.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const start = pathToFileURL(path.resolve(__dirname,"../docs/index.html"));
const allowed = new Set(["index.html","site.css","engine.js","panels.js","page.js"].map(name=>new URL(name,start).href));
const widths = [1440,1024,820,796,768,540,412,390,360,320];

async function checkLinks(page) {
  const ids = await page.locator("[id]").evaluateAll(nodes=>nodes.map(n=>n.id));
  assert.equal(new Set(ids).size,ids.length,"Duplicate HTML id");
  const links = await page.locator("a").evaluateAll(nodes=>nodes.map(n=>n.getAttribute("href")));
  for (const href of links) {
    assert.ok(href,"Missing link target");
    if (href.startsWith("#")) assert.ok(ids.includes(href.slice(1)),href);
    else {
      const url = new URL(href,start);
      if (url.protocol==="https:") continue; // External references are never visited.
      assert.equal(url.protocol,"file:",href);
      assert.ok(url.href.startsWith(new URL(".",start).href) && fs.existsSync(url),href);
    }
  }
}

async function checkReport(page,ko) {
  const rows = page.locator("#rows");
  const stats = page.locator("#stats b");
  for (const [raw,pattern] of [["{",/JSON/],["[{}]",ko?/1행/:/row 1/]]) {
    await rows.fill(raw);
    assert.equal(await page.locator("#save").isDisabled(),true);
    await page.locator("#evaluate").click();
    assert.match(await page.locator("#err").textContent(),pattern);
    assert.equal(await stats.count(),0);
  }
  await page.locator("#example").click();
  assert.deepEqual(await stats.allTextContents(),["2/4","1/4","1/3","1","1"]);
  const records = JSON.parse(await rows.inputValue());
  records[0].mode = "revoked";
  await rows.fill(JSON.stringify(records));
  await page.locator("#evaluate").click();
  assert.deepEqual(await stats.allTextContents(),["1/3","0/3","2/4","2","1"]);
  const [download] = await Promise.all([page.waitForEvent("download"),page.locator("#save").click()]);
  assert.equal(download.suggestedFilename(),"offerwatch-report.json");
  const report = JSON.parse(fs.readFileSync(await download.path(),"utf8"));
  await download.delete();
  assert.equal(report.summary.permissionViolations,2);
  assert.equal(report.details[0].status,"false");
  await page.locator("#example").click();
}

async function checkLanguage(browser,locale) {
  const ko = locale==="ko-KR";
  const lang = ko?"ko":"en";
  const context = await browser.newContext({locale,offline:true,serviceWorkers:"block"});
  const errors = [];
  context.on("request",r=>{
    if (!allowed.has(r.url()) && !r.url().startsWith("blob:")) errors.push("Unexpected page request");
  });
  await context.route(/^(?:https?|wss?):/i, route=>route.abort());
  // Exercise both clipboard paths without touching the user's system clipboard.
  await context.addInitScript(denied=>{
    Object.defineProperty(navigator,"clipboard",{value:{async writeText(value) {
      if (denied) throw new Error("Clipboard unavailable");
      window.copiedText = value;
    }}});
  },ko);
  const page = await context.newPage();
  page.setDefaultTimeout(7000);
  page.on("pageerror",e=>errors.push(e.message));
  page.on("console",msg=>{if (msg.type()==="error") errors.push(msg.text());});
  await page.goto(start.href);
  const text = id=>page.locator("#"+id).textContent();
  assert.equal(await page.locator("html").getAttribute("lang"),lang);
  assert.equal(await text("gain"),ko?"+78.75%p":"+78.75 pp");
  assert.equal(await text("base"),"12.5%");
  assert.equal(await text("combo"),"91.25%");
  await checkLinks(page);
  assert.match(await page.locator("#audit-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  assert.match(await page.locator("#intent-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  assert.match(await page.locator("#bench-link").getAttribute("href"), new RegExp("lang="+lang+"$"));
  for (const width of widths) {
    await page.setViewportSize({width,height:980});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,lang+" overflow at "+width);
  }
  await page.setViewportSize({width:ko?390:1280,height:880});
  for (const [scenario,count] of [["match",1],["revoked",0],["expired",0],["duplicate",1]]) {
    await page.locator("#cases label").filter({has:page.locator('input[value="'+scenario+'"]')}).click();
    assert.deepEqual((await text("receipt")).match(/\d+/g),[String(count)]);
    assert.equal(await page.locator("#steps li").count(),3);
    assert.equal(await page.locator("#decision.quiet").count(),1-count);
    if (scenario==="duplicate") assert.match(await text("reason"),/12:02/);
  }
  await page.locator("#cases input:checked").press("ArrowRight");
  assert.equal(await page.locator("#cases input:checked").getAttribute("value"),"match");
  await page.locator("#lag").fill("60");
  assert.equal(await text("combo"),"12.5%");
  await page.locator("#reset").click();
  assert.equal(await text("combo"),"91.25%");
  const numbers=page.locator("#comparison b");
  assert.equal(await numbers.count(),5);
  assert.match(await numbers.nth(2).textContent(),/19,152/);
  await page.selectOption("#metric","timely");
  assert.match(await numbers.first().textContent(),/12,480/);
  await page.selectOption("#panel","page_30");
  assert.deepEqual(await numbers.allTextContents(),Array(5).fill("0% · 0"));
  await page.selectOption("#metric","hit");
  await page.selectOption("#panel","lag_60");
  assert.equal(await numbers.nth(1).textContent(),"0% · 0");
  await checkReport(page,ko);
  await page.locator("#copy").click();
  await page.waitForFunction(()=>document.getElementById("copy-status").textContent.length>0);
  const copied = await page.evaluate(()=>window.copiedText || window.getSelection().toString());
  assert.equal(copied,await text("cmd"));
  await page.locator("#lang").click();
  assert.equal(await page.locator("html").getAttribute("lang"),ko?"en":"ko");
  assert.equal(await text("gain"),ko?"+78.75 pp":"+78.75%p");
  assert.equal(await text("copy-status"),"");
  await context.close();
  assert.deepEqual(errors,[]);
  console.log("PASS",locale,widths.length,"widths, watch scenarios, keyboard, timing, grading, download, copy and locale change");
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    console.log("Offline Chromium",browser.version());
    for (const locale of ["en-US","ko-KR"]) await checkLanguage(browser,locale);
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1;});
