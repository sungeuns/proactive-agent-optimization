"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const crypto = require("node:crypto");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname,"..");
const stem = "lantern-latch-pulse-gap-window-priority";
const tool = path.join(root,"tools",stem.replaceAll("-","_")+".cjs");
const file = path.join(root,"docs",stem+".ko.html");
const source = fs.readFileSync(file,"utf8");
const { panels } = JSON.parse(fs.readFileSync(path.join(root,"results/measured",stem+".json")));
const api = require(tool);

test("sealed page bundles the measured panels, program and bounded example", () => {
  const data = JSON.parse(source.match(/const evidence = (.+);/)[1]);
  assert.deepEqual(data,panels);
  assert.deepEqual(Buffer.from(source.match(/bytes\('([A-Za-z0-9+/=]+)'\)/)[1],"base64"),fs.readFileSync(tool));
  assert.ok(source.includes(fs.readFileSync(tool,"utf8").trim()));
  assert.match(source,/connect-src 'none'/);
  assert.doesNotMatch(source,/\b(?:eval|fetch|XMLHttpRequest|localStorage|sessionStorage|innerHTML)\b/);
  for(const name of ["script","style"]) {
    const code = source.split("<"+name+">")[1].split("</"+name+">")[0];
    const hash = crypto.createHash("sha256").update(code).digest("base64");
    assert.ok(source.includes(name+"-src 'sha256-"+hash+"'"));
  }
  const { catalog, applied } = api.sample();
  const [book,pen] = api.parse(catalog,applied).map(api.analyze);
  assert.deepEqual(book.bands[2],{ low:99000,high:101999,entries:1,current:900000,history:3595370,extra:2695370,same:895370 });
  assert.ok(pen.bands.every(b => b.extra===0));
});

test("real local files, stale input, downloads, 48 rankings and all attempt policies",
  {skip: process.env.LANTERN_FEED_BROWSER !== "1",timeout:90000}, async () => {
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({ offline:true, locale:"ko-KR", serviceWorkers:"block" });
    const errors = [];
    page.setDefaultTimeout(4500);
    page.on("request",r=>{ if(!r.url().startsWith("file:"))errors.push(r.url()); });
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",e=>{ if(e.type()==="error")errors.push(e.text()); });
    await page.goto(pathToFileURL(file).href);
    const $ = id => page.locator("#"+id);
    const choose = (id,value) => $(id).selectOption(value);
    const show = (...ids) => Promise.all(ids.map(id=>$(id).textContent()));
    const fmt = n=>n.toLocaleString("ko-KR",{maximumFractionDigits:2});
    const fit = async width => {
      await page.setViewportSize({width,height:880});
      const problems = await page.evaluate(()=>{
        const issues=[...document.querySelectorAll("select,button,.scoreboard span")]
          .filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+1)
          .map(e=>[e.id,e.scrollWidth,e.clientWidth]);
        if (document.documentElement.scrollWidth>innerWidth) issues.push("overflow");
        return issues;
      });
      assert.deepEqual(problems,[],"width "+width+" "+JSON.stringify(problems));
    };
    await page.locator("details").evaluateAll(all=>all.forEach(x=>x.open=true));
    assert.deepEqual(await show("current","history","extra","same"),["0.25","0.999","0.749","0.249"]);
    for(const w of [320,340,360,390,412,480,540,600,601,670,671,820,1024,1440]) await fit(w);
    await $("cap").fill("100,000");
    assert.equal(await $("results").isHidden(),true);
    await $("bands").locator("button").first().press("Enter");
    assert.equal(await $("cap").inputValue(),"99000");
    await choose("sku","PEN");
    assert.deepEqual(await show("current","history","extra"),["1","1","0"]);
    const {catalog,applied}=api.sample();
    await $("shortlist").locator("button").first().press("Enter");
    assert.equal(await $("sku").inputValue(),"BOOK");
    assert.equal(await $("cap").inputValue(),"99000");
    await $("cap").fill("100123");
    const saved = page.waitForEvent("download");
    await $("export").press("Enter");
    const csv = await saved;
    assert.equal(csv.suggestedFilename(),"offerwatch-products.csv");
    const output = fs.readFileSync(await csv.path(),"utf8");
    assert.ok(!output.includes("100123"));
    assert.deepEqual(output.trim().split("\n").slice(1),[
      "BOOK,3,2,3000,99000,101999,2695370,895370",
      "PEN,1,1,0,2800,3199,0,0",
    ]);
    await csv.delete();
    for(const [id,expected] of [["catalogSample",Buffer.from(catalog)],["appliedSample",Buffer.from(applied)],["tool",fs.readFileSync(tool)]]) {
      const output=page.waitForEvent("download");
      await $(id).press("Enter");
      const blob=await output;
      assert.deepEqual(fs.readFileSync(await blob.path()),expected);
      await blob.delete();
    }
    const selectFile=(id,body)=>$(id).setInputFiles({name:id+".csv",mimeType:"text/csv",buffer:Buffer.from(body)});
    const sku="M".repeat(32);
    await selectFile("catalog","item,low_krw,high_krw\n"+sku+",1,999999999999\n");
    await selectFile("applied","item,rev,at_ms,total_krw,in_stock\n"+sku+",1,0,100000,1\n"+sku+",2,10000,90000,1\n");
    await $("load").click();
    await $("results").waitFor({state:"visible"});
    assert.equal(await $("sku").inputValue(),sku);
    await $("cap").fill("999999999999");
    assert.deepEqual(await show("entries","extra"),["0","0"]);
    await fit(320);
    assert.equal(await $("shortlist").locator("button").count(),1);
    await selectFile("applied","missing");
    assert.ok(await $("portfolio").isHidden());
    assert.ok(await $("export").isDisabled());
    assert.equal(await $("results").isHidden(),true);
    await $("load").click();
    await page.waitForFunction(()=>document.querySelector("#status").classList.contains("error"));
    assert.equal(await $("sku").isDisabled(),true);
    // Simulate a stale read finishing after the user switches back to the demo.
    await selectFile("applied","still invalid");
    await page.evaluate(()=>{
      const f=document.querySelector("#applied").files[0];
      f.arrayBuffer=()=>new Promise(resolve=>{window.complete=()=>resolve(new ArrayBuffer(0));});
      document.querySelector("#load").click();
      document.querySelector("#demo").click();
      window.complete();
    });
    assert.deepEqual(await show("extra"),["0.749"]);
    let checked=0;
    for(const [year,record] of Object.entries(panels)) {
      await choose("period",year);
      for(const [rate,cap] of Object.entries(record.caps)) {
        await choose("discount",rate);
        for(const [rule,stats] of Object.entries(cap.arms)) {
          await choose("rule",rule);
          for(const [metric,count] of Object.entries(stats))
            assert.equal(await $(metric).textContent(),fmt(count)+"건",rule+" "+metric);
        }
        for(const unit of ["seller","pair"]) {
          const g=cap[unit];
          await choose("unit",unit);
          for(const key of ["0","1","5","10"]) {
            await choose("share",key);
            for(const signal of ["frequency","changes","hidden"]) {
              const b=g[signal][key];
              const part=(b.slots-b.above)/b.tied;
              const strict=b.head.strict+b.edge.strict*part;
              const reg=b.head.registered+b.edge.registered*part;
              assert.deepEqual(await show(signal+"N",signal+"U",signal+"R"),
                [fmt(strict),fmt(b.success+part*b.border),fmt(strict*10000/reg)]);
              assert.equal(await $("randomN").textContent(),fmt(g.known.strict*b.slots/g.eligible));
            }
            checked++;
          }
        }
      }
    }
    assert.equal(checked,48);
    await fit(320);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
});
