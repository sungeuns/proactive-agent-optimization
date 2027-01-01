"use strict";
const {chromium}=require("playwright"), {pathToFileURL}=require("node:url"),
  {readFileSync}=require("node:fs"),{resolve,dirname}=require("node:path"),
  assert=require("node:assert/strict"), {execFileSync}=require("node:child_process");
const file=resolve(process.argv[2]||"docs/subscribe.ko.html"), root=resolve(dirname(file),"..");
const data=JSON.parse(readFileSync(resolve(root,"examples/subscription/measured.json")));
(async()=>{
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({locale:"ko-KR"}),errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",m=>{if(m.type()==="error")errors.push(m.text())});
    await page.route(/https?:/,r=>{errors.push("network");return r.abort()});
    page.setDefaultTimeout(4000);
    await page.goto(pathToFileURL(file).href);
    const $=id=>page.locator("#"+id);
    assert.deepEqual(JSON.parse(await $("measurements").textContent()),data);
    let comparisons=0;
    for(const group of ["late","initial"]){
      await $("group").selectOption(group);
      const block=data[group],target=group==="late"?"sync":"guard";
      for(const [i,r] of block.cases.entries()){
        await $("event").selectOption(String(i));
        for(const k of Object.keys(r.by)){
          if(k===target)continue;
          await $("other").selectOption(k);
          const counts=await $("tracks").evaluate(el=>[...el.children].map(e=>[e.querySelectorAll("circle").length,e.querySelectorAll("polygon").length,e.querySelector("b").textContent]));
          for(const [j,who] of [k,target].entries()){
            const m=r.by[who];
            assert.equal(counts[j][0],m.pushes);
            assert.equal(counts[j][1],m.confirmed);
            assert.equal(counts[j][2].includes("보류"),Boolean(m.unknown));
            if(m.confirmed)assert(counts[j][2].includes(m.delay+"ms"));
          }
          comparisons++;
        }
      }
    }
    await page.locator("summary").click();
    for(const width of [320,360,390,540,650,768,820,1024,1280]){
      await page.setViewportSize({width,height:930});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width));
    }
    await page.locator('a[href="#make"]').click();
    const save=async id=>{
      const [download]=await Promise.all([page.waitForEvent("download"),$(id).click()]);
      return download.path();
    };
    for(const invalid of ["http://store.example/x","https://store.example/a?coupon=test","https://hub.example/updates","https://store.example/../private"]){
      await $("topic").fill(invalid);
      assert(await $("save").isDisabled());
      assert(!(await $("snippet").textContent()).includes(invalid));
    }
    const topic="https://store.example/news", hub="https://hub.example/updates";
    await $("topic").fill(topic);
    const run=(...args)=>execFileSync("python3",["-B","-E","-s","-m","tools.sub_page","publish","examples/subscription/seller.json","--campaign","STORE","--revision","2","--topic",topic,"--hub",hub,...args],{cwd:root}).toString();
    const html=readFileSync(await save("save"),"utf8");
    assert(run().includes(html.replaceAll("\n","")));
    await $("style").selectOption("http");
    assert.equal(readFileSync(await save("save"),"utf8"),run("--headers"));
    const kit=await save("kitSave");
    const outcome=JSON.parse(execFileSync("python3",["-B","-I",kit]));
    assert(outcome.loopback_only);
    for(const v of Object.values(outcome.exercise)){
      assert(v.unsubscribed);
      assert.deepEqual(v.observed.map(x=>x.estimate),[null,95000,null,95000]);
    }
    assert.deepEqual(errors,[]);
    console.log(comparisons,"comparisons, 9 widths, two exports, ZIP and local demo checked.");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
