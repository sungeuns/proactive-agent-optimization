<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>배송비가 바뀐 순간 · OfferWatch 실습</title>
<style>
*{box-sizing:border-box}
:root{--ink:#142746;--blue:#2848cd;--sea:#006451;--line:#d2dce9}
body{margin:0;font:16px/1.6 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;color:var(--ink);background:#f3f6fb;font-variant-numeric:tabular-nums}
main{width:min(980px,94%);margin:auto;padding:2rem 0 3rem}
nav,.metrics,.hero,.row{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}
nav{margin-bottom:1rem;font-size:.92rem}nav b{font-size:1.05rem;letter-spacing:.04em}nav span{color:#526582}
header,section{border-radius:18px;padding:clamp(1rem,3.1vw,2.1rem);margin-bottom:1.1rem}
header{background:#142746;color:white}section{background:white;border:1px solid var(--line)}
h1,h2,p{margin:.4rem 0}h1{font-size:clamp(1.65rem,4.1vw,2.55rem);line-height:1.2;letter-spacing:-.05em}h2{font-size:1.35rem;letter-spacing:-.035em}
header p{color:#d9e4fc}header strong{color:#97f6d1}
small{display:block;color:#475f7c;font-size:.9rem}
button,select{color:inherit;font:inherit;border:1px solid #94a9c2;background:white;padding:.65rem;border-radius:8px;cursor:pointer;max-width:100%}
select{display:block;width:100%;font-size:1rem;margin-top:.25rem}
button{font-weight:700;background:#a6f5d4;color:#103833;padding:.82rem 1.25rem;border:0}
button:hover{background:#defbee}
:is(select,button):focus-visible{outline:3px solid #557cff;outline-offset:3px}
label{font-weight:650;font-size:.9rem}
.grid{display:grid;grid-template-columns:1fr 1.3fr 1.3fr;gap:1rem;margin:1.1rem 0}
.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.8rem;margin:1rem 0}
article{padding:1rem;background:#f2f5fb;border-radius:11px;border:1px solid transparent}
article.hit{background:#e0f7ee;color:var(--sea);border-color:#87d1bc}
article b{display:block;font-size:1.5rem;margin:.4rem 0}
article strong{display:block;font-size:1rem}
article span{font-size:.88rem}
code{font-family:ui-monospace,monospace;overflow-wrap:anywhere}
pre{background:#f1f5fb;border-radius:10px;font-size:.94rem;padding:1rem;white-space:pre-wrap;word-break:break-all}
#outcome{font-weight:700;color:var(--blue)}
#scope{padding:.8rem 0}
.metrics{padding:.8rem 0;border-block:1px solid var(--line);margin:.85rem 0}
.metrics b{display:block;font-size:1.36rem;color:var(--blue)}
.row label{min-width:14rem;max-width:100%}
footer{color:#465970;font-size:.92rem;padding:0 .7rem}
#lanes article{margin:.75rem 0}#lanes svg{display:block;width:100%;margin:.6rem 0}.pick{display:grid;grid-template-columns:1fr 1fr;gap:.85rem;margin-block:.85rem}.pick label{min-width:0}
#export{margin:1rem 0}summary{cursor:pointer;font-weight:700}
@media(max-width:680px){.pick{grid-template-columns:1fr}.grid,.cards{grid-template-columns:1fr;gap:.6rem}.row label{width:100%;min-width:0}article b{margin:.16rem 0}.hero{align-items:start}main{padding-top:1rem}nav{gap:.1rem}pre{font-size:.86rem}}
</style>
</head>
<body>
<main>
<nav aria-label="실습 정보"><b>OfferWatch</b><span>에이전트 실습 · 오프라인</span></nav>
<header>
<h1>상품가는 그대로, 배송비는 무료.<br>지금 알려야 할까요?</h1>
<div class="hero"><p>가상 매장에서 <strong>9만 원</strong> 조건이 맞는 순간을 확인하세요.<br>아래에서 실제 실행 기록을 보거나 스킬을 직접 실행할 수 있습니다.</p>
<button id="download" type="button">스킬 ZIP 받기 ↓</button></div>
<p id="save" role="status">Linux · Python 3.10 이상 · 외부 패키지 없음</p>
</header>
<section>
<h2>1. 내 에이전트에서 시험하기</h2>
<div class="row"><label>실행 환경<select id="host"><option value="direct">터미널에서 먼저 확인</option><option>OpenClaw</option><option>Hermes</option><option>Codex</option></select></label></div>
<div id="scope" role="status"></div>
<small>압축을 풀고 offerwatch 폴더에서 아래 명령을 실행합니다. 실제 감시 등록과 외부 발송은 없습니다.</small>
<pre><code>python3 -I -B scripts/watch.py demo</code></pre>
<p>성공하면 <code>above_limit → candidate → repeat → stopped</code> 순서와 총액 90000, 발송 0건이 표시됩니다. 폴더 안의 <code>references/inputs.md</code>에 가상 등록 실습이 있습니다.</p>
</section>
<section id="recovery">
<h2>2. 수신 과정에서 응답이 사라지면?</h2>
<p>같은 상품을 8개 가상 데스크톱에서 확인했습니다. 아래에서 비교할 방법과 장애를 선택하세요. 가격 정보의 형식 또는 수신 방법 중 하나만 바뀝니다.</p>
<div class="pick"><label>두 방식 비교<select id="comparison"></select></label><label>16개 행사 중 한 건<select id="event"></select></label></div>
<div role="status">
<p id="detail"></p>
<div id="lanes"></div>
<small>왼쪽은 실험 시작, 오른쪽은 4초입니다. 회색 위의 옅은 초록은 알림 허용 시간, 진한 막대는 실제 가격이 보인 구간입니다. 판독하지 못한 표본은 주황색 점으로 남겼습니다.</small>
<div class="metrics"><span>주 비교군 A<b id="scoreA"></b></span><span>주 비교군 B<b id="scoreB"></b></span><span>B − A 차이<b id="difference"></b></span></div>
<p id="explain"></p>
</div>
<small>재시도 시점까지 조건이 유지되거나 새로 맞은 12건을 비교했습니다. 철회, 가격 상승, 만료, 계속 한도 초과는 따로 보세요. 차이는 미확정 결과에 따른 범위이며 통계적 신뢰구간은 아닙니다.</small>
<button id="export" type="button">비교한 12쌍의 관측 기록 받기</button>
<details><summary>수신기를 직접 재시작해 보기</summary>
<pre><code>python3 -I -B scripts/watch.py recovery-demo</code></pre>
<p>각 단계마다 새 프로세스에서 실행합니다. 처음에 1건, 다시 읽으면 0건을 추가합니다. 수신 확인은 저장된 기록을 확인할 뿐, 사람이 보았다는 뜻은 아닙니다.</p>
</details>
</section>
<section>
<h2>3. 어떤 조건에서 후보가 생겼을까요?</h2>
<p>쿠폰 할인은 10,000원입니다. 무료 배송 기준은 100,000원이고, 기준을 못 채우면 15,000원이 붙습니다.</p>
<div class="grid">
<label>공개 상품가<select id="amount"></select></label>
<label>두 번째 무료 배송 판정<select id="rule"><option value="change">쿠폰 적용 전 금액으로 변경</option><option value="same">쿠폰 적용 후 금액 유지</option></select></label>
<label>사용자 요청<select id="arm"><option value="tight">할인된 상품가까지</option><option value="below">그보다 1원 낮게</option><option value="wide">배송비까지 허용</option><option value="stop">두 번째 확인 직전에 중지</option></select></label>
</div>
<div role="status">
<div id="outcome"></div>
<div id="steps" class="cards"></div>
<p id="why"></p>
</div>
<small id="summary"></small>
</section>
<section>
<h2>4. 매초 에이전트가 개입해야 할까요?</h2>
<p>같은 가상 견적을 읽다가 마지막 확인 직전에 무료 배송으로 바꿨습니다. 결과가 같을 때 프로세스 호출과 출력이 얼마나 줄어드는지 비교해 보세요.</p>
<div class="row"><label>처음 조건이 맞는 순서<select id="round"><option value="1">첫 번째</option><option value="10">열 번째</option><option value="100" selected>백 번째</option></select></label></div>
<div role="status">
<div class="metrics"><span>명령 실행 횟수<b id="calls"></b></span><span>표준 출력 바이트<b id="volume"></b></span><span>후보 건수<b>각 1건</b></span></div>
<p id="cost"></p>
</div>
<small>실제 100회 비교와 가상 시계 재생을 구분했습니다. 두 방식 모두 로컬 파일을 계속 읽습니다. 기존에 로컬 조건 판정을 사용하면 모델을 호출할 필요가 없습니다.</small>
</section>
<footer>WooCommerce 격리 실험과 합성 입력만 사용했습니다. 별도 도구가 판매자 가격과 개인 견적 파일을 갱신해야 합니다. 이 페이지에는 고객 자료를 넣거나 감시를 예약하는 기능이 없습니다.</footer>
</main>
<script>
"use strict";
const trial=__TRIAL__;
const el=id=>document.getElementById(id);
const money=n=>n.toLocaleString("ko-KR")+"원";
const advice={
  direct:"ZIP에서 추출한 폴더만 있으면 됩니다. 목록에 표시돼도 실행 파일이 없을 수 있으니 데모 결과까지 확인하세요.",
  OpenClaw:"시험 작업 공간의 skills/offerwatch 폴더에 둡니다. /skill offerwatch demo 로 지정할 수 있습니다. 이번 실험에서는 테스트 코드가 실행 도구를 직접 호출했습니다.",
  Hermes:"시험 프로필의 skills/offerwatch 폴더에 둡니다. skills_list와 skill_view로 확인한 뒤 데모를 실행하세요. 짧은 목록에서는 설명이 잘릴 수 있습니다.",
  Codex:"시험 저장소의 .agents/skills/offerwatch 폴더에 둡니다. $offerwatch로 지정할 수 있습니다. 이번에는 앱 서버가 목록에 넣는지 확인한 뒤 별도로 직접 실행했습니다."
};
const status={above_limit:"한도 초과",candidate:"새 후보 1건",repeat:"이미 기록됨",stopped:"감시 중지"};
function host(){el("scope").textContent=advice[el("host").value]}
function draw(){
  const key=el("arm").value;
  const amount=Number(el("amount").value);
  const row=trial.rows.find(r=>r.amount===amount&&r.changed===(el("rule").value==="change"));
  const max=amount-10000+({wide:15000,below:-1,tight:0,stop:0})[key];
  const checks=row.checks[key];
  const index=checks.indexOf("candidate");
  el("outcome").textContent="한도 "+money(max)+" · "+(index<0?"후보 없음":(index+1)+"번째에 한 번 기록");
  el("steps").replaceChildren();
  checks.forEach((s,i)=>{
    const card=document.createElement("article"),j=Math.min(1,i);
    if(s==="candidate")card.className="hit";
    const pieces=[["span",["첫 견적","다음 견적","다시 확인"][i]],["b",s==="stopped"?"확인 중지":money(row.totals[j])],["span",s==="stopped"?"견적 사용 안 함":"배송비 "+money(row.fees[j])],["strong",status[s]],["code",s]];
    pieces.forEach(([tag,text])=>{const child=document.createElement(tag);child.textContent=text;card.append(child)});
    el("steps").append(card);
  });
  el("why").textContent=(key==="stop"?"두 번째 확인 전에 동의를 철회했습니다. 이후에는 새 후보를 만들지 않습니다.":index===1?"쿠폰을 적용하기 전 금액이 무료 배송 기준을 채웠습니다. 공개 가격만 확인하면 이번 변화를 놓칩니다.":index===0?"첫 견적이 이미 한도 안에 있습니다. 다시 확인해도 한 번만 기록합니다.":"두 번째 실결제액도 한도를 "+money(row.totals[1]-max)+" 초과했습니다.");
}
function windowSize(){
  const r=trial.windows.find(r=>r.steps===Number(el("round").value));
  el("calls").textContent=r.steps+"회 → 1회";
  el("volume").textContent=r.separate_bytes.toLocaleString("ko-KR")+" → "+r.window_bytes;
  el("cost").textContent=r.steps===100?"실시간 시험에서 99초 뒤 배송비를 바꾸자 감시 명령 한 번으로 같은 9만 원 후보를 기록했습니다. 변경 후 "+trial.bound+"ms 안에 출력을 확인했습니다.":"가상 시계로 재생한 결과입니다. 첫 조회에서 조건을 충족하면 실행 횟수를 줄일 여지가 없습니다.";
}
for(const amount of [...new Set(trial.rows.map(r=>r.amount))])el("amount").add(new Option(money(amount),String(amount)));
el("amount").value="100000";
const c=trial.counts;
el("summary").textContent="판매 상품 100개 · 가격과 배송 조건 12종 · 가상 등록 "+c.watches+"건 · 확인 "+c.checks+"회. 적격 "+c.eligible+"건 중 "+c.new_on_second+"건은 두 번째 견적에서 처음 조건을 충족했습니다. 실제 알림 전달은 측정하지 않았습니다.";
el("host").onchange=host;
for(const x of ["amount","rule","arm"])el(x).onchange=draw;
el("round").onchange=windowSize;
el("download").onclick=()=>{
  const data=Uint8Array.from(atob(trial.zip),ch=>ch.charCodeAt(0));
  const url=URL.createObjectURL(new Blob([data],{type:"application/zip"}));
  const a=document.createElement("a");a.href=url;a.download="OfferWatch-Agent.zip";document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),10000);
  el("save").textContent="OfferWatch-Agent.zip 다운로드를 요청했습니다. 실행 전에 파일 네 개를 확인하세요.";
};
const rx=trial.receiver;
const methods={once:"즉시 처리 완료",journal:"첫 결과 보관",replay:"조건 재확인",guarded:"재확인과 중복 방지"};
const effects={clean:"정상 실행",pipe:"첫 출력 단절",transfer:"수신함 저장 전 중단",ack:"저장 뒤 수신 확인 유실",higher:"배송비 상승",later:"두 번째에 무료 배송",stop:"첫 확인 후 동의 철회",expire:"재시도 전에 기한 경과",high:"계속 한도 초과"};
const outcomes={unknown:"판독 미확정",hit:"한 번 표시",duplicate:"중복 표시",miss:"표시 없음",quiet:"정상 무표시",late:"유효 시간 이후 표시",incorrect:"금액 오류",unauthorized:"철회 뒤 표시",ambiguous:"시점 미확정",early:"시작 전 표시"};
function method(k){return methods[k.split("_")[0]]+" · "+(k.endsWith("_data")?"JSON-LD 추가":"일반 HTML")}
for(const [i,p] of rx.pairs.entries()){
 const name=p.b===p.a+"_data"?methods[p.a]+"에서 JSON-LD 추가":methods[p.a.split("_")[0]]+" → 중복 방지 포함 ("+(p.a.endsWith("_data")?"JSON-LD":"HTML")+")";
 el("comparison").add(new Option(name,String(i)));
}
for(const r of rx.runs)el("event").add(new Option(r.n+" · "+effects[r.case],String(r.n-1)));
el("comparison").value="4";
el("event").value="1";
function timeline(r,k,arm){
 const s=r.screens[k],box=document.createElement("article");
 box.dataset.lane=k;
 const text=(tag,t)=>{const v=document.createElement(tag);v.textContent=t;box.append(v)};
 text("strong",arm+"  "+method(k)+" · "+outcomes[s.status]);
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
 svg.setAttribute("viewBox","0 0 800 28");svg.setAttribute("aria-hidden","true");
 const segment=(left,right,color,y,h)=>{
  const rect=document.createElementNS(svg.namespaceURI,"rect");
  for(const [attr,v] of Object.entries({x:left/5,y,width:Math.max(1,(right-left)/5),height:h,rx:2,fill:color}))rect.setAttribute(attr,String(v));
  svg.append(rect);
 };
 const stop=r.stops[k]??r.end;
 segment(0,4000,"#d4deeb",3,22);
 if(r.case!=="high")segment(r.open,stop,"#9fe4ca",3,22);
 for(const x of s.spans)segment(x.by,x.last,x.by>=stop||s.spans.length>1?"#b13b25":"#005e55",3,22);
 let j=0;
 for(const [i,t] of s.log.ticks.entries()){
  if(s.log.states[j+1]?.[0]===i)j++;
  if(s.log.states[j][1]==="unknown")segment(t,t+18,"#ad5200",0,28)
 }
 box.append(svg);
 const times=s.spans.map(x=>x.by+"–"+x.last+"ms").join(", ");
 text("span",s.calls.join(" → ")+" · "+(times||"표시 표본 없음"));
 el("lanes").append(box);
}
function recovery(){
 const r=rx.runs[Number(el("event").value)],p=rx.pairs[Number(el("comparison").value)];
 el("detail").textContent=(r.primary?"주 비교군":"추가 시험")+" · "+r.totals.map(money).join(" → ")+(r.case==="expire"?" · 2초에 유효기간 종료":"");
 el("lanes").replaceChildren();
 timeline(r,p.a,"A");timeline(r,p.b,"B");
 for(const arm of ["A","B"]){
  const s=rx.totals[p[arm.toLowerCase()]];
  el("score"+arm).textContent=s.success+" / "+s.primary+"건";
 }
 const [lo,hi]=p.bounds;
 el("difference").textContent=(lo===hi?String(lo):lo+" ~ "+hi)+"%p";
 const u=p.pairs.unresolved||0;
 el("explain").textContent="양쪽 성공 "+(p.pairs.both||0)+"쌍 · A만 성공 "+(p.pairs.A_only||0)+"쌍 · B만 성공 "+(p.pairs.B_only||0)+"쌍 · 양쪽 실패 "+(p.pairs.neither||0)+"쌍 · 미확정 "+u+"쌍";
}
el("export").onclick=()=>{
 const p=rx.pairs[Number(el("comparison").value)],plan=[],observations=[];
 for(const r of rx.runs.filter(r=>r.primary)){
  const row={id:"P"+r.n,eligible:true,start:r.open,end:4000,revoked:null};
  plan.push(row);
  for(const [arm,k] of [["A",p.a],["B",p.b]]){
   const log=r.screens[k].log;let j=0;
   const samples=log.ticks.map((t,i)=>{if(log.states[j+1]?.[0]===i)j++;return [t,log.states[j][1]]});
   observations.push({...row,arm,samples});
  }
 }
 const url=URL.createObjectURL(new Blob([JSON.stringify({plan,observations,max_gap:100})],{type:"application/json"}));
 const a=document.createElement("a");a.href=url;a.download=p.a+"-"+p.b+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),10000)
};
el("comparison").onchange=recovery;el("event").onchange=recovery;recovery();
host();draw();windowSize();
</script>
</body>
</html>
