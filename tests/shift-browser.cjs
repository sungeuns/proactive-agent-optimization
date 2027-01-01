"use strict";
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {join} = require("node:path");
const fs = require("node:fs");
const root = join(__dirname, "..");
const local = pathToFileURL(join(root, "docs/shift.ko.html")).href;
const data = JSON.parse(fs.readFileSync(join(root, "results/shift-live.json"), "utf8"));

async function estimates(p) {
  const input = async (counts, regex) => {
    for (const [i,id] of ["n","base","gain","loss"].entries()) await p.fill("#"+id,String(counts[i]));
    assert.match(await p.textContent("#estimate"),regex);
  };
  await input([1000,7,63,0], /10배는 이미 도달.*100배는 630건/);
  await input([1000,7,63,1], /10배는 1건.*100배는 631건/);
  await input([100,1,99,0], /100배는 이미 도달/);
  await input([100,0,100,0], /정의되지/);
  await input([100,100,0,100], /현재 0.00배/);
  await input([1000,100,15,0], /현재 1.15배/);
  for (const bad of [[0,0,0,0],[10,4,7,0],[10,4,6,5],[10,1,"",0],[10,1.5,0,0],[10,-1,0,0],[1e10,1,1,1]]) {
    await input(bad,/건수를 확인/);
  }
  await p.click("#reset");
  assert.equal(await p.inputValue("#n"),"10");
}
(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    const context = await browser.newContext({offline:true,locale:"ko-KR",acceptDownloads:true,serviceWorkers:"block"});
    const requests=[],errors=[];
    context.on("request",r=>requests.push(r.url()));
    const p = await context.newPage();
    p.setDefaultTimeout(5000);
    p.on("pageerror",e=>errors.push(e.message));
    p.on("websocket",socket=>errors.push(socket.url()));
    await p.goto(local);
    assert.equal(await p.inputValue("#scenario"),"reposted");
    for (const summary of await p.locator("summary").all()) await summary.click();
    for (const width of [320,390,768,1280]) {
      await p.setViewportSize({width,height:920});
      for (const [round,group] of Object.entries(data)) {
        await p.selectOption("#round",round);
        assert.equal(await p.inputValue("#base"),String(group.totals.html.hit));
        assert.equal(await p.inputValue("#gain"),String(group.eligible-group.totals.html.hit));
        assert.equal(await p.locator("#scenario option").count(),12);
        assert.equal(await p.locator(".metric").count(),7);
        for (const [key,row] of Object.entries(group.cases)) {
          await p.selectOption("#scenario",key);
          const out = await p.evaluate(()=>({
            overflow:document.documentElement.scrollWidth-window.innerWidth,
            methods:[...document.querySelectorAll(".row")].map(a=>[
              a.dataset.method,!!a.querySelector(".hit"),!!a.querySelector(".display"),
              !!a.querySelector(".tick"),!!a.querySelector(".band")
            ]),
          }));
          assert(out.overflow<=1, [width,key,out.overflow]);
          assert.equal(out.methods.length,7);
          for(const [name,...status] of out.methods) {
            const m = row.methods[name];
            assert.deepEqual(status,[m.hit,m.hit,m.second_ms!==null,!!row.start]);
          }
        }
      }
      await estimates(p);
      console.log(width, "two rounds, 24 scenarios, seven methods, estimator ok");
    }
    const [file] = await Promise.all([p.waitForEvent("download"),p.click("#download")]);
    assert.equal(file.suggestedFilename(),"OfferWatch-Shift.zip");
    const name=file.suggestedFilename(), art=join(root,"artifacts",name);
    assert.deepEqual(fs.readFileSync(await file.path()),fs.readFileSync(fs.existsSync(art)?art:join(root,name)));
    assert.deepEqual(requests,[local]);
    assert.deepEqual(errors,[]);
    console.log("Offline archive matches, no external requests or browser errors");
    await context.close();
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
