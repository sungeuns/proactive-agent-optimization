"use strict";
// Two temporary Chromium profiles. Return versions and process lifetimes, never keys.
const {chromium}=require("playwright"), assert=require("node:assert/strict");
const {createInterface}=require("node:readline"), {join}=require("node:path");
const {realpathSync}=require("node:fs");
let lanes;
async function launch(l){
  const {env}=l, d=env.HOME, ext=join(d,"ext");
  assert(/^\/tmp\/offer-screen-[a-zA-Z0-9_-]+$/.test(d)&&realpathSync(d)===d);
  assert.equal(env.DBUS_SESSION_BUS_ADDRESS,"unix:path="+d+"/bus");
  assert.equal(env.XAUTHORITY,d+"/auth");
  assert(/^:\d{4,5}$/.test(env.DISPLAY)&&/^[a-p]{32}$/.test(l.id));
  const args=["--disable-extensions-except="+ext,"--load-extension="+ext,
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--disable-background-networking",
    "--no-proxy-server","--window-position=650,210","--window-size=800,590"];
  l.ctx=await chromium.launchPersistentContext(join(d,"profile"),{args,
    channel:"chromium",headless:false,env,ignoreDefaultArgs:["--disable-extensions"],timeout:15000});
  const browser=l.ctx.browser(), cdp=await browser.newBrowserCDPSession();
  const info=await cdp.send("SystemInfo.getProcessInfo");
  const previous=l.pid;
  l.pid=info.processInfo.find(p=>p.type==="browser").id;
  assert(Number.isSafeInteger(l.pid)&&l.pid>1&&l.pid!==previous);
  await cdp.detach();
  return {version:browser.version(),opened:Date.now()};
}
async function close(l){
  await l.ctx.close();l.ctx=null;
  for(let i=0;i<100;i++){
    try{process.kill(l.pid,0)}catch(e){if(e.code==="ESRCH")return Date.now();throw e}
    await new Promise(r=>setTimeout(r,10));
  }
  throw Error("browser PID remained alive");
}
async function popup(l,op){
  const p=await l.ctx.newPage();
  try{
    p.setDefaultTimeout(5000);
    await p.goto("chrome-extension://"+l.id+"/popup.html");
    const summary=p.locator("#summary[data-status]");
    await summary.waitFor();
    if(await summary.getAttribute("data-status")==="unknown")throw Error("Host unavailable");
    if(op==="arm"||op==="stop"){
      if(op==="arm"&&l.mode==="first")await p.locator("#mode").selectOption("first");
      await p.click(op==="arm"?"#start":"#stop");
      await p.waitForSelector('[data-status="'+(op==="arm"?"armed":"stopped")+'"]');
    }
    return {status:await summary.getAttribute("data-status"),at:Date.now()};
  }finally{await p.close()}
}
async function run(l,op){
  switch(op){
    case "init": case "open":return launch(l);
    case "close":return close(l);
    case "calibrate":case "hide":{
      if(l.mode!=="first")return null;
      const w=l.ctx.serviceWorkers()[0]||await l.ctx.waitForEvent("serviceworker",{timeout:7000});
      return op==="calibrate"?w.evaluate(async()=>chrome.notifications.create("sample",await bell())):
        w.evaluate(()=>chrome.notifications.clear("sample"));
    }
    case "arm":case "stop":case "status":return popup(l,op);
    case "quit":if(l.ctx)return close(l);return null;
    default:throw Error("Unknown action");
  }
}
(async()=>{
  try{
    for await(const line of createInterface({input:process.stdin})){
      const m=JSON.parse(line);
      if(m.op==="init"){assert(!lanes&&[2,3,6].includes(m.lanes.length));lanes=m.lanes}
      const vals=await Promise.all(lanes.map(l=>run(l,m.op)));
      process.stdout.write(JSON.stringify(Object.fromEntries(lanes.map((l,i)=>[l.mode,vals[i]])))+"\n");
      if(m.op==="quit")break;
    }
  }finally{await Promise.allSettled((lanes||[]).map(l=>l.ctx?.close()))}
})().catch(e=>{console.error(e.name,e.message.slice(0,300));process.exitCode=1});
