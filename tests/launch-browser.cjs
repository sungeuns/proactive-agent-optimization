"use strict";
// Offline browser test. Browser time is fixed at the synthetic Woo replay's reference date.
const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const {pathToFileURL}=require("node:url");
const {join}=require("node:path");
const fs=require("node:fs");
const root=join(__dirname,"..");
const local=pathToFileURL(join(root,"docs/launch.ko.html")).href;
const pair=JSON.parse(fs.readFileSync(join(root,"results/launch-woo-pair.json"),"utf8"));
const origin="https://offerwatch.invalid", epoch=Date.parse(pair.at);
const ids=[[10,"LAMP-A"],[11,"gla_10"],[15,"LAMP-C"],[16,"LAMP-D"],[17,"LAMP-KR"]];
const start=Date.UTC(2032,0,2,1,2,17)/1000;
const source=JSON.stringify({products:pair.products});
const saved=JSON.stringify(pair.admin);
const table=[
  ["id","feed_label","content_language","link","price","sale_price","availability","sale_price_effective_date","title"],
  ["gla_10","KR","en",pair.products[0].productAttributes.link,"120000 KRW","97500 KRW","in_stock",
   "2032-01-02T10:02:17+0900/2032-01-02T12:04:59+0900",'"private, title ""A""\nline"']
];

async function metrics(p,a,v,m){
  assert.deepEqual(await p.evaluate(()=>["all","valid","matched"].map(k=>document.getElementById(k).textContent)),[a,v,m].map(String));
}
async function locked(p,consent=true){
  assert.equal(await p.isChecked("#consent"),false);
  assert.equal(await p.isDisabled("#consent"),consent);
  assert.equal(await p.isDisabled("#json"),true);
  assert.equal(await p.isDisabled("#html"),true);
}
async function fits(p,width){
  const overflow=await p.evaluate(()=>{
    const failures=[];
    if(document.documentElement.scrollWidth>innerWidth) failures.push("document");
    for(const e of document.querySelectorAll("nav a,button,input,section,pre,#issues,#entries,#comparison strong")){
      const r=e.getBoundingClientRect();
      if(!r.width) continue;
      if(r.left < -0.5 || r.right > innerWidth+0.5) failures.push(e.id||e.tagName);
      if(!e.matches("input") && e.scrollWidth>e.clientWidth+1) failures.push((e.id||e.tagName)+" clipped");
    }
    return failures;
  });
  assert.deepEqual(overflow,[],"horizontal overflow at "+width+": "+overflow.join(", "));
}
async function choose(p,id,name,data){
  const mimeType=name.endsWith(".json")?"application/json":"text/plain";
  await p.setInputFiles("#"+id,{name,mimeType,buffer:Buffer.from(data)});
  await p.waitForFunction(()=>!document.querySelector("#message").textContent.includes("읽는 중"));
}
async function download(p,selector,name){
  const [file]=await Promise.all([p.waitForEvent("download"),p.click(selector)]);
  assert.equal(file.suggestedFilename(),name);
  assert.equal(await file.failure(),null);
  return fs.readFileSync(await file.path());
}
async function personal(p){
  const rows=()=>p.locator("#comparison strong").allTextContents();
  await p.fill("#cap","100000");
  await p.fill("#fee","2500");
  await p.fill("#cadence","60");
  await p.check("#opt");
  assert.deepEqual(await rows(),["60분 0초 뒤 · 할인 종료",...Array(2).fill("10분 1초 뒤 · 100,000원 · 알림 1회")]);
  await p.fill("#cadence","9");
  assert.match((await rows())[0],/할인 전/);
  await p.fill("#cadence","10");
  assert.ok((await rows()).every(x=>x.includes("알림 1회")));
  await p.fill("#cadence","15");
  assert.match((await rows())[0],/할인 종료/);
  await p.fill("#fee","2501");
  assert.match((await rows())[1],/100,001원 · 상한 초과/);
  await p.fill("#cap","100001");
  assert.match((await rows())[2],/100,001원 · 알림 1회/);
  await p.uncheck("#opt");
  assert.deepEqual(await rows(),Array(3).fill("요청 없음 · 조회와 알림 없음"));
  await p.check("#opt");
  for(const [id,value,valid] of [["cadence","1441","60"],["fee","-1","2500"],["cap","1.5","100000"]]){
    await p.fill("#"+id,value);
    assert.match(await p.textContent("#comparison"),/정수/);
    assert.deepEqual(await rows(),[]);
    await p.fill("#"+id,valid);
  }
}
async function sample(p,width){
  await p.setViewportSize({width,height:900});
  await p.click("#sample");
  await metrics(p,5,3,1);
  assert.equal(await p.locator("#entries li").count(),1);
  assert.match(await p.textContent("#entries"),/11 \/ LEAD-B · 2032-01-01T01:12:17Z/);
  assert.equal(await p.locator("#issues li").count(),4);
  for(const reason of ["시간대","공개할 수","원화","UTC"])assert.ok((await p.textContent("#issues")).includes(reason));
  await locked(p,false);
  await p.check("#consent");
  assert.ok(await p.isEnabled("#json")&&await p.isEnabled("#html"));
  await p.uncheck("#consent");
  await locked(p,false);
  await personal(p);
  await fits(p,width);
  await p.click("#reset");
  await locked(p);
  await metrics(p,"—","—","—");
  assert.equal(await p.textContent("#entries"),"");
  assert.equal(await p.inputValue("#origin"),"");
}
async function real(p){
  await choose(p,"source","products.json",source);
  await metrics(p,5,5,"—");
  await locked(p);
  await choose(p,"saved","woo.json",saved);
  await locked(p);
  await p.fill("#origin",origin);
  await p.fill("#language","en");
  await metrics(p,5,5,5);
  await locked(p,false);
  assert.equal(await p.locator("#entries li").count(),5);
  for(const [id,sku] of ids) assert.ok((await p.textContent("#entries")).includes(id+" / "+sku));
  for(const [sel,wrong,right] of [["#language","ko","en"],["#label","US","KR"],["#origin",origin+".test",origin]]){
    await p.check("#consent");
    await p.fill(sel,wrong);
    await metrics(p,5,5,0);
    await locked(p);
    await p.fill(sel,right);
    await locked(p,false);
  }
  await p.check("#consent");
  // Personal controls concern a separate simulation and must never enter the exports.
  await p.fill("#cap","92347");
  await p.uncheck("#opt");
  const json=await download(p,"#json","starts.json"), html=await download(p,"#html","starts.html");
  const expected={format:"offerwatch-starts-1",origin,created:epoch/1000,checks:[[start,ids]]};
  assert.deepEqual(JSON.parse(json),expected);
  assert.equal(html.toString(),[
    '<!doctype html><html lang="ko"><meta charset="utf-8"><title>상품 확인 일정</title>',
    "<p>"+origin+" · 작성 "+pair.at+"</p>",
    ...ids.map(([id,sku])=>"<p>"+id+" · "+sku+" · 다음 확인 2032-01-02T01:02:17Z</p>"),
    "</html>",""
  ].join("\n"));
  for(const file of [json,html])assert.doesNotMatch(file.toString(),/92347|120000|97500|03:04:59|\/product\/|2000000000015|<script|Launch lamp/);
  await p.uncheck("#consent");
  await locked(p,false);
  await p.check("#consent");
  await p.clock.setFixedTime(new Date(epoch+900000));
  await p.click("#json");
  await locked(p);
  assert.match(await p.textContent("#review"),/시간이 지났/);
  await p.clock.setFixedTime(new Date(epoch));
}
async function inputs(p){
  for(const [suffix,d] of [["CSV",","],["tsv","\t"],["txt","\t"]]){
    const raw="\uFEFF"+table.map(row=>row.join(d)).join("\r\n")+"\r\n";
    await choose(p,"source","candidate."+suffix,raw);
    await metrics(p,1,1,1);
    await locked(p,false);
    await p.check("#consent");
  }
  for(const [name,data,reason] of [
    ["bad.csv","id,sale_price_effective_date\nno-end\n",/열 수/],
    ["bad.json",'{"products":[',/파일 구조/],
    ["dupe.json",'{"products":[],"products":[]}',/중복/],
    ["partial.json",JSON.stringify({products:pair.products,nextPageToken:"next"}),/다음 페이지/],
    ["invalid.csv",Buffer.from([0xc3,0x28]),/인코딩/],
    ["large.json",Buffer.alloc(4*1024*1024+1),/4 MiB/],
  ]){
    await choose(p,"source",name,data);
    await locked(p);
    await metrics(p,"—","—","—");
    assert.match(await p.textContent("#message"),reason);
    assert.equal(await p.textContent("#entries"),"");
  }
  await choose(p,"source","product.json",JSON.stringify(pair.products[0]));
  await metrics(p,1,1,1);
  await p.check("#consent");
  await choose(p,"saved","bad-admin.json","[{}");
  await locked(p);
  await metrics(p,1,1,"—");
  assert.match(await p.textContent("#review"),/매장 파일/);
  await choose(p,"saved","binary.json",Buffer.from([0xff]));
  await locked(p);
  assert.match(await p.textContent("#review"),/UTF-8/);
  await p.click("#reset");
  for(const id of ["source","saved"])assert.equal(await p.inputValue("#"+id),"");
  await choose(p,"saved","admin.json",saved);
  await locked(p);
  assert.match(await p.textContent("#message"),/Google 상품 파일/);
  await p.click("#reset");
}

(async()=>{
  const browser=await chromium.launch({headless:true});
  try{
    const context=await browser.newContext({offline:true,locale:"ko-KR",acceptDownloads:true,serviceWorkers:"block"});
    const errors=[],requests=[],downloads=[];
    context.on("request",r=>requests.push(r.url()));
    const p=await context.newPage();
    p.setDefaultTimeout(5000);
    p.on("pageerror",e=>errors.push(e.message));
    p.on("websocket",socket=>errors.push(socket.url()));
    p.on("download",d=>downloads.push(d.suggestedFilename()));
    await p.clock.setFixedTime(new Date(epoch));
    await p.goto(local);
    for(const summary of await p.locator("summary").all())await summary.click();
    for(const width of [320,390,768,1280]){
      await sample(p,width);
      for(const key of ["revised/delay","revised/early","revised/lost","first/short","first/cancel","first/above"]){
        await p.selectOption("#scenario",key);
        const lines=await p.locator("#traces strong").allTextContents();
        assert.equal(lines.length,5);
        const hits=lines.filter(t=>t.includes("표시")).length;
        assert.equal(hits,{"revised/delay":3,"revised/early":2,"revised/lost":1,"first/short":3,"first/cancel":0,"first/above":0}[key]);
        await fits(p,width);
      }
      console.log("offline sample and personal controls",width,"ok");
    }
    await p.setViewportSize({width:320,height:920});
    await real(p);
    await fits(p,320);
    await inputs(p);
    await fits(p,320);
    const zip=await download(p,"#zip","OfferWatch-Launch.zip");
    const artifact=join(root,"artifacts","OfferWatch-Launch.zip");
    assert.deepEqual(zip,fs.readFileSync(fs.existsSync(artifact)?artifact:join(root,"OfferWatch-Launch.zip")));
    assert.deepEqual(downloads,["starts.json","starts.html","OfferWatch-Launch.zip"]);
    assert.deepEqual(requests,[local]);
    assert.deepEqual(errors,[]);
    console.log("live-data replay, failures, consent, HTML/JSON, ZIP, no external requests ok");
    await context.close();
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
