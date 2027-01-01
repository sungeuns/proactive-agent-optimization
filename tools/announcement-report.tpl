<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>할인 예고가 알림으로 이어졌을까 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f3f6f3;color:#122f3b;font:16px/1.6 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{width:min(94%,1020px);margin:24px auto}
header,section{padding:clamp(16px,3.5vw,36px);border:1px solid #d8e2df;border-radius:20px;background:white;margin-bottom:16px}
header{background:#143742;color:#f7fffc;background-image:radial-gradient(ellipse at top right,#205957,transparent 62%)}
h1,h2,h3,p{margin:0 0 12px}h1{font-size:clamp(26px,4vw,42px);letter-spacing:-.04em;line-height:1.28;max-width:17em;margin:12px 0 16px}
h2{font-size:1.4rem;line-height:1.35}p{max-width:72ch}h3{font-size:1rem;margin:18px 0 6px}
header small{font-weight:700;letter-spacing:.08em;color:#a1efd1}
header p{color:#e4f6ee}
.grid,.stats{display:grid;gap:14px;grid-template-columns:repeat(2,minmax(0,1fr))}
.stats{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:18px 0}
.stats div{padding:14px;background:#edf6f2;border-radius:12px;color:#335453;font-size:.93rem}
.stats strong{display:block;color:#064b42;font-size:1.4rem}
label{display:block;font-weight:bold}
select,button{display:block;max-width:100%;padding:11px;margin-top:5px;border-radius:9px;font:inherit;color:inherit;border:1px solid #8fa7a6;background:#fcfefc}
select{width:100%}button{background:#066557;border-color:#066557;color:white;cursor:pointer;font-weight:bold}
:focus-visible{outline:3px solid #ce6e18;outline-offset:3px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;max-height:220px;overflow:auto;font:15px/1.6 ui-monospace,monospace;background:#f2f5f6;padding:16px;border-radius:10px;margin:8px 0}
#reason{border-left:4px solid #d09554;padding:4px 0 4px 12px;margin-top:12px}
table{border-collapse:collapse;width:100%;font-size:.95rem;text-align:right}
th,td{border-bottom:1px solid #dce6e2;padding:10px 5px}
th:first-child{text-align:left}tbody th{font-weight:500}tr.focus{background:#e1f3ed;color:#064b42}
th:last-child,td:last-child{padding-right:10px}
aside{font-size:.91rem;color:#426067;margin-top:14px}
@media(max-width:630px){.grid,.stats{grid-template-columns:1fr}.stats div{display:flex;justify-content:space-between;align-items:center;gap:4px}.stats strong{font-size:1rem}table{font-size:.82rem;table-layout:fixed}th,td{padding:8px 2px}th:first-child{width:35%}th:last-child,td:last-child{padding-right:2px}}
</style>
</head>
<body>
<main>
<header>
<small>OFFERWATCH　/　격리 실험 14회</small>
<h1>할인 예고가 알림으로 이어졌을까?</h1>
<p>가상 매장의 4초짜리 행사에서 OpenClaw가 읽은 문장과 실제 장바구니 조회, 가상 화면에 표시된 시각을 나란히 확인하세요. 한 번의 관심 등록에 최대 두 번 조회했습니다.</p>
</header>
<section>
<h2>01　에이전트가 읽은 문장</h2>
<div class="grid">
<label>행사 선택<select id="case"></select></label>
<label>공지와 판독 방식<select id="lane"></select></label>
</div>
<div aria-live="polite">
<p id="reason"></p>
<div class="stats">
<div>화면 판정<strong id="status"></strong></div>
<div>실제 할인 구간 · ms<strong id="window"></strong></div>
<div>장바구니 확인 · ms<strong id="cart"></strong></div>
</div>
<p id="display"></p>
<h3 id="head"></h3>
</div>
<pre id="excerpt" tabindex="0" aria-labelledby="head"></pre>
<aside>시각은 실험 기준점부터의 밀리초입니다. 본문 속 UTC는 상품 코드이고 Z로 끝나는 시각은 협정 세계시입니다. 서버가 먼저 알려 주는 경로는 껐습니다.</aside>
</section>
<section>
<h2>02　같은 행사에서 비교하기</h2>
<label>비교할 행사<select id="group"><option value="eligible">전체 적격 12건</option><option value="aligned">예고와 일치 10건</option><option value="changed">예고와 불일치 2건</option><option value="controls">배송비 초과와 철회 2건</option></select></label>
<table>
<thead><tr><th scope="col">방식</th><th id="first" scope="col">제때</th><th id="strict" scope="col">엄격</th><th scope="col">미상</th><th scope="col">조회</th></tr></thead>
<tbody id="rows"></tbody>
</table>
<aside id="legend"></aside>
<p id="finding"></p>
</section>
<section>
<h2>03　본문을 더 길게 받으면 될까?</h2>
<p>별도 문서 실험에서 한국 시각까지 읽는 같은 판독기를 사용했습니다. 잘린 문서는 보류합니다. 짧은 공지는 옵션을 하나로 좁히고 ISO 시각을 본문에 적었습니다.</p>
<label>OpenClaw 출력 한도<select id="budget"><option value="0">4,096자</option><option value="1">20,000자</option></select></label>
<div class="stats" aria-live="polite">
<div>일반 본문<strong id="full"></strong></div><div>짧은 HTML<strong id="html"></strong></div><div>짧은 Markdown<strong id="markdown"></strong></div>
</div>
<p id="size"></p>
<aside>모두 합성 문서입니다. 승인할 수 없었던 8개는 짧은 공지를 만들지 않았습니다. 보조 영역이 사라지면 상충하는 일정도 가려질 수 있습니다. 공개 전 원본에서 상품과 일정이 하나인지 확인하세요.</aside>
</section>
<section>
<h2>한 상품으로 연습하기</h2>
<p>가상 상품 OW-M1의 시작 시각만 담은 HTML과 Markdown 두 파일을 만듭니다. 실험에서 사용한 UTC 상품과 별개인 연습 자료입니다. ZIP은 이 페이지 안에 들어 있고 외부로 전송하지 않습니다.</p>
<button type="button" id="zip">예시 공지 2개 저장하기 · ZIP</button>
<aside>할인 예고는 다음 확인 시각을 정할 때만 사용하세요. 실제 매장과 사용자의 기기에서는 수신을 검증하지 않았습니다.</aside>
</section>
</main>
<script>
"use strict";
const data=__ANNOUNCEMENTS__;
const el=id=>document.getElementById(id), put=(id,t)=>el(id).textContent=t, fmt=n=>n.toLocaleString("ko-KR");
const labels=["한국어 본문","본문 + JSON-LD","본문 + time","한국 시각 판독","본문 UTC 표기","앞쪽 ISO 표기","짧은 HTML","짧은 Markdown"];
const names={simple:"한 상품",paired:"다른 옵션 먼저",boxed:"보조 영역",front:"후기 앞",buried:"후기 뒤",late:"늦게 시작",early:"일찍 시작",shipping:"배송비 초과",revoked:"관심 철회"};
data.cases.forEach((r,i)=>el("case").add(new Option((i+1)+". "+names[r.case==="aligned"?r.layout:r.case]+" · "+r.start+"초",String(i+1))));
const keys="abcdefgh";
labels.forEach((s,i)=>el("lane").add(new Option(s,keys[i])));
el("case").value="6"; el("lane").value="g";
function compare(){
 const group=el("group").value, controls=group==="controls";
 const list=data.cases.filter(r=>group==="aligned"?r.case==="aligned":group==="changed"?["late","early"].includes(r.case):["shipping","revoked"].includes(r.case)===controls);
 put("first",controls?"무표시":"제때");put("strict",controls?"오표시":"엄격");
 el("rows").replaceChildren();
 labels.forEach((label,i)=>{
  const tr=el("rows").insertRow(),jobs=list.map(r=>r.jobs[i]);
  const head=document.createElement("th");head.scope="row";head.textContent=label;tr.append(head);
  if(keys[i]===el("lane").value)tr.className="focus";
  const count=predicate=>jobs.filter(predicate).length;
  const values=[count(j=>j.outcome===(controls?"quiet":"hit")),count(j=>controls?j.time!==null:j.strict),count(j=>j.outcome==="unknown"),jobs.reduce((n,j)=>n+j.cart.length,0)];
  values.forEach((n,k)=>tr.insertCell().textContent=k<2?n+"/"+jobs.length:String(n));
 });
 put("legend",controls?"화면에서 정확한 알림이나 잘못된 알림이 한 번이라도 보이면 오표시입니다.":"제때는 종료 전 정확히 한 번 표시된 경우입니다. 엄격은 종료 이후 잔류 등 표시 문제도 없어야 합니다. 미상은 관측이 불완전한 경우로 분모에 포함했습니다. 조회는 장바구니 확인 횟수입니다.");
 put("finding",({eligible:"같은 한국어 문구 3종의 조회 일정은 모두 같았습니다. 미상 차이가 있어 작은 성공 수 차이를 태그 효과로 해석하기 어렵습니다.",aligned:"짧은 두 형식은 같은 시각에 장바구니를 확인했습니다. Markdown만의 우위는 관찰되지 않았습니다.",changed:"시작이 앞당겨지거나 늦어지면 짧은 공지 두 방식 모두 놓쳤습니다. 정정본을 확인하지 않은 결과입니다.",controls:"실제 장바구니에 배송비를 포함했고 관심 철회 이후에는 조회하지 않았습니다."})[group]);
}
function update(){
 const r=data.cases[Number(el("case").value)-1],i=keys.indexOf(el("lane").value),j=r.jobs[i];
 const fallback=j.checks[0]===2550&&j.checks[1]===8550;
 put("reason","예고 "+r.ad+"초 · 실제 시작 "+r.start+"초. "+(j.truncated?"본문이 잘려 기본 일정으로 확인했습니다.":fallback?"시각을 판독하지 못해 기본 일정으로 확인했습니다.":"예고에 맞춰 확인을 예약했습니다."));
 put("status",j.strict?"성공":j.spill?"종료 후 잔류":j.outcome==="unknown"?"미상":j.outcome==="quiet"?"무표시":"실패");
 put("window",r.start*1000+" – "+(r.start+4)*1000);
 put("cart",j.cart.join(" · ")||"없음");
 put("head",j.media+" · "+j.extractor+(j.truncated?" · 잘림":""));
 put("excerpt",j.text);el("excerpt").scrollTop=0;
 put("display","예약 "+j.checks.join(" · ")+" ms. "+(j.time===null?"표시를 관측하지 못했습니다.":"첫 관측 "+j.time+" ms, 마지막 관측 "+j.last+" ms.")+" 화면 표본 "+fmt(j.samples)+"개.");
 compare();
}
function calc(){
 const [,full,html,md]=data.budgets[Number(el("budget").value)];
 [full,html,md].forEach((v,i)=>put(["full","html","markdown"][i],v.found+" / 16건"));
 put("size","유효 문서 16개의 추출 본문을 합치면 일반 "+fmt(full.positive_bytes)+"바이트, 짧은 HTML과 Markdown은 각각 "+fmt(html.positive_bytes)+"바이트입니다. 약 "+(full.positive_bytes/html.positive_bytes).toFixed(1)+"배 차이입니다. 네트워크 사용량이나 알림률은 별도 지표입니다.");
}
el("zip").onclick=()=>{
 const bytes=Uint8Array.from(atob(data.zip),s=>s.charCodeAt(0));
 const link=document.createElement("a");link.download="OfferWatch-Notice.zip";
 link.href=URL.createObjectURL(new Blob([bytes],{type:"application/zip"}));
 link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
};
el("case").onchange=el("lane").onchange=update;el("budget").onchange=calc;el("group").onchange=compare;
update();calc();
</script>
</body>
</html>
