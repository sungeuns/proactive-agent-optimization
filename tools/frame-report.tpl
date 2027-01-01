<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>화면에 뜬 할인 알림 점검 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:16px/1.62 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;color:#152844;background:#f3f5f2;font-variant-numeric:tabular-nums}
main{width:min(1040px,94%);margin:auto;padding:32px 0}
header{background:#152844;color:white;border-radius:22px;padding:clamp(18px,4vw,42px)}
small,h3{font-weight:700;letter-spacing:.04em}small{color:#78e3be}
h1{font-size:clamp(26px,4.5vw,42px);line-height:1.23;margin:8px 0 12px}
h2,h3,p{margin:0 0 12px}h2{font-size:1.36rem}h3{font-size:1rem}
p{max-width:70ch}
section,details{border:1px solid #d3dcd8;margin:18px 0;padding:clamp(12px,3vw,26px);background:white;border-radius:16px}
summary{cursor:pointer;font-weight:750}
summary+*{margin-top:16px}
button,input,textarea{font:inherit;max-width:100%;border-radius:8px}
button{padding:11px 17px;background:#14584f;color:white;font-weight:700;border:none;cursor:pointer}
header button{color:#102b39;background:#78e3be}
button:disabled{background:#d3dcd8;color:#455366;cursor:default}
:focus-visible{outline:3px solid #e08628;outline-offset:3px}
label{display:block;margin:12px 0}
input[type=text],textarea{display:block;margin-top:6px;background:white;color:inherit;padding:6px 10px;border:1px solid #748592}
textarea{font-family:monospace;width:100%}
input[type=file]{display:block;margin-top:8px}
figure{margin:0;min-width:0}
canvas{display:block;width:100%;height:auto;background:#f3f5f2}
.cards,.stats,.faces{display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr));margin:14px 0}
.cards div,.stats div{padding:14px;background:#edf5f2;border-radius:12px}
.stats b{display:block;font-size:1.64rem}
.cards div{background:#efefea}
table{border-collapse:collapse;text-align:left;width:100%}
th,td{border-bottom:1px solid #d3dcd8;padding:9px 6px;vertical-align:top}
th{font-size:.91em}
#status{color:#14584f;font-weight:bold}
#status.bad,.warn{color:#90360c}
#save{margin-bottom:12px}
code{word-break:break-all;background:#edf5f2}
@media(max-width:690px){
.faces,.cards{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}
table,thead,tbody,tr,th,td{display:block}thead{position:absolute;clip-path:inset(100%)}
td{border:0;padding:3px 0}tr{border-bottom:1px solid #d3dcd8;padding:9px 0}
td:before{content:attr(data-label);display:inline-block;min-width:5.1em;color:#41536a;font-weight:700}
}
</style>
</head>
<body>
<main>
<header>
<small>OfferWatch　/　화면 관측 실습</small>
<h1>할인이 끝나기 전에 알림이 떴을까?</h1>
<p>배송비 포함 70만 원인 퀸 매트리스와 70만 1원인 상품을 구별해 보세요. 가상 화면 10쌍에는 틀린 금액, 중복, 지각과 기록 누락이 섞여 있습니다.</p>
<button id="demo">가상 화면으로 실습하기</button>
</header>
<details id="setup">
<summary>직접 관측한 테스트 화면 넣기</summary>
<p>동의받은 시험 기기에서 사전에 정한 한 상품과 한 화면 양식만 사용합니다. 아래 형식의 PNG를 준비하세요. 이 페이지는 화면을 녹화하지 않으며 파일을 외부로 보내지 않습니다. 개인 정보가 보이는 화면은 선택하지 마세요.</p>
<label>① 사전에 정한 계획 한 쌍당 한 줄<br>번호, 시작, 종료, 가격·재고 충족(1 또는 0), 철회 시각(없으면 -)
<textarea id="plan" rows="3" spellcheck="false" autocomplete="off" placeholder="P001,0,5000,1,-&#10;P002,0,5000,1,1500"></textarea></label>
<label>② 허용할 최대 관측 간격 (밀리초)<input id="gap" type="text" inputmode="numeric" value="100" size="9"></label>
<p>각 쌍의 공통 기준 시점에서 잰 상대 밀리초를 씁니다. 행사 직전부터 종료 이후까지, 시작 직후 빈 화면도 담으세요. 종료와 철회 시각은 허용 구간에서 제외합니다. 시계 오차로 판정이 달라지면 별도 검토가 필요합니다.</p>
<label>③ 기준 PNG 3장과 관측 PNG를 한 번에 선택
<input id="files" type="file" multiple accept=".png"></label>
<p><code>blank.png</code>는 빈 화면, <code>exact.png</code>는 상품과 총액이 맞는 화면, <code>wrong.png</code>는 확인된 오표시입니다. 관측 파일명은 <code>P001_A_-50.png</code>나 <code>P001_B_130.png</code>처럼 번호, 조건, 시각을 씁니다.</p>
<p>테스트 알림만 보이도록 미리 같은 크기로 자른 불투명한 PNG를 사용하세요. 한 장에 최대 200만 화소와 8 MiB, 전체 5천 장(기준 제외)과 128 MiB까지 지원합니다. 다른 화면과 해독 실패는 미상으로 남깁니다.</p>
<button id="run">선택한 화면 비교하기</button>
<button id="clear">모두 지우기</button>
</details>
<p id="status" role="status" aria-live="polite"></p>
<section id="result" hidden>
<h2 id="heading"></h2>
<div class="faces">
<figure><figcaption>빈 화면</figcaption><canvas></canvas></figure>
<figure><figcaption>상품과 총액 일치</figcaption><canvas></canvas></figure>
<figure><figcaption>확인된 오표시</figcaption><canvas></canvas></figure>
</div>
<p>기준 화면 세 장의 내용을 직접 확인하세요. 픽셀이 같아도 기준을 잘못 정하면 결과도 틀립니다. 표시 기록만으로 사람이 읽었는지는 알 수 없습니다.</p>
<div class="stats" id="stats"></div>
<h3>허용된 행사에서 한 번만 제때 표시된 비율</h3>
<div class="cards" id="rates"></div>
<p id="context"></p>
<p>첫 표시 시각은 마지막 빈 화면 다음부터 첫 일치 화면까지의 구간입니다. 시작 후 15분, 종료, 철회 중 가장 이른 시각 전에 첫 표시가 확인돼야 합니다. 이미 표시한 알림이 계속 보인 경우도 따로 적습니다.</p>
<button id="save" disabled>기록 JSON 저장</button>
<p>저장하는 파일에는 시험 번호, 상대 시각, 계획과 분류만 담습니다. 비공개로 보관하고 실험 폴더에서 <code id="cmd"></code>로 다시 채점할 수 있습니다.</p>
<table aria-label="계획별 표시 판정">
<thead><tr><th>시험</th><th>판정</th><th>첫 표시 구간</th><th>장수</th><th>확인할 내용</th></tr></thead>
<tbody></tbody>
</table>
</section>
<p>정적인 시험 화면 전용입니다. 샘플 사이에 사라진 표시나 화면에 가려진 알림은 놓칠 수 있습니다. 실제 구매 가능 여부와 알림 허용 기록은 별도로 확인하세요.</p>
</main>
<script>
"use strict";
const trial = __FRAME_TRIAL__;

const $ = id => document.getElementById(id);
function must(ok,message="입력 형식을 확인하세요.") { if(!ok) throw new Error(message); }
function number(raw) {
  must(/^(?:0|-?[1-9]\d{0,14})$/.test(raw),"시각과 간격은 앞에 0이 없는 상대 밀리초 정수로 적어 주세요.");
  return Number(raw);
}
function parsePlan(text) {
  const lines=text.trim().split(/\r?\n/), seen=new Set();
  must(lines.length<=1000,"한 번에 1,000쌍까지 비교합니다.");
  return lines.map((line,i)=>{
    const fields=line.split(",").map(s=>s.trim()), [id,a,b,yes,cut]=fields;
    const msg="계획 "+(i+1)+"행을 확인하세요. 같은 번호를 두 번 쓸 수 없습니다.";
    must(fields.length===5 && /^P\d{1,6}$/.test(id) && !seen.has(id) && /^[01]$/.test(yes),msg);
    seen.add(id);
    const start=number(a),end=number(b);
    must(start<end,msg);
    return {id,start,end,eligible:yes==="1",revoked:cut==="-"?null:number(cut)};
  });
}
// Mirror pilot.display.grade and pilot.display_cli.single_timely on validated input.
function assess(plan,samples,gap) {
  const {start,end,eligible,revoked}=plan;
  const stop=Math.min(end,revoked??end),cut=Math.min(stop,start+900000);
  const target=eligible && start<stop;
  if(samples==null) return {target,outcome:target?"unknown":"missing",notes:["기록 누락"],episodes:[]};
  let baseline=null,blank=null,prev=null,active=false,inside=false,before=false,after=false;
  let incomplete=false,fail=false,ambiguous=false;
  const notes=new Set(),episodes=[];
  const unsure=s=>{incomplete=true;notes.add(s);};
  const violation=s=>{fail=true;notes.add(s);};
  for(const [t,state] of samples) {
    if(prev!==null && t-prev>gap) unsure("긴 관측 간격");
    prev=t;
    if(t<start) baseline=state==="blank" && start-t<=gap?t:null;
    else if(t<end) {inside=true;before||=t<stop;after||=t>=stop;}
    if(state==="unknown"){unsure("미상 화면");continue;}
    if(state==="blank"){active=false;blank=t;continue;}
    if(state==="wrong" || !eligible)violation("조건 불일치");
    if(!active){episodes.push([blank,t]);active=true;}
    if(t>=end)notes.add("종료 이후 보임");
    if(revoked!==null && t>=revoked)notes.add("철회 이후 보임");
  }
  if(baseline===null)unsure("시작 전 공백 미확인");
  if(prev<end)unsure("종료 미관측");
  if(!inside)unsure("행사 중 미관측");
  if(start<stop && stop<end && !(before && after))unsure("철회 전후 관측 부족");
  if(episodes.length>1)violation("중복");
  for(const [lo,hi] of episodes) {
    if(hi<start)violation("너무 이름");
    else if(lo===null || lo<start || baseline===null) ambiguous=true;
    for(const [until,label] of [[end,"늦은 표시"],[revoked,"철회 후 표시"],[cut,"기한 경과"]]) {
      if(until!==null && hi>=until) {
        if(lo!==null && lo>=until)violation(label);
        else ambiguous=true;
      }
    }
  }
  if(ambiguous)notes.add("시각 경계 불확실");
  const outcome=target
    ? fail?"failed":incomplete||ambiguous?"unknown":episodes.length?"hit":"failed"
    : episodes.length?"alert_sampled":incomplete?"unknown":"sampled_blank";
  return {target,outcome,episodes,notes:[...notes]};
}
function summarize(study) {
  const {plan,observations,max_gap}=study;
  const index=new Map(observations.map(r=>[r.id+r.arm,r.samples]));
  const rows=[],arms={A:{hit:0,unknown:0},B:{hit:0,unknown:0}};
  let n=0,missing=0,frames=0,unknown=0,wrong=0;
  for(const p of plan)for(const arm of ["A","B"]) {
    const samples=index.get(p.id+arm), r=assess(p,samples,max_gap);
    if(r.target){
      if(arm==="A")n++;
      if(r.outcome!=="failed")arms[arm][r.outcome]++;
    }
    if(samples==null)missing++;
    for(const [,s] of samples||[]){unknown+=s==="unknown";wrong+=s==="wrong";}
    frames+=samples?.length||0;
    rows.push({...r,id:p.id,arm,size:samples?.length||0});
  }
  return {rows,n,arms,missing,frames,unknown,wrong};
}

const labels=["blank","exact","wrong"];
const cap=8*1024*1024;
const crcTable=Uint32Array.from({length:256},(_,v)=>{
  for(let i=0;i<8;i++) v=(v>>>1)^((v&1)?0xedb88320:0);
  return v;
});
function inspect(buffer) {
  const v=new DataView(buffer),b=new Uint8Array(buffer);
  must(v.getUint32(0)===0x89504e47 && v.getUint32(4)===0x0d0a1a0a && v.getUint32(8)===13 && v.getUint32(12)===0x49484452);
  const w=v.getUint32(16),h=v.getUint32(20);
  must(w>0 && h>0 && w<=8192 && h<=8192 && w*h<=2000000 && b[24]===8 && [2,6].includes(b[25]));
  for(let pos=8;pos<buffer.byteLength;){
    const type=v.getUint32(pos+4),end=pos+8+v.getUint32(pos);
    must(end+4<=buffer.byteLength && type!==0x6163544c && type!==0x65584966);
    let crc=-1;
    for(let i=pos+4;i<end;i++)crc=(crc>>>8)^crcTable[(crc^b[i])&255];
    must((~crc>>>0)===v.getUint32(end));
    pos=end+4;
    if(type===0x49454e44){must(pos===buffer.byteLength);return [w,h];}
  }
  throw new Error();
}
const work=document.createElement("canvas");
const ctx=work.getContext("2d",{willReadFrequently:true});
async function pixels(file) {
  try{
    must(file.size<=cap);
    const buffer=await file.arrayBuffer();
    const [w,h]=inspect(buffer);
    const bitmap=await createImageBitmap(new Blob([buffer],{type:"image/png"}),{colorSpaceConversion:"none"});
    try{
      must(bitmap.width===w && bitmap.height===h);
      work.width=w;work.height=h;
      ctx.drawImage(bitmap,0,0);
      const data=ctx.getImageData(0,0,w,h);
      for(let i=3;i<data.data.length;i+=4)must(data.data[i]===255);
      return data;
    }finally{bitmap.close();}
  }catch{return null;}
  finally{work.width=1;work.height=1;}
}
function same(a,b) {
  if(!b || a.width!==b.width || a.height!==b.height)return false;
  const x=new Uint32Array(a.data.buffer),y=new Uint32Array(b.data.buffer);
  for(let i=0;i<x.length;i++)if(x[i]!==y[i])return false;
  return true;
}
function demoInput() {
  const blobs=trial.images.map(png=>new Blob([Uint8Array.from(atob(png),c=>c.charCodeAt(0))],{type:"image/png"}));
  const files=labels.map((label,i)=>[label+".png",blobs[i]]);
  trial.pairs.forEach((pair,index)=>pair.forEach((trace,j)=>{
    for(const [t,k] of trace)files.push([trial.plan[index].id+"_"+"AB"[j]+"_"+t+".png",blobs[k]]);
  }));
  return {plan:trial.plan,max_gap:trial.max_gap,files};
}
function manualInput(){
  const max_gap=number($("gap").value.trim());
  must(max_gap>0,"허용 간격은 0보다 커야 합니다.");
  const selected=$("files").files;
  must(selected.length<=5003,"기준 세 장과 관측 5,000장 이하로 준비하세요.");
  return {plan:parsePlan($("plan").value),max_gap,files:Array.from(selected,f=>[f.name,f])};
}
async function classify({plan,max_gap,files},version) {
  const refs={},groups=new Map(),seen=new Set(),ids=new Set(plan.map(p=>p.id));
  let size=0,count=0;
  for(const [file,blob] of files) {
    size+=blob.size;
    must(size<=128*1024*1024,"파일 총량이 128 MiB를 넘습니다.");
    must(!seen.has(file),"같은 파일명이나 시각이 중복됐습니다.");
    seen.add(file);
    const key=labels.find(n=>n+".png"===file);
    if(key){refs[key]=blob;continue;}
    const part=/^(P\d{1,6})_([AB])_(-?\d+)\.png$/.exec(file);
    must(part && ids.has(part[1]),"파일 이름, 계획 번호, A 또는 B 표시를 확인하세요.");
    const id=part[1]+part[2];
    if(!groups.has(id))groups.set(id,[]);
    groups.get(id).push([number(part[3]),blob]);
    count++;
  }
  must(labels.every(k=>refs[k]),"빈 화면, 정상 표시, 오표시 기준 세 장이 모두 필요합니다.");
  const bases=[];
  for(const k of labels){
    const image=await pixels(refs[k]);
    must(version===job);
    must(image && bases.every(b=>image.width===b.width && image.height===b.height && !same(b,image)),
         "기준 PNG 세 장의 크기와 내용을 확인하세요. 8비트 RGB 또는 불투명 RGBA로 각각 다른 화면이 필요합니다.");
    bases.push(image);
  }
  let done=0;
  const observations=[];
  for(const p of plan)for(const arm of ["A","B"]){
    const batch=groups.get(p.id+arm),samples=[];
    if(!batch)continue;
    for(const [t,file] of batch.sort((x,y)=>x[0]-y[0])){
      const actual=await pixels(file);
      must(version===job);
      samples.push([t,labels[bases.findIndex(b=>same(b,actual))]||"unknown"]);
      if(++done%40===0)$("status").textContent=count+"장 중 "+done+"장 비교 중";
    }
    observations.push({...p,arm,samples});
  }
  return {study:{plan,max_gap,observations},bases};
}

const names={failed:"실패",hit:"제때 한 번",unknown:"미상",missing:"기록 누락",alert_sampled:"대조군에 표시",sampled_blank:"대조군 무표시"};
const body=document.querySelector("tbody"),canvases=document.querySelectorAll("canvas");
let job=0,output=null;
function reset() {
  job++;
  output=null;
  $("result").hidden=true;
  $("save").disabled=true;
  $("status").textContent="";
  $("status").className="";
  for(const c of canvases)c.width=1;
  for(const root of [body,$("stats"),$("rates"),$("context"),$("heading"),$("cmd")])root.replaceChildren();
}
function metric(parent,label,value) {
  const tile=document.createElement("div"),b=document.createElement("b");
  b.textContent=value;
  tile.append(b,document.createTextNode(label));
  $(parent).append(tile);
}
function display({study,bases},demo){
  const board=summarize(study),{n,arms,rows}=board;
  $("heading").textContent=demo?"가상 화면 연습 결과":"선택한 시험 화면 결과";
  bases.forEach((img,i)=>{
    const c=canvases[i];
    c.width=img.width;c.height=img.height;c.getContext("2d").putImageData(img,0,0);
  });
  metric("stats","계획한 쌍",study.plan.length+"쌍");
  metric("stats","관측 화면",board.frames+"장");
  metric("stats","누락된 조건",board.missing+"건");
  metric("stats","기준과 일치한 오표시",board.wrong+"장");
  metric("stats","미상 화면",board.unknown+"장");
  metric("stats","허용된 행사",n+"쌍");
  const range=(lo,hi,unit)=>n?[lo,hi].map(v=>Number((100*v/n).toFixed(3))).join(" ~ ")+unit:"산출 불가";
  for(const [arm,{hit,unknown}] of Object.entries(arms)){
    metric("rates",arm+" · 성공 "+hit+"건 / 미상 "+unknown+"건",range(hit,hit+unknown,"%"));
  }
  const diff=arms.B.hit-arms.A.hit;
  metric("rates","B − A 차이",range(diff-arms.A.unknown,diff+arms.B.unknown,"%p"));
  $("context").textContent=(demo?"이 실습의 A와 B는 오류를 의도적으로 심은 두 화면입니다. HTML과 JSON-LD의 효과를 추정할 수 없습니다. ":"")+
    "범위는 미상 건을 모두 실패 또는 성공으로 처리한 한계입니다. 대조군은 제외했습니다. 신뢰구간이 아닙니다.";
  const headers=Array.from(document.querySelectorAll("th"),h=>h.textContent);
  for(const r of rows){
    const tr=document.createElement("tr"),first=r.episodes[0];
    const values=[r.id+" · "+r.arm,names[r.outcome],first?"("+(first[0]??"?")+", "+first[1]+"] ms":"—",r.size,r.notes.join(" · ")||"—"];
    values.forEach((v,i)=>{
      const td=document.createElement("td");td.dataset.label=headers[i];td.textContent=v;
      if(i===1 && !["hit","sampled_blank"].includes(r.outcome))td.className="warn";
      tr.append(td);
    });
    body.append(tr);
  }
  const filename=demo?"practice-display.json":"local-display.json";
  output={study,filename};
  $("cmd").textContent="python3 -B -m pilot.display_cli "+filename;
  $("save").disabled=false;
  $("result").hidden=false;
  $("status").textContent=demo?"가상 연습을 마쳤습니다. 실제 참여자 자료는 없습니다.":"화면 비교를 마쳤습니다. 원본과 대조하세요.";
}
async function run(demo){
  reset();
  const version=job;
  $("status").textContent="기준 화면 확인 중";
  try{
    const data=await classify(demo?demoInput():manualInput(),version);
    if(version===job)display(data,demo);
  }catch(e){
    if(version!==job)return;
    reset();
    $("status").textContent=e.message&&/^[가-힣0-9]/.test(e.message)?e.message:"파일과 브라우저의 PNG 지원을 확인하세요.";
    $("status").className="bad";
  }
}
$("demo").onclick=()=>run(true);
$("run").onclick=()=>run(false);
for(const id of ["plan","gap","files"])$(id).oninput=reset;
$("files").onchange=reset;
function clearAll(){reset();$("files").value="";$("plan").value="";$("gap").value="100";}
$("clear").onclick=clearAll;
window.addEventListener("pagehide",clearAll);
$("save").onclick=()=>{
  if(!output)return;
  const link=document.createElement("a");
  const url=URL.createObjectURL(new Blob([JSON.stringify(output.study)],{type:"application/json"}));
  link.href=url;link.download=output.filename;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),5000);
};
</script>
</body>
</html>
