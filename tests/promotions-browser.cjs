"use strict";
const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const { readFileSync } = require("node:fs");
const { resolve, dirname } = require("node:path");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");

const file = resolve(process.argv[2] || "docs/promotions.ko.html");
const root = resolve(dirname(file), "..");
const data = JSON.parse(readFileSync(resolve(root, "examples/promotions/measured.json")));
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const p = await browser.newPage({ locale: "ko-KR" }), errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    await p.route(/https?:/, (r) => { errors.push("network"); return r.abort(); });
    await p.goto(pathToFileURL(file).href);
    p.setDefaultTimeout(4500);
    const $ = (id) => p.locator("#" + id);
    assert.deepEqual(JSON.parse(await $("measured").textContent()), data);
    assert.equal(await $("which").inputValue(), "2");
    assert.equal(await $("after").textContent(), "98,500원");
    let count=0;
    for(const group of ["repeat","open"]){
      await $("round").selectOption(group);
      const round = group === "repeat"? data.repeat : data;
      for (const [i,v] of round.cases.entries()) {
        await $("which").selectOption(String(i));
        assert.equal(await $("after").textContent(), v.total.toLocaleString("ko-KR")+"원");
        for(const [key,r] of Object.entries(v.lanes)) {
          if (key !== "html") await $("strategy").selectOption(key);
          const suffix = key === "html"?"2":"";
          assert.equal(await $("boxes"+suffix).locator(".used,.ok").count(),r.checked.length);
          assert.equal(await $("boxes"+suffix).locator(".ok").count(),r.saved);
          const state = await $("status"+suffix).textContent();
          assert.equal(state.includes("원 표시"),Boolean(r.confirmed));
          assert.equal(state.includes("보류"),Boolean(r.unknown));
          count++;
        }
        if(i===2){
          for(const [id,name] of [["save","after"],["original","before"]]){
            const [download]=await Promise.all([p.waitForEvent("download"),$(id).click()]);
            const path=await download.path();
            assert.deepEqual(JSON.parse(readFileSync(path)),v[name]);
            const out=execFileSync("python3",["-B","-E","-s","-m","tools.perks","publish",path],{cwd:root});
            assert(out.toString().includes("Code perk03"));
            assert(!out.toString().includes("gla_"));
          }
        }
      }
    }
    assert.equal(await $("scan").textContent(),"총 78회");
    assert.equal(await $("ranked").textContent(),"총 12회");
    await $("budget").selectOption("105000");
    assert.equal(await $("scan").textContent(),"총 12회");
    await $("budget").selectOption("95000");
    assert.equal(await $("ranked").textContent(),"총 7회");
    assert.equal(await $("scan").textContent(),"총 63회");
    await $("budget").selectOption("90000");
    assert.equal(await $("scan").textContent(),"총 12회");
    assert.equal(await $("ranked").textContent(),"총 1회");
    await p.locator("summary").click();
    for(const width of [320,360,390,540,768,800,1024,1280]){
      await p.setViewportSize({width,height:900});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width));
    }
    assert.deepEqual(errors,[]);
    console.log("Checked",count,"strategy results, 8 widths and 4 offline exports");
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
