// Run only inside resume_owner.py's private namespaces and disposable /tmp.
"use strict";
const assert = require("node:assert/strict");
const http = require("node:http");
const os = require("node:os");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { chromium } = require("/lab/pw");
const playwright = require("/lab/pw/package.json").version;
const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
assert.equal(process.cwd(),"/tmp");
assert.equal(process.env.HOME,"/tmp");
assert.ok(!process.env.DISPLAY && !process.env.DBUS_SESSION_BUS_ADDRESS);
assert.ok(Object.values(os.networkInterfaces()).flat().every(a => a.internal));

function storage() {
  function open() {
    return new Promise((resolve,reject) => {
      const req = indexedDB.open("offerwatch-owner",1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore("inbox",{keyPath:"id"});
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function write(store,values) {
    const db = await open();
    try {
      const tx = db.transaction(store,"readwrite",{durability:"strict"});
      if (tx.durability !== "strict") throw new Error("Durability hint missing");
      const done = new Promise((resolve,reject) => {
        tx.oncomplete = resolve;
        tx.onabort = () => reject(tx.error);
      });
      for (const row of values) tx.objectStore(store).put(row);
      await done;
    } finally { db.close(); }
  }
  async function read(store) {
    const db = await open();
    try {
      return await new Promise((resolve,reject) => {
        const req = db.transaction(store).objectStore(store).getAll();
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
      });
    } finally { db.close(); }
  }
  async function list(reg,tag) {
    const rows = await reg.getNotifications(tag ? {tag} : {});
    return rows.map(n => [n.tag,n.body,n.data.version,n.data.until]).sort();
  }
  async function show(reg,row) {
    const start = Date.now();
    let result;
    try {
      await reg.showNotification("OfferWatch",{
        body:"KRW "+row.total,tag:row.id,silent:true,renotify:false,requireInteraction:true,
        data:{version:row.version,until:row.until}
      });
      result = "resolved";
    } catch (e) { result = e.name; }
    return {start,end:Date.now(),result};
  }
  return {write,read,list,show};
}

async function launch(profile,origin) {
  // Only this test's own, isolated child is ever terminated.
  const proc=spawn("/lab/chrome/chrome",[
    "--headless=new","--no-sandbox","--no-first-run","--no-default-browser-check",
    "--disable-background-networking","--disable-sync","--disable-dev-shm-usage",
    "--disable-breakpad","--disable-component-update","--user-data-dir="+profile,
    "--remote-debugging-port=0","about:blank"
  ],{stdio:["ignore","ignore","pipe"]});
  const exited=once(proc,"exit");
  try {
    const url=await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error("No local browser")),8000);
      proc.stderr.on("data",buf=>{
        const match=buf.toString().match(/DevTools listening on (ws:\/\/127\.0\.0\.1:\d+\/devtools\/browser\/[a-f0-9-]+)/);
        if (match) { clearTimeout(timer); resolve(match[1]); }
      });
    });
    const browser=await chromium.connectOverCDP(url);
    const context=browser.contexts()[0];
    const session=await context.newCDPSession(context.pages()[0]);
    const permission=async setting=>session.send("Browser.setPermission",{permission:{name:"notifications"},setting,origin});
    const stop=async crash=>{
      if (crash) {
        assert.ok(proc.kill("SIGKILL"));
        const [code,signal]=await exited;
        assert.equal(code,null);
        assert.equal(signal,"SIGKILL");
        return signal;
      } else {
        await session.send("Browser.close").catch(()=>{});
        await exited;
      }
    };
    return {context,permission,stop,version:browser.version()};
  } catch (error) {
    proc.kill("SIGKILL");
    throw error;
  }
}

async function open(host,origin,setting) {
  await host.permission(setting);
  const page=await host.context.newPage();
  await page.goto(origin);
  await page.waitForFunction(p=>Notification.permission===p,setting,{timeout:3000});
  const restored=await page.evaluate(async ()=>{
    const prior=await navigator.serviceWorker.getRegistration();
    if (!prior?.active) await navigator.serviceWorker.register("/worker.js");
    await navigator.serviceWorker.ready;
    return Boolean(prior?.active);
  });
  return {page,restored};
}

// Both owners run exactly the same final eligibility check and notification code.
async function deliver(id,stage,reg) {
  const {read,write,show,list}=storage();
  const row=(await read("inbox")).find(r=>r.id===id);
  const post=async (path,body)=>fetch(path,{method:"POST",body:JSON.stringify(body),cache:"no-store"});
  const evidence={id,started:Date.now(),call:null};
  if(stage==="before") await post("/wait",evidence);
  evidence.windows=id==="worker" ? (await self.clients.matchAll({type:"window",includeUncontrolled:true})).length : null;
  const quote=await (await post("/current",{id})).json();
  const checked=Date.now();
  const permission=Notification.permission;
  Object.assign(evidence,{quote,checked,permission});
  if(!quote.approved) row.state="revoked";
  else if(permission!=="granted" || checked>=row.until || quote.version<row.version || quote.total>100000) row.state="withheld";
  else {
    row.version=quote.version;
    row.total=quote.total;
    evidence.call=await show(reg,row);
    row.state=evidence.call.result==="resolved"?"sent":"failed";
  }
  if(stage==="returned") await post("/wait",evidence);
  await write("inbox",[row]);
  evidence.committed=Date.now();
  evidence.finalWindows=id==="worker" ? (await self.clients.matchAll({type:"window",includeUncontrolled:true})).length : null;
  evidence.records=await list(reg,id);
  await post("/done",evidence);
}

function receiver(){
  self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
  self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
  self.addEventListener("message",event=>event.waitUntil(deliver("worker",event.data,self.registration)));
}

async function serve(trace) {
  const blocked=[];
  let current={total:90000,version:1,approved:true};
  const server=http.createServer((req,res)=>{
    if(req.method==="POST"){
      let body="";
      req.on("data",chunk=>{body+=chunk;});
      req.on("end",()=>{
        const message=JSON.parse(body);
        if(req.url==="/wait"){
          trace.arrived.push({...message,observed:Date.now()});
          blocked.push(res);
        } else if(req.url==="/current"){
          trace.reads.push({id:message.id,at:Date.now(),...current});
          res.writeHead(200,{"Content-Type":"application/json","Cache-Control":"no-store"});
          res.end(JSON.stringify(current));
        } else if(req.url==="/done"){
          trace.finished.push({...message,observed:Date.now()});
          res.writeHead(204).end();
        } else res.writeHead(404).end();
      });
      return;
    }
    const worker=req.url==="/worker.js";
    res.writeHead(worker||req.url==="/"?200:404,{"Cache-Control":"no-store","Content-Type":worker?"text/javascript":"text/html"});
    const code=storage.toString()+"\n"+deliver.toString();
    res.end(worker ? code+"\n("+receiver.toString()+")()" : "<!doctype html><title>Lab</title><script>"+code+"</script>");
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  return {
    origin:"http://127.0.0.1:"+server.address().port,
    release(next){
      current=next;
      trace.current=current;
      trace.released=Date.now();
      for (const res of blocked) res.writeHead(204).end();
    },
    close(){server.closeAllConnections();server.close();}
  };
}

async function inspect(page){
  return page.evaluate(async ()=>{
    const {read,list}=storage();
    const reg=await navigator.serviceWorker.ready;
    return {rows:await read("inbox"),records:await list(reg),at:Date.now()};
  });
}

async function until(predicate){
  const limit=Date.now()+5000;
  while(!predicate() && Date.now()<limit) await sleep(10);
  assert.ok(predicate(),"No paired checkpoint");
}

async function trial(number,kind){
  const stage=kind==="after"?"returned":"before";
  const trace={number,kind,stage,arrived:[],finished:[],reads:[],signal:null};
  const {origin,release,close}=await serve(trace);
  const profile="/tmp/owner-"+number;
  let host;
  try {
    host=await launch(profile,origin);
    trace.browser=host.version;
    const sender=await open(host,origin,"granted");
    assert.equal(sender.restored,false);
    const page=sender.page;
    await page.evaluate(async ()=>{
      const {write}=storage();
      const until=Date.now()+120000;
      await write("inbox",["page","worker"].map(id=>({id,total:90000,version:1,until,state:"pending"})));
    });
    trace.seed=await inspect(page);
    trace.order=kind==="idle"?[]:(number%2?["worker","page"]:["page","worker"]);
    if(trace.order.length){
      await page.evaluate(async ({order,stage})=>{
        const reg=await navigator.serviceWorker.ready;
        for(const arm of order) {
          if(arm==="page") void deliver("page",stage,reg);
          else reg.active.postMessage(stage);
        }
      },{order:trace.order,stage});
      await until(()=>trace.arrived.length===2);
    }
    trace.paused=await inspect(page);
    trace.cut=Date.now();
    if(kind==="crash"){
      trace.signal=await host.stop(true);
      host=null;
    } else if(kind!=="live"){
      await page.close();
      assert.ok(page.isClosed());
    }
    trace.stopped=Date.now();
    const revised=["newer","over"].includes(kind);
    release({version:revised?2:1,total:kind==="newer"?87000:kind==="over"?105000:90000,approved:kind!=="revoke"});
    if(kind==="crash"||kind==="idle") await sleep(750);
    else {
      await until(()=>trace.finished.length>=(kind==="live"?2:1));
      await sleep(150);
    }
    if(!host) host=await launch(profile,origin);
    const observer=await open(host,origin,"granted");
    trace.restored=observer.restored;
    trace.final=await inspect(observer.page);
    return trace;
  } finally {
    if(host) await host.stop(false);
    close();
  }
}

(async()=>{
  const trials=[];
  for(let repeat=0;repeat<3;repeat++) {
    const cases=["live","idle","before","after","newer","over","revoke","crash"];
    if(repeat===1) cases.reverse();
    for(const kind of cases){
      const row=await trial(trials.length,kind);
      trials.push(row);
      console.error(row.number,kind,row.arrived.length,row.finished.map(a=>a.id),row.final.rows.map(r=>r.state),row.final.records.length);
    }
  }
  console.log(JSON.stringify({playwright,trials}));
})().catch(error=>{console.error(error);process.exitCode=1;});
