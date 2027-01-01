"use strict";
const {chromium}=require("playwright"),{pathToFileURL}=require("node:url"),
 {readFileSync}=require("node:fs"),{resolve,dirname}=require("node:path"),
 assert=require("node:assert/strict");
const pagePath=resolve(process.argv[2]||"docs/browser.ko.html"),root=resolve(dirname(pagePath),".."),
 data=JSON.parse(readFileSync(resolve(root,"examples/floor-results.json")));
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
   const page=await browser.newPage({locale:"ko-KR"}),errors=[];
   page.on("pageerror",e=>errors.push(e.message));
   page.on("console",m=>{if(m.type()==="error")errors.push(m.text())});
   await page.route(/https?:/,r=>{errors.push("network");return r.abort()});
   page.setDefaultTimeout(4500);
   await page.goto(pathToFileURL(pagePath).href);
   const $=id=>page.locator("#"+id);
   assert.deepEqual(JSON.parse(await $("data").textContent()),data);
   let screens=0;
   const methods=["first","last","html","typed","flex","guard","audit","twice"];
   for(let run=0;run<data.length;run++){
     await $("trial").selectOption(String(run));
     const totals=data[run].totals;
     for(const item of data[run].events){
       await $("case").selectOption(item.key);
       const bars=await page.locator(".bar").evaluateAll(els=>els.map(e=>[e.querySelector("progress").value,e.querySelector("progress").max,e.lastChild.textContent]));
       assert.deepEqual(bars,methods.map(k=>[totals[k].confirmed,totals[k].eligible,"견적 "+totals[k].private+"회"]));
       const rows=await page.locator(".line").evaluateAll(els=>els.slice(1).map(e=>[
           ...Array.from(e.querySelectorAll(".time")).map(q=>[q.className.trim(),q.textContent]),
           ...Array.from(e.querySelectorAll("span")).map(q=>q.textContent)]));
       assert.equal(rows.length,8);
       for(const [i,k] of methods.entries()){
         const v=item.out[k];
         assert.deepEqual(rows[i].slice(2),[v.public+"회",v.private+"회"]);
         let seen=false;
         for(const [j,s] of v.phases.entries()){
           const style=s.flags.length?" unk":s.outcome==="hit"?" good":item.free[j]&&!seen&&v.eligible?" bad":"";
           assert.equal(rows[i][j][0],"time"+style);
           if(style===" good")assert.equal(rows[i][j][1],"표시 "+s.first+" ms");
           if(s.outcome==="hit")seen=true;
           screens++;
         }
       }
     }
   }
   await $("case").selectOption("old_both");
   for(const width of [320,350,375,420,540,650,739,741,780,900,1024,1280]){
     await page.setViewportSize({width,height:980});
     assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(width));
     if(process.env.OW_FLOOR_PREVIEW&&[375,1024].includes(width))await page.screenshot({path:"/tmp/floor-preview-"+width+".png"});
   }
   const [dl]=await Promise.all([page.waitForEvent("download"),$("download").click()]);
   assert.equal(dl.suggestedFilename(),"OfferWatch-Browser.zip");
   const body=readFileSync(await dl.path());
   assert.deepEqual(body,Buffer.from(await $("kit").textContent(),"base64"));
   assert.equal(body.readUInt32LE(),0x04034b50);
   assert.deepEqual(errors,[]);
   console.log(screens+" screen outcomes, 12 widths and extension ZIP verified offline");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
