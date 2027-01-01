"use strict";
// Only the parent process's ephemeral extension copies and private X servers.
const {chromium}=require("playwright"), assert=require("node:assert/strict");
const {createInterface}=require("node:readline"), {join}=require("node:path");
const {readFileSync,realpathSync}=require("node:fs");
const input=createInterface({input:process.stdin});
let lanes=[];
function send(d){process.stdout.write(JSON.stringify(d)+"\n")}
async function launch(lane){
  const {env}=lane,dir=env.HOME,ext=join(dir,"ext");
  assert(/^\/tmp\/offer-screen-[a-zA-Z0-9_-]+$/.test(dir)&&realpathSync(dir)===dir);
  assert.equal(env.DBUS_SESSION_BUS_ADDRESS,"unix:path="+dir+"/bus");
  assert.equal(env.XAUTHORITY,dir+"/auth");
  assert(/^:\d{4,5}$/.test(env.DISPLAY));
  assert.equal(JSON.parse(readFileSync(join(ext,"manifest.json"))).name,"OfferWatch · 할인 실습");
  const args=["--disable-extensions-except="+ext,"--load-extension="+ext,
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--disable-background-networking",
    "--no-proxy-server","--window-position=650,210","--window-size=800,590"];
  const ctx=lane.ctx=await chromium.launchPersistentContext(join(dir,"profile"),{
    args,channel:"chromium",headless:false,env,ignoreDefaultArgs:["--disable-extensions"],timeout:15000});
  if(!lane.url){
    const w=ctx.serviceWorkers()[0]||await ctx.waitForEvent("serviceworker",{timeout:8000});
    lane.url=new URL("popup.html",w.url()).href;
  }
  return ctx.browser().version();
}
async function popup(lane,action){
  const p=await lane.ctx.newPage();
  p.setDefaultTimeout(6500);
  try{
    await p.goto(lane.url);
    await p.waitForSelector("#summary[data-status]");
    if(action==="arm"){
      await p.locator("#mode").selectOption(lane.mode);
      await p.click("#start");await p.waitForSelector('[data-status="armed"]');
    }else if(action==="stop"){
      await p.click("#stop");await p.waitForSelector('[data-status="stopped"]');
    }
    const r=await p.evaluate(async()=>{
      const {watch}=await chrome.runtime.sendMessage({action:"status"});
      const notes=Object.keys(await chrome.notifications.getAll()).length;
      const alarms=(await chrome.alarms.getAll()).length;
      return {watch,notes,alarms};
    });
    return r;
  }finally{await p.close()}
}
async function command(m){
  if(m.op==="init"){
    assert(lanes.length===0&&m.lanes.length<=8);
    lanes=m.lanes;
  }
  if(m.op==="close"||m.op==="quit"){
    await Promise.all(lanes.map(async l=>{if(l.ctx){await l.ctx.close();l.ctx=null}}));
    return true;
  }
  return Promise.all(lanes.map(async l=>{
    if(m.op==="init"||m.op==="open")return launch(l);
    if(m.op==="calibrate"||m.op==="hide"){
      const w=l.ctx.serviceWorkers()[0];
      return m.op==="calibrate"?w.evaluate(async()=>chrome.notifications.create("sample",await bell())):
       w.evaluate(()=>chrome.notifications.clear("sample"));
    }
    if(["arm","stop","inspect"].includes(m.op))return popup(l,m.op);
    if(m.op==="tabs")return l.ctx.pages().map(p=>p.url()==="about:blank");
    throw Error("Unknown command");
  }));
}
(async()=>{try{
  for await(const line of input){
    const m=JSON.parse(line);const r=await command(m);send(r);if(m.op==="quit"){input.close();process.stdin.unref();break;}
  }
}finally{
  await Promise.allSettled(lanes.map(l=>l.ctx?.close()));
}})().catch(err=>{console.error(err.name,err.message.split("\n")[0].slice(0,220));process.exit(1)});
