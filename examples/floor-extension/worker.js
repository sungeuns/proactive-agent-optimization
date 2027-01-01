"use strict";
importScripts("terms.js","seller.js");
const id="ow-fixture", boot=crypto.randomUUID();
const modes=["first","last","html","typed","flex","guard","audit","twice"];
const snap=async()=>(await chrome.storage.local.get("watch")).watch;
const put=s=>chrome.storage.local.set({watch:s});
let tail=Promise.resolve();
function serial(fn){
  const p=tail.then(fn,fn);tail=p.catch(()=>{});return p;
}
function active(s,key){
  return s?.key===key&&s.status==="armed"&&s.left>0;
}
async function bell(){
  const c=new OffscreenCanvas(64,64), g=c.getContext("2d");
  g.fillStyle="#0b574f";g.fillRect(0,0,64,64);
  g.fillStyle="#cffbe5";g.beginPath();g.arc(32,32,19,0,2*Math.PI);g.fill();
  g.fillStyle="#0b574f";g.beginPath();g.arc(32,32,11,0,2*Math.PI);g.fill();
  const iconUrl="data:image/png;base64,"+btoa(String.fromCharCode(...new Uint8Array(await(await c.convertToBlob()).arrayBuffer())));
  return {type:"basic",iconUrl,title:"OfferWatch · 모의 할인 UTC",
    message:"배송비 포함 90,000원 · save10",requireInteraction:true};
}
async function stop(){
  const s=await snap();
  if(s){s.status="stopped";s.left=0;await put(s)}
  await chrome.alarms.clearAll();
  await chrome.notifications.clear(id);
}
async function schedule(){
  const s=await snap();
  if(!s)return;
  if(s.boot!==boot&&(s.status==="sending"||(s.status==="armed"&&(!s.left||s.events[1])))){
    // An interrupted send or spent private check has an unknown outcome.
    // Never replay it after a worker restart.
    s.status="error"; await put(s);
    await chrome.notifications.clear(id);return;
  }
  if(s.status==="sent"||s.status==="sending"){
    if(s.clear<=Date.now())await chrome.notifications.clear(id);
    else if(!await chrome.alarms.get("clear"))await chrome.alarms.create("clear",{when:s.clear});
  }
  if(!active(s,s.key))return;
  for(let i=0;i<2;i++){
    const key=s.key+"."+i;
    if(!s.events[i]&&!await chrome.alarms.get(key)){
      await chrome.alarms.create(key,{when:Math.max(Date.now()+5,s.at[i])});
    }
  }
}
async function arm(mode,scenario){
  if(!modes.includes(mode)||!["late","early","wording","older","none","stuck","wrong","unknown"].includes(scenario))throw Error("Unsupported trial");
  if(await chrome.notifications.getPermissionLevel()!=="granted")throw Error("Notifications unavailable");
  const plan=await seller.plan(mode,scenario);
  if(!modes.includes(plan.mode)||plan.at.length!==2||plan.at.some(t=>!Number.isSafeInteger(t))||
    !Number.isSafeInteger(plan.span)||plan.span<1200||plan.span>20000||plan.at[0]+plan.span>plan.at[1]||
    plan.at[1]>Date.now()+150000||plan.at[0]<=Date.now())throw Error("Invalid schedule");
  await stop();
  await put({...plan,key:crypto.randomUUID(),boot,events:[null,null],left:plan.mode==="twice"?2:1,status:"armed"});
  await schedule();
}
async function update(key,i,fn){
  return serial(async()=>{
    const s=await snap();
    if(!active(s,key))return null;
    if(await fn(s)===false)return null;
    await put(s);
    return s;
  });
}
async function wake(key,i){
  const first=await update(key,i,s=>{
    if(s.events[i])return false;
    const t=Date.now(),start=s.at[i];
    s.events[i]={at:t,otherWorker:s.boot!==boot,action:t<start||t>=start+s.span?"expired":"read"};
    if(s.events[i].action==="expired"&&i===1)s.status="done";
  });
  if(!first||first.events[i].action!=="read")return;
  try{
    const {head:h,doc}=await seller.read(first,i);
    const permit=await update(key,i,s=>{
      const t=Date.now(),e=s.events[i];
      e.action=h?.start===s.at[i]&&h.end===s.at[i]+s.span?terms.choose(s.mode,i,h,doc,t,s.events[0]?.rev):"hold";
      if(terms.sale(h,t))e.rev=h.rev;
      if(e.action==="check"){s.left--;e.request=t}
      else if(i===1)s.status="done";
    });
    if(!permit||permit.events[i].action!=="check")return;
    const q=await seller.quote(permit,i);
    const icon=await bell();
    await serial(async()=>{
      const s=await snap();
      if(s?.key!==key||s.status!=="armed")return;
      const t=Date.now(),e=s.events[i];
      e.reply=t;
      if(!terms.confirmed(q,h,t)||t+540>=h.end){
        e.action=t+540>=h.end?"late":"declined";
        if(i===1||s.left===0)s.status="done";
        await put(s);return;
      }
      s.clear=Math.min(t+(s.span>=12000?6000:820),h.end-140);
      s.status="sending";e.action="sending";await put(s);
      await chrome.alarms.create("clear",{when:s.clear});
      if(Date.now()+250>=s.clear){e.action="late";s.status="done";await put(s);return}
      await chrome.notifications.create(id,icon);
      e.action="sent";e.sent=Date.now();s.status="sent";await put(s);
    });
  }catch{
    await serial(async()=>{
      const s=await snap();
      if(s?.key!==key||!["sending","armed"].includes(s.status))return;
      s.events[i].action="error";
      if(i===1||!s.left||s.status==="sending")s.status="error";
      await put(s);
    });
  }
}
chrome.alarms.onAlarm.addListener(a=>{
  if(a.name==="clear"){
    void serial(async()=>{
      const s=await snap();
      if(!s?.clear)return;
      if(s.clear<=Date.now())await chrome.notifications.clear(id);
      else await schedule();
    });
    return;
  }
  const m=/^([0-9a-f-]{36})\.([01])$/.exec(a.name);
  if(m)void wake(m[1],Number(m[2]));
});
chrome.runtime.onMessage.addListener((m,from,reply)=>{
  if(from.id!==chrome.runtime.id||from.url!==chrome.runtime.getURL("popup.html"))return false;
  serial(async()=>{
    if(m.action==="start")await arm(m.mode,m.scenario);
    else if(m.action==="stop")await stop();
    else if(m.action!=="status")throw Error("Unsupported action");
    const s=await snap();
    if(s){delete s.key;delete s.boot}
    return {ok:true,watch:s||null};
  }).then(reply,()=>reply({ok:false}));return true;
});
chrome.runtime.onStartup.addListener(()=>void serial(schedule));
void serial(schedule);
