<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>저장한 가격이 보였을까 · OfferWatch 실험실</title>
<style>
*{box-sizing:border-box}
:root{--ink:#142942;--slate:#4b6075;--sea:#006454;--sand:#f5f4ee;--rule:#d3ddd9;--alert:#ac3e18;--light:#d6f2e8}
body{margin:0;background:var(--sand);color:var(--ink);font:16px/1.62 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main,header>div{width:min(990px,92%);margin:auto}
header{background:#102c38;color:white;padding:2.3rem 0 3.3rem;border-top:6px solid #36cb99}
header small{color:#8aebc9;letter-spacing:.1em;font-weight:bold}
h1,h2,h3,p{margin:.5rem 0}h1{font-size:clamp(1.75rem,5vw,2.65rem);letter-spacing:-.06em;line-height:1.3}h2{font-size:1.37rem;letter-spacing:-.04em}
header p{max-width:45rem;color:#e5f5f3}
main{margin-top:-1.6rem;margin-bottom:3rem}
section{border:1px solid var(--rule);background:white;padding:clamp(.95rem,3vw,1.8rem);border-radius:16px;margin-bottom:1rem}
small,.dim{color:var(--slate);font-size:.92rem}
label{display:block;font-weight:bold;margin-top:.8rem}
select,button,input{font:inherit;max-width:100%;margin-top:.28rem}select,button{border-radius:8px;border:1px solid #91aaa4;padding:.55rem .6rem;color:inherit;background:white}
button{cursor:pointer;background:var(--sea);color:white;border:0;padding:.67rem .95rem;font-weight:bold}
select,input{display:block;width:100%;accent-color:var(--sea)}:focus-visible{outline:3px solid #df8f14;outline-offset:3px}
.grid{display:grid;grid-template-columns:1.45fr 1fr;gap:1rem}
#summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.55rem;margin:1rem 0}
article{padding:.85rem;background:#f2f6f7;border-radius:9px}
article:last-child{background:#def4eb}
article strong{display:block;font-size:1.65rem;color:var(--sea)}
article h3{font-size:1rem}
article small{display:block}
#lanes>div{display:grid;grid-template-columns:9.7rem minmax(0,1fr) 7.4rem;align-items:center;border-top:1px solid var(--rule);gap:.8rem;padding:.9rem 0}
#lanes small{display:block;font-size:.8rem}
#lanes svg{width:100%;height:48px;display:block}
#lanes strong{font-size:1.03rem}
.ok{color:var(--sea)}.bad{color:var(--alert)}
#explain,#cost,#pair{background:#f1f5fa;border-left:4px solid #4b72ab;padding:.85rem;margin-top:1rem}
legend{padding:0 .5rem}
output{color:var(--sea);font-size:1.15rem}
code{background:var(--sand);padding:.12rem .4rem}a{color:#105988}
@media(max-width:750px){.grid{grid-template-columns:1fr;gap:0}#summary{grid-template-columns:repeat(2,minmax(0,1fr))}#lanes>div{grid-template-columns:1fr auto;gap:.3rem}#lanes svg{grid-row:2;grid-column:1/-1}article{padding:.62rem}article strong{font-size:1.25rem}}
</style>
</head>
<body>
<header><div>
<small>OFFERWATCH　 /　 수신 이후</small>
<h1>저장한 가격이 화면에도 보였을까?</h1>
<p>배송비 포함 9만 원 이하일 때 딱 한 번 알려 달라는 요청입니다. 임시 매장의 같은 행사 16건을 가상 화면 8개에서 관찰했습니다. 재시작 직전과 직후의 기록을 직접 비교해 보세요.</p>
</div></header>
<main>
<section>
<h2>어느 순간에 끊겼나요?</h2>
<div class="grid">
<label>중단 시점 또는 대조 조건<select id="event"></select></label>
<label>판매자 페이지<select id="format"><option value="">일반 HTML</option><option value="_data">같은 HTML + JSON-LD</option></select></label>
</div>
<p id="explain" aria-live="polite"></p>
<p class="dim">각 줄은 5초입니다. 점선은 표시 요청, 굵은 막대는 정확한 가격이 관측된 구간, 회색 바탕은 유효 기간 밖입니다. 화면 사이의 빈틈은 추정하지 않습니다.</p>
<div id="lanes"></div>
<small>막대는 처음과 마지막 관측을 잇습니다. 표본 사이의 실제 출현·소멸 시점과 사람이 읽었는지는 알 수 없습니다. 오른쪽 숫자는 표시가 처음 관측된 순간입니다.</small>
</section>
<section>
<h2>다시 열었을 때도 유효한 12건</h2>
<p id="markup"></p>
<div id="summary"></div>
<p class="dim">큰 숫자는 정확히 한 번 제때 표시한 건수입니다. 나머지 4건은 배송비 상승, 철회, 행사 종료와 처음부터 상한 초과입니다. 변경 후 오표시는 이 대조 조건까지 포함합니다.</p>
<label>한 요소만 바꿔 대조하기<select id="compare"></select></label>
<p id="pair" aria-live="polite"></p>
<button id="save" type="button">12쌍의 관측 기록 받기</button>
<p class="dim">오프라인 JSON · 실습판의 <code>pilot.display_cli</code>로 원본 표본을 채점할 수 있습니다.</p>
</section>
<section>
<h2>결과를 모르는 시도는 다시 해야 할까요?</h2>
<p>요청 직전과 응답 직후가 구분되지 않는 100건을 가정합니다. 재시도하면 직전 중단은 복구되고 직후 중단은 중복됩니다. 보류하면 직전 중단만 놓칩니다. 두 번째 시도 때도 가격과 동의가 유효한 경우입니다.</p>
<div class="grid">
<label>실제로 요청 직전이었던 비율　<output id="pv" for="before"></output><input id="before" type="range" min="0" max="100" value="50"></label>
<label>누락 대비 중복 비용　<output id="cv" for="weight"></output><input id="weight" type="range" min="0" max="10" value="1" step=".25"></label>
</div>
<p id="cost" aria-live="polite"></p>
<small>가정에 따른 비용 예시입니다. 실제 발생 빈도와 사용자 선호는 별도 측정이 필요합니다. 한 번만 허용한 요청을 이 계산으로 변경할 수 없습니다.</small>
</section>
<section><h2>수신과 표시를 분리해 실습하기</h2>
<p><a href="agent.ko.html">스킬 ZIP 받기</a> 후 압축을 풀고 Linux의 offerwatch 폴더에서 <code>python3 -I -B scripts/watch.py resume-demo</code>를 실행하세요. 표시가 불확실하면 보류합니다. 실습 중 외부 발송은 없습니다.</p>
<p class="dim">실제 고객의 도달률을 계산할 수 없는 장애 중심 실험입니다. 두 페이지의 종료 시각은 동일하며 전용 판독기로 읽었습니다. 브라우저·기기별 자동 재개 여부는 별도로 확인해야 합니다.</p></section>
<noscript>로컬 JavaScript를 켜면 합성 관측 기록을 볼 수 있습니다.</noscript>
</main>
<script>
"use strict";
const data=__RESUME__;
const $=id=>document.getElementById(id);
const methods={once:"신규 저장 때만",cached:"저장 금액 재사용",late:"재검사 후 재시도",claim:"재검사 후 한 번"};
const examples={
  clean:["정상 완료","표시 요청 뒤 결과를 저장할 시간이 충분했습니다."],
  stored:["저장 뒤 종료","수신함은 저장을 마쳤지만 아직 표시를 요청하지 못했습니다."],
  sleep:["표시 대기","첫 실행 때 표시 프로그램이 준비되지 않았습니다. 재시작 때 표시할 수 있습니다."],
  reserved:["요청 직전 종료","표시를 준비한 직후, 운영체제에 요청하기 전에 종료했습니다. 한 번만 허용하면 이 경우를 놓칩니다."],
  unknown:["응답 직후 종료","운영체제가 표시 요청을 받아들였지만 그 결과를 기록하기 전에 프로그램이 종료됐습니다. 재시도한 두 줄에는 막대가 두 개 보입니다."],
  done:["완료 기록 뒤 종료","표시 결과를 기록할 수 있는 방식은 제출 완료까지 마치고 종료했습니다."],
  higher:["배송비 상승","저장 뒤 배송비가 15,000원 올랐습니다. 처음 금액을 그대로 쓰면 상한을 넘은 뒤에도 9만 원으로 표시합니다."],
  stop:["동의 철회","표시를 기다리다 사용자가 철회했습니다. 허용 시간이 남아 있었지만 다시 표시할 수 없습니다."],
  expire:["2초 만료","2초에 판매자가 정한 기한이 끝났습니다. 결제액이 같아도 표시할 수 없습니다."],
  high:["처음부터 초과","첫 견적부터 배송비가 붙어 상한을 넘었습니다. 조용히 있는 것이 맞습니다."]
};
const grades={miss:"미표시",hit:"한 번 표시",duplicate:"두 번 표시",late:"변경 후 표시",quiet:"표시 없음",unknown:"판정 보류"};
const num=n=>n.toLocaleString("ko-KR");
const label=k=>methods[k.split("_")[0]]+(k.includes("_")?" + JSON-LD":" · HTML");
data.rows.forEach((r,i)=>$("event").add(new Option(String(i+1).padStart(2,"0")+"　"+examples[r.case][0],i)));
data.pairs.forEach((p,i)=>$("compare").add(new Option("A  "+label(p.a)+"  →  B  "+label(p.b),i)));
function svgNode(name,attrs){
  const node=document.createElementNS("http://www.w3.org/2000/svg",name);
  for(const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
  return node;
}
function draw(row,k,screen){
  const svg=svgNode("svg",{viewBox:"0 0 5000 48",preserveAspectRatio:"none","aria-hidden":"true"});
  const rect=(x,y,width,height,fill)=>svg.append(svgNode("rect",{x,y,width,height,fill}));
  rect(0,0,5000,48,"#e1e6ea");
  const a=row.cart[0].time, b=row.stop[k]??row.cutoff;
  if (row.case!=="high") rect(a,0,b-a,48,"#e6f6ef");
  for(let t=1000;t<5000;t+=1000) rect(t,0,9,48,"#bbc9d1");
  for(const span of screen.score.brackets)rect(span.by,14,span.last-span.by,20,span.by>=b?"#bb4016":"#007963");
  for (const c of row.calls) if("requested" in c[k]) {
    const x=c[k].requested;
    svg.append(svgNode("line",{x1:x,x2:x,y1:0,y2:48,stroke:"#192c4c","stroke-width":20,"stroke-dasharray":"4 3"}));
  }
  for(const [i,s] of screen.samples.states) if(s==="unknown") rect(screen.samples.ticks[i]-13,0,26,48,"#bf6500");
  return svg;
}
function view(){
  const r=data.rows[+$("event").value], suffix=$("format").value;
  $("explain").textContent=examples[r.case][1]+"　실결제액 "+r.cart.map(c=>num(c.total)+"원").join(" → ");
  $("lanes").replaceChildren();
  $("summary").replaceChildren();
  $("markup").textContent=suffix?"같은 HTML에 가격과 종료 시각을 담은 JSON-LD를 더했습니다.":"일반 HTML에 종료 시각을 초 단위 UTC로 적었습니다.";
  for (const [name,title] of Object.entries(methods)) {
    const k=name+suffix, score=r.screens[k].score, t=data.summary[k];
    const lane=document.createElement("div");
    lane.dataset.key=k;
    const left=document.createElement("div"), right=document.createElement("div");
    const end=r.stop[k]??r.cutoff;
    left.textContent=title;
    const info=document.createElement("small");
    info.textContent=(r.case==="high"?"미등록":"저장 1건")+" · 요청 "+r.calls.filter(c=>"requested" in c[k]).length+"회";
    left.append(info);
    const strong=document.createElement("strong");
    strong.textContent=score.coverage?grades[score.outcome]:"판정 보류";
    if(!score.coverage||score.flags.length) strong.className="bad";
    else if(score.outcome==="hit") strong.className="ok";
    const timing=document.createElement("small");
    timing.textContent=score.brackets.map(s=>s.by+"ms").join(" · ")||"—";
    right.append(strong,timing);
    if(!score.coverage) {
      const unknown=document.createElement("small");
      unknown.textContent="주황색은 판독 불가";
      right.append(unknown);
    }
    const graph=draw(r,k,r.screens[k]);
    graph.setAttribute("aria-label","허용 종료 "+end+"ms");
    lane.append(left,graph,right);
    $("lanes").append(lane);
    const card=document.createElement("article");
    card.innerHTML="<h3>"+title+"</h3><strong>"+t.success+" / "+t.primary+"</strong><small>누락 "+t.miss+" · 중복 "+t.repeated+"</small><small>불명 "+t.unknown+" · 오표시 "+t.wrong+"</small>";
    $("summary").append(card);
  }
}
function pair(){
  const p=data.pairs[+$("compare").value], n=p.pairs;
  $("pair").textContent="둘 다 성공 "+(n.both||0)+" · A만 "+(n.A_only||0)+" · B만 "+(n.B_only||0)+" · 둘 다 실패 "+(n.neither||0)+" · 불명 "+(n.unresolved||0)+".  B와 A의 성공률 차이는 "+p.bounds.join(" ~ ")+"%p입니다. 판독 불가를 반영한 범위이며 통계적 신뢰구간은 아닙니다.";
}
function study(){
  const p=data.pairs[+$("compare").value], plan=[], observations=[];
  data.rows.forEach((r,i)=>{
    if(!data.primary.includes(r.case))return;
    const m={id:"P"+(i+1),eligible:true,start:r.cart[0].time,end:5000,revoked:null};
    plan.push(m);
    for(const [arm,k] of [["A",p.a],["B",p.b]]){
      const raw=r.screens[k].samples, changes=new Map(raw.states);
      let state;
      const samples=raw.ticks.map((t,j)=>[t,state=changes.get(j)??state]);
      observations.push({...m,arm,samples});
    }
  });
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([JSON.stringify({plan,observations,max_gap:100})],{type:"application/json"}));
  link.download=p.a+"-"+p.b+".json";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
}
function cost(){
  const n=+$("before").value, w=+$("weight").value, retry=(100-n)*w;
  $("pv").textContent=n+"%";
  $("cv").textContent=w+"배";
  $("cost").textContent="재시도하면 "+(100-n)+"건 중복으로 비용 "+retry+", 보류하면 "+n+"건 누락으로 비용 "+n+"입니다. "+(retry===n?"가정한 비용이 같습니다.":(retry<n?"재시도":"보류")+" 비용이 더 낮습니다.");
}
$("event").value="3";
$("compare").value="6";
$("event").onchange=view;
$("format").onchange=view;
$("compare").onchange=pair;
$("save").onclick=study;
$("before").oninput=$("weight").oninput=cost;
view();pair();cost();
</script>
</body>
</html>
