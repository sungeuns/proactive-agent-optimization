"use strict";
const {chromium}=require("playwright"), {pathToFileURL}=require("node:url"),
  {readFileSync}=require("node:fs"), {resolve,dirname}=require("node:path"),
  assert=require("node:assert/strict"), {execFileSync}=require("node:child_process");
const file=resolve(process.argv[2]||"docs/mqtt.ko.html"), root=resolve(dirname(file),"..");
const data=JSON.parse(readFileSync(resolve(root,"examples/mqtt/measured.json")));
(async()=>{
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({locale:"ko-KR"}),errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    page.on("console",m=>{if(m.type()==="error")errors.push(m.text())});
    await page.route(/https?:/,r=>{errors.push("network");return r.abort()});
    page.setDefaultTimeout(4500);
    await page.goto(pathToFileURL(file).href);
    const $=id=>page.locator("#"+id);
    assert.deepEqual(JSON.parse(await $("data").textContent()),data);
    let count=0;
    for(const n of [1,8,32,128]){
      await $("size").selectOption(String(n));
      for(const early of [false,true]){
        await $("when").selectOption(early?"early":"late");
        const group=data.batch.filter(r=>r.size===n&&r.early===early);
        for(const q of [0,256,1024,4096,"quote","gzip_full","gzip_batch","reuse","gzip_serial"]){
          await $("quote").selectOption(String(q));
          for(const h of [0,128,512]){
            await $("hop").selectOption(String(h));
            const cards=await page.locator("article").evaluateAll(els=>els.map(e=>[
              e.querySelectorAll("i").length,e.querySelectorAll("i.ok").length,
              e.querySelectorAll("i.off").length,e.querySelector(".number").textContent,
              Number(e.lastChild.textContent.replace(/\D/g,""))]));
            const wire=data.wire[q==="reuse"?"gzip_batch":q];
            const estimate=wire?(q==="reuse"?wire.private:wire.all)/24:q;
            const amounts=group.map(r=>r.bytes+Math.round(estimate*r.matched)+(r.mode==="local"?n*h:0));
            assert.deepEqual(cards,group.map((r,j)=>[n,r.matched,r.seen-r.matched,r.matched+" / "+r.expected+"명",amounts[j]]));
            assert((await $("reason").textContent()).includes((amounts[0]/amounts[2]).toFixed(2)+"배"));
            count++;
          }
        }
      }
    }
    let cases=0;
    for (const kind of ["base","compact"]) {
      await $("payload").selectOption(kind);
      for(const label of ["overall","narrow","half","all","changed"]){
        await $("eligible").selectOption(label);
        for(const metric of [2,5,6]){
          await $("metric").selectOption(String(metric));
          const records=data.private[kind].filter(r=>r[0]===label);
          const expected=["batch_all","batch_scope","native_all","native_scope","quote_all","quote_scope","quote_stale"].map(k=>records.find(r=>r[1]===k)).filter(Boolean);
          const actual=await page.locator(".measure").evaluateAll(els=>els.map(e=>[e.querySelector("progress").value,e.querySelector("small").textContent,e.classList.contains("miss")]));
          assert.deepEqual(actual,expected.map(r=>[r[metric],r[3]+" / "+r[4]+"건",r[3]!==r[4]]));
          assert((await $("saving").textContent()).includes((expected[0][metric]/expected[5][metric]).toFixed(2)+"배"));
          assert((await $("saving").textContent()).includes((expected[2][metric]/expected[5][metric]).toFixed(2)+"배"));
          assert.equal((await $("trade").textContent()).includes("30명"),label==="changed");
          cases++;
        }
      }
    }
    let screens=0;
    for(const id of ["base","extra"]){
      await $("study").selectOption(id);
      const block=data[id];
      const order=id==="base"?["html","typed","twice","live","last","queue","item","guard"]:["html","typed","twice","queue","item","guard","repair","both"];
      for(const [i,obs] of [null,...block.events].entries()){
        await $("event").selectOption(i?String(i-1):"all");
        const values=await page.locator(".row").evaluateAll(els=>els.map(e=>[e.querySelector("progress").value,e.querySelector("strong").textContent]));
        for(const [idx,key] of order.entries()){
          if(obs){
            const [hit,unknown]=obs.display[key];
            assert.deepEqual(values[idx],[hit,hit?"확인":unknown?"보류":obs.eligible?"놓침":"미표시"]);
            screens++;
          }else{
            const hit=block.methods[key].confirmed;
            assert.deepEqual(values[idx],[hit,hit+" / "+block.total]);
          }
        }
      }
    }
    for(const w of [320,360,390,540,650,760,761,820,1024,1280]){
      await page.setViewportSize({width:w,height:940});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),String(w));
    }
    const [dl]=await Promise.all([page.waitForEvent("download"),$("save").click()]);
    assert.equal(dl.suggestedFilename(),"OfferWatch-MQTT.zip");
    const path=await dl.path();
    assert.deepEqual(readFileSync(path),Buffer.from(await $("kit").textContent(),"base64"));
    const demo=JSON.parse(execFileSync("python3",["-I","-B",path]));
    assert.deepEqual(demo.sent.map(r=>r.private_checks_needed),[0,64,0,0]);
    assert.equal(demo.stale_accepted,false);
    assert.deepEqual(demo.private_scope.current,{check:2,skip:30,hold:4});
    assert.equal(demo.private_scope.older.check,32);
    assert.deepEqual(errors,[]);
    console.log(count+" cost cases, "+cases+" private comparisons, "+screens+" display records, 10 widths and executable ZIP verified offline");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
