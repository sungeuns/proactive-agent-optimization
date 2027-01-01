"use strict";
const $=id=>document.getElementById(id);
// Keep the initial English for switching back without rebuilding form controls.
const dict=[...document.querySelectorAll("[data-ko]")].map(e=>[e,e.textContent]);
const requested=new URLSearchParams(location.search).get("lang");
let ko=requested==="ko" || (requested!=="en" && navigator.language.startsWith("ko")),report=null;
const t=(eng,kor)=>ko?kor:eng;
const put=(id,value)=>{$(id).textContent=value;};
const fmt=n=>Number(n.toFixed(2)).toLocaleString("en-US");
const minutes=n=>n+t(" min","분");
const pct=x=>fmt(100*x.hit/x.n)+"%";
function refresh(){
  const [period,window,loss,lag]=["period","duration","loss","lag"].map(k=>Number($(k).value));
  const b=OfferWatch.simulate(period,window),c=OfferWatch.simulate(period,window,loss,lag);
  put("dout",minutes(window)); put("lout",loss*10+"%");put("aout",minutes(lag));
  put("gain","+"+fmt(100*(c.hit-b.hit)/b.n)+t(" pp","%p"));
  put("denom",t("Detected before expiry in "+fmt(c.hit)+" of "+fmt(c.n)+" modeled cases with the signal.",
               "신호를 함께 쓰면 총 "+fmt(c.n)+"개 조건 중 "+fmt(c.hit)+"개에서 종료 전에 발견합니다."));
  for(const [id,x] of [["base",b],["combo",c]]) {
    put(id,pct(x));$(id+"bar").style.width=100*x.hit/x.n+"%";
  }
  const fast=fmt(100*c.timely/c.n)+"%";
  put("insight",t("With the signal, "+fast+" were detected in under 15 minutes. "+fmt(c.missed)+" windows missed entirely.",
    "신호를 함께 쓰면 전체의 "+fast+"를 15분 안에 발견합니다. 끝까지 놓친 경우는 "+fmt(c.missed)+"건입니다."));
}
function show(){
  $("stats").replaceChildren();put("more","");$("save").disabled=!report;
  if (!report) return;
  const s=report.summary;
  for(const [label,value] of [
    [t("Valid hit","유효 수신"),s.hit+"/"+s.eligible],
    [t("Under 15 min","15분 미만"),s.timely+"/"+s.eligible],
    [t("False windows","오탐 구간"),s.falseWindows+"/"+s.negative],
    [t("Unauthorized","미승인 수신"),s.permissionViolations],
    [t("Unknown","관측 불가"),s.unknown]
  ]){
    const div=document.createElement("div"),b=document.createElement("b"),span=document.createElement("span");
    b.textContent=value==="0/0"?"—":value;span.textContent=label;div.append(b,span);$("stats").append(div);
  }
  put("more",t(s.invalidReceipts+" invalid receipts and "+s.duplicate+" duplicate valid receipts. Unknowns are excluded from both denominators.",
    "잘못된 수신 "+s.invalidReceipts+"건, 유효 알림 중복 "+s.duplicate+"건입니다. 관측 불가는 양쪽 분모에서 제외합니다."));
}
function evaluate(){
  try{report=OfferWatch.grade(JSON.parse($("rows").value));put("err","");}
  catch(e){
    report=null;
    const row=e.message.match(/^Check row (\d+)/);
    if(e instanceof SyntaxError) put("err",t("Check JSON syntax.","JSON 문법을 확인하세요."));
    else if(row) put("err",t(e.message, row[1]+"행의 필드, 자료형, ID 중복 여부를 확인하세요."));
    else put("err",t(e.message,"1~10,000개 기록을 JSON 배열로 입력하세요."));
  }
  show();
}
function example(){
  $("rows").value="[\n"+OfferWatch.sample.map(r=>"  "+JSON.stringify(r)).join(",\n")+"\n]";evaluate();
}
// A fixed, fictional clock illustrates the final permission check, including
// a revocation after the hint was queued. This has no transport or storage.
function replayWatch(){
  const scenario=document.querySelector("#cases input:checked").value;
  const revoked=scenario==="revoked";
  const expiry=scenario==="expired"?"12:01":"13:00";
  const checkTime="12:01";
  const steps=[
    ["11:50",t("You approve a one-time alert","사용자가 한 번만 알림을 허용합니다"),
      t("The ₩700,000 limit stays with your agent until "+expiry+".",
        expiry+"까지 유효합니다. 70만 원이라는 한도는 에이전트만 압니다.")],
    ["12:00",t("The store sends a change hint","판매자가 변경 신호를 보냅니다"),
      t("The hint identifies the product and its new version.",
        "어떤 상품이 어느 버전으로 바뀌었는지 알립니다.")]
  ];
  let reason;
  const allowed=!revoked && checkTime<expiry;
  if(revoked){
    steps.push(["12:01",t("You revoke permission","사용자가 동의를 철회합니다"),
      t("Your cancellation takes effect before the queued hint is processed.",
        "대기 중인 신호를 처리하기 전에 철회가 반영됩니다.")]);
    reason=t("A queued hint cannot override your cancellation.","이미 도착한 신호도 철회한 권한을 되살릴 수 없습니다.");
  }else if(!allowed){
    steps.push([checkTime,t("The watch expires","알림 기한이 끝납니다"),
      t("The agent checks permission at the exact cutoff.",
        "에이전트가 권한을 확인한 순간이 만료 시각과 같습니다.")]);
    reason=t("The sale is still on, but permission has ended.","할인은 진행 중이지만 알림 동의가 만료됐습니다.");
  }else{
    steps.push([checkTime,t("The agent rechecks the store","에이전트가 판매처에서 다시 확인합니다"),
      t("Queen is in stock at ₩700,000 delivered. Permission is active.",
        "퀸 재고가 있고 배송비 포함 70만 원입니다. 동의도 유효합니다.")]);
    reason=scenario==="duplicate"
      ? t("The same hint arrives again at 12:02. The watch is already complete.",
          "12:02에 같은 신호가 다시 왔지만 이미 완료한 요청입니다.")
      : t("The watch closes after one alert.","한 번 알린 뒤 요청을 종료합니다.");
  }
  $("steps").replaceChildren(...steps.map(([at,action,detail])=>{
    const row=document.createElement("li");
    const time=document.createElement("time");
    const title=document.createElement("strong");
    const note=document.createElement("p");
    time.textContent=at;
    title.textContent=action;
    note.textContent=detail;
    row.append(time,title,note);
    return row;
  }));
  $("decision").classList.toggle("quiet",!allowed);
  put("receipt",allowed?t("1 alert in the local inbox","로컬 수신함 알림 1건"):t("0 alerts in the local inbox","로컬 수신함 알림 0건"));
  put("reason",reason);
}
$("cases").addEventListener("change",replayWatch);

let copyTimer;
$("copy").onclick=async()=>{
  clearTimeout(copyTimer);
  try{
    await navigator.clipboard.writeText($("cmd").textContent);
    put("copy-status",t("Command copied.","명령어를 복사했습니다."));
  }catch{
    const selection=window.getSelection();
    selection.selectAllChildren($("cmd"));
    put("copy-status",t("Use your device’s Copy command on the selection.","선택한 명령어를 기기에서 복사하세요."));
  }
  copyTimer=setTimeout(()=>put("copy-status",""),4500);
};

function language(){
  document.documentElement.lang=ko?"ko":"en";
  for(const link of document.querySelectorAll('a[href^="bindings.html"]')){
    link.href="bindings.html?lang="+document.documentElement.lang;
  }
  $("audit-link").href="audit.html?lang="+document.documentElement.lang;
  $("replay-link").href="replay.html?lang="+document.documentElement.lang;
  $("timing-link").href="timing.html?lang="+document.documentElement.lang;
  $("offer-link").href="replay.html?lang="+document.documentElement.lang+"#offer";
  $("intent-link").href="intent.html?lang="+document.documentElement.lang;
  $("bench-link").href="bench.html?lang="+document.documentElement.lang;
  for(const [e,eng] of dict)e.textContent=ko?e.dataset.ko:eng;
  // Each stacked row on a narrow screen repeats the translated column names.
  const columns=document.querySelectorAll("#replay th");
  for(const cell of document.querySelectorAll("#replay td")){
    cell.dataset.label=columns[cell.cellIndex].textContent;
  }
  document.title=t("Proactive Agent Optimization · Price watch lab","Proactive Agent Optimization · 가격 알림 실험실");
  $("lang").lang=ko?"en":"ko";
  put("lang",ko?"English":"한국어");
  put("copy-status","");
  replayWatch();
  comparePolicies();
  refresh();
  if($("err").textContent)evaluate();
  else show();
}
$("lang").onclick=()=>{ko=!ko;language();};
function showStarts(){
  const role=$("audiences").querySelector("input:checked").value;
  for(const link of $("trial-actions").querySelectorAll("[data-roles]")){
    link.hidden=!link.dataset.roles.split(" ").includes(role);
  }
}
$("audiences").onchange=showStarts;
window.addEventListener("pageshow",showStarts);
showStarts();
$("audiences").hidden=false;
for(const e of document.querySelectorAll(".controls input,.controls select"))e.oninput=refresh;
$("reset").onclick=()=>{for (const [id,value] of Object.entries({period:360,duration:45,loss:1,lag:2})) $(id).value=value;refresh();};
$("evaluate").onclick=evaluate;$("example").onclick=example;
$("rows").oninput=()=>{report=null;put("err","");show();};
$("save").onclick=()=>{
  if(!report)return;
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));
  a.download="offerwatch-report.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
function comparePolicies(){
  const panel=window.paoPanels[$("panel").value];
  const field=$("metric").value;
  const names={
    scheduled:t("Scheduled","예고 시각 기준"),
    push:t("Push","신호만 사용"),
    hybrid:t("Hybrid","신호와 일정"),
    periodic:t("Periodic","12시간 간격"),
    random:t("Random","무작위")
  };
  const n=panel.scheduled.n;
  put("panel-remark", t("Each strategy has "+fmt(n)+" eligible windows.",
      "각 방식에 같은 "+fmt(n)+"개 할인 구간을 적용했습니다."));
  $("comparison").replaceChildren(...Object.entries(names).map(([key,name])=>{
    const data=panel[key], hits=data[field], rate=100*hits/n;
    const row=document.createElement("div");
    const label=document.createElement("strong"), visual=document.createElement("div");
    const score=document.createElement("b"), cost=document.createElement("small");
    const meter=document.createElement("div");
    meter.className="policy-meter";
    const bar=document.createElement("div");
    bar.style.width=rate+"%";meter.append(bar);visual.append(meter,cost);
    label.textContent=name;
    cost.textContent=t(fmt(data.reads)+" reads · "+fmt(data.callbacks)+" callbacks",
                       "조회 "+fmt(data.reads)+"건 · 콜백 "+fmt(data.callbacks)+"건");
    score.textContent=fmt(rate)+"% · "+fmt(hits);
    row.append(label,visual,score);
    return row;
  }));
}
for(const id of ["panel","metric"]) $(id).onchange=comparePolicies;
example();language();
