"use strict";
// Offline Chromium. Pass an extracted standalone file as the optional argument.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");

const root = resolve(__dirname, "..");
const url = pathToFileURL(resolve(process.argv[2] || resolve(root, "docs/start-card.ko.html"))).href;
const control = JSON.parse(execFileSync("python3",["-B","-c",String.raw`
import json
from tools.sale_times import render,FORMATS
from tools.start_card import example
sample = example()
rows = [
    sample,
    {"sku":"A" + "_.9-b"*9 + "W123","feed":"2032-03-01T00:15+1400","saved":"2032-02-29T10:15Z"},
    {"sku":"B","feed":"2032-03-14T03:00:01-04:00","saved":"2032-03-14T07:00:01.000000000Z"},
    {"sku":"C","feed":"2032-02-28T21:04:05+0530","saved":"2032-02-28T15:34:05Z"},
]
for row in rows:
    row["expected"] = {
        zone: {kind:render({"sku":row["sku"],"validFrom":row["saved"]},kind,zone=="ko")
               for kind in FORMATS}
        for zone in ("ko","utc")
    }
print(json.dumps(rows))
`],{cwd:root, encoding:"utf8",timeout:5000}));

async function check(browser,width,timezoneId) {
  const context=await browser.newContext({
    viewport:{width,height:900},locale:"ko-KR",timezoneId,offline:true,serviceWorkers:"block"
  });
  const issues=[];
  context.on("request",r=>{if (r.url()!==url) issues.push(r.url());});
  context.on("weberror",e=>issues.push(e.error().message));
  await context.route("**/*",r=>r.request().url()===url?r.continue():r.abort());
  const page=await context.newPage();
  page.setDefaultTimeout(5000);
  page.on("console",m=>{if (m.type()==="error") issues.push(m.text());});
  const f=id=>page.locator("#"+id);
  const radio=(name,value)=>page.locator('input[name="'+name+'"][value="'+value+'"]');
  const now="2032-02-25T00:00:00Z";
  await page.clock.install({time:new Date("2032-02-24T23:59:00Z")});
  await page.goto(url);
  await page.clock.pauseAt(new Date(now));
  async function status(which) {
    const ready=which==="ready";
    assert.equal(await f("result").getAttribute("data-state"),which);
    assert.equal(await f("selectAll").isEnabled(),ready);
    assert.equal(await f("approved").isChecked(),ready);
    if (!ready) {
      assert.equal(await f("output").inputValue(),"");
      assert.equal(await f("preview").textContent(),"");
      assert.equal(await f("preview").isVisible(),false);
    }
    assert.equal(await page.locator("script").count(),1);
    assert.equal(await page.locator("script[type],time,iframe,img,a,form,input[type=file]").count(),0);
    const overflow=await page.evaluate(()=>Array.from(document.querySelectorAll(
      "html,body,section,fieldset,p,textarea,button"
    )).filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1).map(el=>el.id || el.tagName));
    assert.deepEqual(overflow,[],"Unexpected overflow at "+width+" in "+which+" "+overflow);
  }
  async function fill(row) {
    for (const key of ["sku","feed","saved"]) await f(key).fill(row[key]);
  }
  try {
    await status("empty");
    for (const [i,row] of control.entries()) {
      if (i===0) {
        await f("sample").click();
        for (const key of ["sku","feed","saved"]) assert.equal(await f(key).inputValue(),row[key]);
        assert.match(await f("clock").textContent(),/가상 실습/);
      } else {
        await fill(row);
        assert.doesNotMatch(await f("clock").textContent(),/가상 실습/);
      }
      await status("pending");
      await f("approved").check();
      for (const [zone,variants] of Object.entries(row.expected)) {
        await radio("zone",zone).check();
        for (const [kind,expected] of Object.entries(variants)) {
          await radio("format",kind).check();
          await status("ready");
          assert.equal(await f("output").inputValue(),expected);
          assert.equal(await f("preview").isVisible(),kind!=="json");
          if (kind!=="json") assert.equal(await f("preview").textContent(),variants.plain.slice(3,-4));
        }
      }
      await f("selectAll").click();
      assert.equal(await f("output").evaluate(e=>e.selectionStart===0 && e.selectionEnd===e.value.length),true);
      await f("approved").uncheck();
      await status("pending");
      await f("approved").check();
    }
    await f("saved").fill("2032-02-28T15:34:06Z");
    await status("invalid");
    assert.match(await f("error").textContent(),/다릅니다/);
    await f("clear").click();
    await status("empty");
    if (width===320) {
      for (const value of [
        "2032-02-25T00:00:00Z", "2032-03-27T00:00:01Z",
        "2032-02-30T01:00Z","2032-02-29T24:00Z","2032-02-29T00:60Z",
        "2032-02-29T01:02:60Z","2032-02-29T01:02:03.1Z","2032-02-29T01:02",
        "2032-02-29T01:02-00:00","2032-02-29T01:02-1401","2032-02-29T01:02+09:60"
      ]) {
        await fill({sku:"A",feed:value,saved:value});
        await status("invalid");
      }
      for (const sku of ["<img>","=","공개","_name","abc ","F".repeat(51)]) {
        await fill({...control[1],sku});
        await status("invalid");
      }
      await fill({sku:"A",feed:"2032-03-27T00:00Z",saved:"2032-03-27T00:00Z"});
      await status("pending");
      await f("approved").check();
      await status("ready");
      await f("selectAll").click();
      await page.clock.fastForward(60000);
      assert.equal(await f("output").evaluate(e=>e.selectionStart===0 && e.selectionEnd===e.value.length),true);
      await f("sku").fill("B");
      await status("pending");
      await fill({sku:"C",feed:"2032-02-25T00:01:01Z",saved:"2032-02-25T00:01:01Z"});
      await f("approved").check();
      await status("ready");
      await page.clock.fastForward(1100);
      await status("invalid");
    }
    await f("sample").click();
    await f("approved").check();
    await status("ready");
    await f("clear").click();
    await status("empty");
    assert.equal(await page.evaluate(()=>[localStorage.length,sessionStorage.length].join(",")),"0,0");
    assert.deepEqual(issues,[]);
  } finally {await context.close();}
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for (const [width,zone] of [[320,"Asia/Seoul"],[390,"America/New_York"],[834,"Asia/Kolkata"],[1440,"UTC"]])
      await check(browser,width,zone);
    console.log("Start card matches Python for 4 inputs × 4 outputs × 2 clocks × 4 viewports. Invalid dates, approval, expiry, reset and offline checks passed.");
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
