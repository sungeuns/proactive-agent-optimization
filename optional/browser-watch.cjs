"use strict";
// Optional Playwright test. The merchant page never receives a personal limit.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {spawn} = require("node:child_process");
const readline = require("node:readline");
const {chromium} = require("playwright");
const B = require("../docs/bindings.js");
const root = path.resolve(__dirname,"..");
const origin = "https://shop.example";
const descriptor = B.discoverOffer(origin,"Q",origin+"/.well-known/poppy.json",
  require("../examples/poppy.json"),require("../examples/openapi.json"));
const route = new URL(descriptor.url).pathname;
assert.equal(route,"/offers/Q");
const episodes = [
  ["proposal",["sale"],null],
  ["limit",["at_limit","sale"],700000],
  ["restored_stock",["sold_out","sale"],650000],
  ["sibling",["sibling"],null],
  ["above_limit",["corrected"],null],
  ["stopped",["sale"],null],
  ["expired",["sale"],null],
  ["correction_queued",["sale","corrected"],null],
  ["withdraw_queued",["sale"],null],
  ["expiry_queued",["sale"],null],
];

async function exercise(browser,[name,changes,expected]) {
  const ctx=await browser.newContext({serviceWorkers:"block"});
  const proc=spawn("python3",["-B","-m","optional.browser_watch"],{
    cwd:root,stdio:["pipe","pipe","inherit"]
  });
  const done=new Promise(resolve=>proc.on("close",resolve));
  let seq=0, wakes=0, pageReads=0;
  const lines = readline.createInterface({input:proc.stdout});
  const pending=new Map();
  function response(id) {
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error("Missing agent response")),20000);
      pending.set(id,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:e=>{clearTimeout(timer);reject(e);}});
    });
  }
  const started=response(0);
  proc.once("close",()=>{for(const p of pending.values()) p.reject(new Error("Agent closed"));});
  function command(op,extra={}) {
    const id=++seq;
    const reply=response(id);
    proc.stdin.write(JSON.stringify({id,op,...extra})+"\n");
    return reply;
  }
  const errors=[];
  let carried=Promise.resolve();
  const deferred=name.endsWith("_queued");
  let inbox;
  async function receive() {
    const items=await command("drain");
    for(const item of items) {
      assert.deepEqual(Object.keys(item).sort(),["currency","sku","total","version"]);
      await inbox.evaluate(q=>{
        const li=document.createElement("li");
        li.textContent=q.sku+" "+q.total+" "+q.currency;
        document.querySelector("ul").append(li);
      },item);
    }
  }
  lines.on("line",line=>{
    const msg=JSON.parse(line);
    if(msg.wake) {
      wakes++;
      if(!deferred) carried=carried.then(receive).catch(e=>errors.push(e.message));
    } else {
      const id=msg.id||0, promise=pending.get(id);
      pending.delete(id);
      if(!promise) errors.push("Unknown reply");
      else promise.resolve(id?msg.result:msg);
    }
  });
  try {
    const {port,clock}=await started;
    assert(Number.isInteger(port) && port>0 && port<65536);
    const shop=await ctx.newPage();
    inbox=await ctx.newPage();
    ctx.on("page",()=>errors.push("Unplanned new tab"));
    await ctx.route("**/*",async r=>{
      // Both .example pages are HTML test shells fulfilled entirely in memory.
      if(r.request().url()===origin+"/") return r.fulfill({contentType:"text/html",body:"<h1>Queen mattress</h1>"});
      if(r.request().url()==="https://assistant.example/") return r.fulfill({contentType:"text/html",
        body:'<h1>Personal inbox</h1><button id="allow">Notify once up to KRW 700000 for 60 seconds</button><button disabled id="stop">Stop</button><output>Proposed</output><ul></ul>'});
      errors.push("Unexpected request");
      await r.abort();
    });
    await shop.goto(origin+"/");
    await shop.exposeFunction("localQuote",async()=>{
      pageReads++;
      const res=await fetch("http://127.0.0.1:"+port+route,{redirect:"error",signal:AbortSignal.timeout(5000)});
      assert.equal(res.status,200);
      return res.json();
    });
    await shop.addScriptTag({path:path.join(root,"docs/bindings.js")});
    const proposal=await shop.evaluate(async clock=>{
      const registration=await PAOBindings.registerWebMCP(window,{
        merchant:"demo",sku:"Q",read:()=>window.localQuote(),now:()=>clock
      });
      if(registration.surface==="unsupported") throw new Error("WebMCP missing");
      const api=navigator.modelContextTesting;
      return JSON.parse(await api.executeTool("propose_offer_watch","{}"));
    },clock);
    assert.equal(proposal.state,"proposal");
    assert.equal((await command("count")).verified,0);
    await inbox.goto("https://assistant.example/");
    for(const page of [shop,inbox]) page.on("pageerror",e=>errors.push(e.message));
    await inbox.exposeFunction("decision",approve=>approve?
      command("approve",{proposal,approved:true}):command("stop"));
    await inbox.evaluate(()=>{
      const allow=document.querySelector("#allow"), stop=document.querySelector("#stop");
      const show=state=>{document.querySelector("output").textContent=state;};
      allow.onclick=async()=>{allow.disabled=true;show(await decision(true));stop.disabled=false;};
      stop.onclick=async()=>{stop.disabled=true;show(await decision(false));};
    });
    await shop.close();
    assert(shop.isClosed());
    async function click(id,state) {
      await inbox.locator(id).click({timeout:3000});
      await inbox.getByText(state,{exact:true}).waitFor({timeout:5000});
    }
    if(name!=="proposal") await click("#allow","active");
    if(name==="stopped") await click("#stop","stopped");
    if(name==="expired") await command("expire");
    const baseline=await command("count");
    await new Promise(resolve=>setTimeout(resolve,120));
    const idle=(await command("count")).reads-baseline.reads;
    assert.equal(idle,0);
    for(const event of changes) {
      await command("publish",{event});
      await carried;
    }
    if(name==="withdraw_queued") await click("#stop","stopped");
    if(name==="expiry_queued") await command("expire");
    if(deferred && wakes) await receive();
    const end=await command("count");
    const actual=await inbox.locator("li").allTextContents();
    assert.deepEqual(actual,expected===null?[]:["Q "+expected+" KRW"]);
    if(expected!==null) assert(await inbox.locator("li").isVisible());
    assert.equal(pageReads,1);
    assert.equal(wakes,Number(expected!==null||deferred));
    assert.equal(end.receipts,wakes);
    assert.equal(end.verified,Number(name!=="proposal"));
    assert.deepEqual(errors,[]);
    return {name,closed_before_change:true,webmcp_reads:pageReads,idle_reads:idle,
      webhook_attempts:end.webhooks,commits:end.receipts,wakes,visible:actual};
  } finally {
    proc.stdin.end();
    const timer=setTimeout(()=>proc.kill(),4000);
    const code=await done;
    clearTimeout(timer);
    await ctx.close();
    assert.equal(code,0);
  }
}

(async()=>{
  const browser=await chromium.launch({headless:true,args:[
    "--enable-experimental-web-platform-features","--enable-features=WebMCP,WebMCPTesting"
  ]});
  const results=[];
  try {
    for(const item of episodes) results.push(await exercise(browser,item));
  } finally {await browser.close();}
  const data=JSON.stringify({synthetic:true,channel:"isolated Chromium DOM over test pipe",results},null,2)+"\n";
  const dest=path.join(root,"results/browser-watch.json");
  if(process.argv[2]==="--save") fs.writeFileSync(dest,data);
  else assert.equal(fs.readFileSync(dest,"utf8"),data);
  console.log("Chromium",browser.version(),results.length,"store tabs closed before changes",
    results.filter(r=>r.visible.length).length,"visible alerts",results.reduce((n,r)=>n+r.idle_reads,0),"idle reads");
})().catch(e=>{console.error(e);process.exitCode=1;});
