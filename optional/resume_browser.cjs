// Run only inside resume_browser.py's private namespaces and disposable /tmp.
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
      const req = indexedDB.open("offerwatch-resume",1);
      req.onupgradeneeded = () => {
        for (const key of ["inbox","current"]) req.result.createObjectStore(key,{keyPath:"id"});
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

function receiver() {
  const {write,read,list,show}=storage();
  const instance = crypto.randomUUID();
  self.addEventListener("install",e => e.waitUntil(self.skipWaiting()));
  self.addEventListener("activate",e => e.waitUntil(self.clients.claim()));
  self.addEventListener("message",e => e.waitUntil(resume(e)));
  async function resume(event) {
    const {op,offset}=event.data;
    const reg=self.registration;
    const inbox=await read("inbox");
    const current=await read("current");
    const output={instance, inbox:structuredClone(inbox), current, permission:Notification.permission,
      records:await list(reg), at:Date.now(), attempts:[]};
    if(op==="recover") {
      for (const row of inbox.slice(offset).concat(inbox.slice(0,offset))) {
        const active=(await read("current")).find(s=>s.id===row.id);
        const found=await list(reg,row.id);
        const at=Date.now();
        const permission=Notification.permission;
        let action="show";
        let call=null;
        if (row.policy!=="retry") {
          if (!active || !active.approved) action="revoked";
          else if (permission!=="granted") action="denied";
          else if (row.until<=at || active.until<=at) action="expired";
          else if (row.version!==active.version || row.total!==active.total || row.until!==active.until) action="stale";
          else if (row.state==="sent") action="sent";
          else if (found.length) {
            const [tag,body,v,until]=found[0];
            if (found.length===1 && tag===row.id && body==="KRW "+row.total && v===row.version && until===row.until) {
              action="reconciled";
              row.state="sent";
              await write("inbox",[row]);
            } else action="conflict";
          } else if (row.policy==="hold" && row.attempted) action="uncertain";
        }
        if (action==="show") {
          if (!row.attempted) {
            row.attempted=true;
            await write("inbox",[row]);
          }
          // The guarded branches check the preconditions again after the write.
          const last=(await read("current")).find(v=>v.id===row.id);
          if (row.policy!=="retry" && (!last || !last.approved || Notification.permission!=="granted" ||
              last.version!==row.version || last.total!==row.total || last.until!==row.until || Date.now()>=row.until)) {
            action="changed";
          } else {
            call=await show(reg,row);
            if (call.result==="resolved") {
              row.state="sent";
              await write("inbox",[row]);
            }
          }
        }
        output.attempts.push({id:row.id,at,permission,found,action,call});
      }
    }
    // Only inputs from the profile can reach the recovery handler. The
    // independent pre-crash trace remains solely in the parent test process.
    event.ports[0].postMessage(output);
  }
}

function documentScript() {
  window.cut = async ({stage,scenario,offset}) => {
    const {write,read,show,list}=storage();
    const reg=await navigator.serviceWorker.ready;
    const until=Date.now()+(scenario==="expired"?650:120000);
    const rows=["retry","ledger","hold"].map(policy => ({
      id:"watch-"+policy,policy,total:90000,version:1,until,state:"pending",attempted:false
    }));
    await write("current",rows.map(({id,total,version,until})=>({id,total,version,until,approved:true})));
    await write("inbox",rows);
    const queued=Date.now();
    if (stage!=="queued") {
      rows.forEach(r=>{r.attempted=true;});
      await write("inbox",rows);
    }
    const prepared=Date.now();
    const calls=[];
    if (stage==="lost" || stage==="sent") {
      for (const row of rows.slice(offset).concat(rows.slice(0,offset))) {
        calls.push({id:row.id,...await show(reg,row)});
      }
    }
    if (stage==="sent") {
      rows.forEach(r=>{r.state="sent";});
      await write("inbox",rows);
    }
    // Expose the checkpoint to the test runner alone. For "lost" no result
    // has reached the durable inbox or the worker.
    window.checkpoint={queued,prepared,calls,inbox:await read("inbox"),
      current:await read("current"),records:await list(reg),permission:Notification.permission,at:Date.now()};
    await new Promise(()=>{});
  };
}

async function serve() {
  const server = http.createServer((req,res)=>{
    const worker=req.url==="/worker.js";
    res.writeHead(worker||req.url==="/"?200:404,{"Cache-Control":"no-store","Content-Type":worker?"text/javascript":"text/html"});
    const script=worker ? receiver : documentScript;
    const source = storage.toString()+"\n("+script.toString()+")();";
    res.end(worker ? source : "<!doctype html><title>Lab</title><script>"+source+"</script>");
  });
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  return server;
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

async function worker(page,op,offset=0) {
  return page.evaluate(async input=>{
    const channel=new MessageChannel();
    const registration=await navigator.serviceWorker.ready;
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(new Error("No response from worker")),6000);
      channel.port1.onmessage=e=>{ clearTimeout(timer); resolve(e.data); };
      registration.active.postMessage(input,[channel.port2]);
    });
  },{op,offset});
}

async function trial(origin,number,mode,stage,scenario,offset) {
  const profile="/tmp/resume-"+number;
  let host=await launch(profile,origin);
  try {
    const browser=host.version;
    const sender=await open(host,origin,"granted");
    assert.equal(sender.restored,false);
    const start=await worker(sender.page,"inspect");
    assert.equal(start.inbox.length+start.records.length,0);
    await sender.page.evaluate(input=>{void window.cut(input);},{stage,scenario,offset});
    await sender.page.waitForFunction(()=>window.checkpoint!==undefined,null,{timeout:5000});
    const before=await sender.page.evaluate(()=>window.checkpoint);
    const stopAt=Date.now();
    let signal=null;
    if(mode==="crash") {
      signal=await host.stop(true);
      host=null;
    } else {
      await sender.page.close();
    }
    const stopped=Date.now();
    if(!host) host=await launch(profile,origin);
    const opened=await open(host,origin,scenario==="denied"?"denied":"granted");
    const initial=await worker(opened.page,"inspect");
    if(scenario==="expired") await sleep(Math.max(0,before.inbox[0].until+100-Date.now()));
    if(scenario==="revoke" || scenario==="stale") {
      await opened.page.evaluate(async scenario=>{
        const db=storage();
        const rows=await db.read("current");
        for (const row of rows) {
          if (scenario==="revoke") row.approved=false;
          else {row.version=2;row.total=87000;}
        }
        await db.write("current",rows);
      },scenario);
    }
    const recovery=await worker(opened.page,"recover",offset);
    const final=await worker(opened.page,"inspect");
    const sameWorker=start.instance===initial.instance;
    const recoveredBySame=initial.instance===recovery.instance && recovery.instance===final.instance;
    for(const witness of [initial,recovery,final]) delete witness.instance;
    return {number,browser,mode,stage,scenario,offset,before,stopAt,stopped,signal,restored:opened.restored,
      sameWorker,recoveredBySame,initial,recovery,final};
  } finally {
    if(host) await host.stop(false);
  }
}

(async ()=>{
  const server=await serve();
  try {
    const origin="http://127.0.0.1:"+server.address().port;
    const trials=[];
    for (let repetition=0;repetition<3;repetition++) {
      for (const mode of ["page","crash"]) {
        for (const [stage,scenario] of [
          ["queued","valid"],["before","valid"],["lost","valid"],["sent","valid"],
          ["queued","denied"],["queued","revoke"],["queued","expired"],["queued","stale"]
        ]) {
          const row=await trial(origin,trials.length,mode,stage,scenario,repetition);
          trials.push(row);
          console.error(mode,stage,scenario,row.restored,row.initial.inbox.length,row.initial.records.length,row.recovery.attempts.map(a=>a.action).join("-"));
        }
      }
    }
    console.log(JSON.stringify({playwright,trials}));
  } finally {server.closeAllConnections();server.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
