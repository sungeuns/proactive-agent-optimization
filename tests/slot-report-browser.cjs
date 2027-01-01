"use strict";
// Open an already-built, self-contained seller timing report in offline Chromium.
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {resolve} = require("node:path");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright");
const file = resolve(process.argv[2] || resolve(__dirname,"../docs/slot-report.ko.html"));
const url = pathToFileURL(file).href;
const source = readFileSync(file,"utf8");
const policy = source.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
for (const rule of ["default-src 'none'", "connect-src 'none'", "base-uri 'none'", "form-action 'none'"]) {
  assert.ok(policy.split("; ").includes(rule));
}
for (const tag of ["script","style"]) {
  const fragments = source.split("<"+tag+">");
  assert.equal(fragments.length,2);
  const hash = createHash("sha256").update(fragments[1].split("</"+tag+">")[0]).digest("base64");
  assert.ok(policy.split("; ").includes(tag+"-src 'sha256-"+hash+"'"));
}
const data = JSON.parse(source.match(/\bconst DATA = (\{[^\r\n]*\});/)[1]);
const clean = data.cases.filter(c => c.kind === "clean");
const families = ["qwen3-1.7b","qwen3-0.6b","typed","woo"];
const lanes = family => data.lanes.filter(lane=>lane.startsWith(family+"/"));
const job = (c,key) => c.jobs[data.lanes.indexOf(key)];
assert.ok(clean.length && data.lanes.length === families.flatMap(lanes).length);
const fmt = ms => (ms/1000).toFixed(3)+"초";

function comparison(family) {
  return lanes(family).map(lane => {
    const mode = lane.split("/")[1];
    const base = family === "typed" ? "typed/time" :
      family === "woo" ? "woo/markdown" : family+(["summary","markdown"].includes(mode)?"/markdown":"/plain");
    let matches = 0, hits = 0, plus = 0, minus = 0;
    for (const row of clean) {
      const j = job(row,lane);
      const ref = job(row,base);
      if(j.guess === "14:"+String(row.start).padStart(2,"0")) matches++;
      if(j.outcome === "hit") hits++;
      if(j.outcome === "hit" && ref.outcome === "failed") plus++;
      if(j.outcome === "failed" && ref.outcome === "hit") minus++;
    }
    return {lane,correct:matches+"건",display:hits+" / "+clean.length,
      delta:lane===base ? "기준" : plus+" 얻음 · "+minus+" 잃음"};
  }).sort((a,b)=>a.lane.localeCompare(b.lane));
}

async function inspect(browser,width) {
  const context = await browser.newContext({viewport:{width,height:920},
    locale:"ko-KR",offline:true,serviceWorkers:"block"});
  const errors = [];
  context.on("request",r=>{ if(r.url() !== url) errors.push(r.url()); });
  context.on("weberror",e=>errors.push(e.error().message));
  await context.route("**/*", route=>route.request().url()===url ? route.continue() : route.abort());
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    page.on("console",m=>{ if(m.type()==="error")errors.push(m.text()); });
    await page.goto(url);
    await page.locator("#chart svg").waitFor({state:"visible"});
    await page.evaluate(()=>document.fonts.ready);
    assert.equal(await page.locator("html").getAttribute("lang"),"ko");
    assert.equal(await page.locator("[data-family][aria-pressed=true]").getAttribute("data-family"),families[0]);
    assert.equal(await page.locator("#lane").inputValue(),families[0]+"/offer");
    assert.deepEqual(await page.locator("#case option").evaluateAll(ns=>ns.map(n=>n.value)),
      data.cases.map(c=>c.id));
    if (width===1440 && process.env.OW_REPORT_PREVIEW) {
      await page.screenshot({path:process.env.OW_REPORT_PREVIEW,fullPage:true});
    }
    for (const family of families) {
      await page.locator('[data-family="'+family+'"]').click();
      assert.equal(await page.locator("[data-family][aria-pressed=true]").getAttribute("data-family"),family);
      const actual = await page.locator(".stat[data-lane]").evaluateAll(rows=>rows.map(row=>({
        lane:row.dataset.lane, correct:row.querySelector(".correct span:last-child").textContent,
        display:row.querySelector(".total b").textContent, delta:row.querySelector(".delta").textContent,
      })));
      assert.deepEqual(actual.sort((a,b)=>a.lane.localeCompare(b.lane)),comparison(family));
      assert.deepEqual((await page.locator("#lane option").evaluateAll(ns=>ns.map(n=>n.value))).sort(),lanes(family).sort());
      for(const kind of new Set(data.cases.map(c=>c.kind))) {
        await page.locator('[data-kind="'+kind+'"]').click();
        assert.equal(await page.locator("#case").inputValue(),data.cases.find(c=>c.kind===kind).id);
      }
      // Exercise every case and column without hundreds of round trips to Playwright.
      for (const lane of lanes(family)) {
        await page.locator("#lane").selectOption(lane);
        const detail = await page.evaluate(()=>{
          const pick=document.getElementById("case");
          const results=[];
          for(const option of pick.options) {
            pick.value=option.value;
            pick.dispatchEvent(new Event("change"));
            const get=id=>document.getElementById(id).textContent;
            const chart=document.querySelector("#chart svg");
            results.push({
              info:get("caseInfo"), guess:get("guess"), read:get("read"), first:get("first"),
              axis:chart.getAttribute("aria-label"), frame:Boolean(chart.querySelector("rect.marker")),
              spill:document.documentElement.scrollWidth>innerWidth,
            });
          }
          return results;
        });
        detail.forEach((d,i)=>{
          const c = data.cases[i], j = job(c,lane);
          assert.ok(d.info.includes(c.id) && d.info.includes(fmt(c.activated)) && d.info.includes(fmt(c.deadline)));
          assert.ok(d.guess.includes(j.guess==="SKIP" ? "판독 보류" : j.guess) && d.guess.includes(fmt(j.due)));
          assert.equal(d.guess.includes("기본값 사용"),j.fallback);
          assert.ok(d.read.includes(fmt(j.read)) && d.axis.includes(fmt(j.read)));
          assert.equal(d.frame,j.at!==null);
          assert.ok(d.first.includes(j.at===null ? "관측 없음" : fmt(j.at)));
          assert.ok(d.first.includes({hit:"제때 표시",failed:"제때 표시 실패",unknown:"판정 보류",quiet:"정상 · 알림 없음"}[j.outcome]));
          assert.equal(d.spill,false,width+"px overflow in "+lane+" "+c.id);
        });
      }
    }
    assert.equal(await page.locator("[style],iframe,img,script[src]").count(),0);
    assert.equal(context.pages().length,1);
    assert.equal(page.url(),url);
  } finally {
    await context.close();
  }
  assert.deepEqual(errors,[]);
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try {
    for (const width of [1440,831,760,375,320]) await inspect(browser,width);
  } finally {
    await browser.close();
  }
  console.log("Offline Korean report verified at 5 widths for "+data.cases.length+" cases × "+data.lanes.length+" readers.");
})().catch(error=>{
  console.error(error);
  process.exitCode=1;
});
