<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>예고 시각과 실제 할인 알림 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#eff4f2;color:#183344;font:16px/1.6 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{width:min(94%,960px);margin:32px auto}
header,section{border-radius:20px;padding:clamp(15px,3vw,32px);margin-bottom:18px;background:white;border:1px solid #d3dedb}
header{background:#132f40;color:#f8ffff}small{font-weight:bold;color:#99edd1;letter-spacing:.08em}
h1,h2,p{margin:0 0 12px}h1{margin-top:12px;font-size:clamp(25px,4.6vw,40px);line-height:1.26;letter-spacing:-.03em}
h2{font-size:1.4em}
p{max-width:69ch}strong{color:#006356}
label{display:block;font-weight:bold;margin-bottom:14px}
select{display:block;margin-top:6px;max-width:100%;width:100%;padding:12px;font:inherit;color:inherit;border:1px solid #769388;border-radius:10px;background:#fafcfa}
input{accent-color:#006356;width:1.15rem;height:1.15rem;vertical-align:middle}
:focus-visible{outline:3px solid #d97925;outline-offset:3px}
table{width:100%;border-collapse:collapse;text-align:right}
th,td{padding:11px 6px;border-bottom:1px solid #d9e3e4}
th{font-weight:650;font-size:.9em;color:#4d6576}
td:first-child,th:first-child{text-align:left}
td:first-child{font-weight:650}
#summary td:nth-child(2){font-weight:bold;background:#e6f4ec;color:#065348}
#summary td:nth-child(3){color:#8c410d}
#help,#range{padding:12px 16px;border-left:4px solid #479e87;background:#f2f7f6}
#details{font-size:.92rem;margin:16px 0 0;color:#476171}
@media(max-width:680px){table,tbody,tr,th,td{display:block}
thead{position:absolute;clip-path:inset(100%)}
td{display:flex;justify-content:space-between;border:none;padding:3px 7px}
td:first-child{margin:3px 0;font-size:1.05em}
td:not(:first-child):before{content:attr(data-field);font-weight:400;color:#405d67;margin-right:10px}
tr{padding:6px 0;border-bottom:1px solid #c5d7d4}}
</style>
</head>
<body>
<main>
<header>
<small>OfferWatch　/　예약 할인 실험</small>
<h1>같은 할인, 다른 확인 시각</h1>
<p>배송비와 쿠폰을 반영해 10만 원 이하일 때 한 번만 알리기로 했습니다. 4초짜리 시험 행사에서 장바구니를 최대 두 번 확인할 수 있다면 어떤 공지가 도움이 될까요?</p>
<div id="total"></div>
</header>
<section>
<h2>어떤 정보가 있었나요?</h2>
<label>실험 조건
<select id="panel">
<option value="aligned">예고대로 시작한 행사 8건</option>
<option value="changed">예고와 달랐던 행사 5건</option>
<option value="revised">예약 변경을 다시 전달한 행사 5건</option>
<option value="lost">정정 공지를 놓친 행사 2건</option>
<option value="controls">배송비 초과와 권한 철회 4건</option>
</select>
</label>
<p id="help"></p>
<label><input id="allow" type="checkbox"> 제때 떴지만 종료 후 남은 알림도 성공으로 계산</label>
<p id="meaning" aria-live="polite"></p>
<table aria-label="조건별 전체 결과"><thead><tr><th>확인 방식</th><th id="metric">성공</th><th>종료 후 잔류</th><th>미상</th><th>장바구니 확인</th></tr></thead><tbody id="summary"></tbody></table>
<p id="details">등록 시 한 번 확인한 비용과 매장 측 작업은 표에 포함되지 않습니다. 실험마다 기기 대신 격리된 가상 화면을 사용했습니다. 사용자 주목과 매출은 측정하지 않았습니다.</p>
</section>
<section>
<h2>개별 화면에서 확인하기</h2>
<label>행사 고르기<select id="detail"></select></label>
<p id="range"></p>
<table aria-label="실제 관측 시각"><thead><tr><th>방식</th><th>장바구니 조회</th><th>첫 표시</th><th>마지막 표시</th><th>판정</th></tr></thead><tbody id="events"></tbody></table>
<p>관찰 시작 후 밀리초 기준입니다. 첫 표시와 마지막 표시는 화면에 해당 알림이 보였던 표본의 시각입니다. 미상인 행은 기한 안에 한 번만 떴는지 확정할 수 없습니다.</p>
</section>
<p>에이전트가 같은 사실을 정확히 읽었다면 일반 문구와 시간 태그, JSON-LD가 같은 결과를 내기도 했습니다. 예고가 바뀌면 최신 시각을 얻는 과정까지 확인해야 합니다. 실험에 사용한 짧은 간격을 실제 매장에 그대로 적용하지 마세요.</p>
</main>
<script>
"use strict";
const records=__START_DATA__;
const $=id=>document.getElementById(id);
const names=[
  ["기본 HTML","기본 HTML과 매장 JSON-LD","시작 문구","같은 문구와 JSON-LD","같은 문구와 HTML time","문구와 한국어 판독기","시작 JSON 직접 읽기","판매자 활성화 확인"],
  ["처음 예고 유지","두 번째 조회 늦추기","HTML time 정정","JSON-LD 정정","마지막 도착 공지 채택","큰 변경 순번 채택","시작 전 최신본 재조회","판매자 활성화 확인"]
];
const help={
  aligned:"기본 두 방식에는 예정 시각이 없습니다. 그다음 세 방식은 같은 문구를 보입니다. UTC 표기만 읽는 판독기와 한국어 표기도 읽는 판독기를 비교하세요.",
  changed:"예고보다 실제 시작이 2초나 4초 늦거나 4초 빨랐습니다. 처음 공지만 믿은 경우와 판매자가 실제 활성화를 확인한 경우를 살펴보세요.",
  revised:"첫 공지 뒤 일정을 다시 예약했습니다. 5건 중 한 건은 시각을 유지했습니다. 새 공지를 받고도 이전 공지가 다시 오면 도착 순서와 변경 순번이 달라집니다.",
  lost:"판매자가 알려 준 두 번째 공지를 놓쳤습니다. 시작 전 최신본을 다시 읽는 방식은 공개 조회를 한 번 더 씁니다. 판매자 확인도 별도 작업입니다.",
  controls:"첫 실험과 정정 실험에서 배송비 때문에 104,999원이 된 행사와 권한을 철회한 행사를 한 번씩 확인했습니다. 두 실험의 같은 열은 서로 다른 판독기를 포함합니다. 행사별 방식은 아래에서 확인하세요."
};
const all=Object.values(records).flat();
$("total").textContent="가상 행사 "+all.length+"건 · 화면 기록 "+all.length*8+"개 · 관측 표본 "+all.flatMap(r=>r.jobs).reduce((n,j)=>n+j.samples,0).toLocaleString("ko-KR")+"개";
function fill(id,rows){
 const body=$(id),fields=Array.from(body.closest("table").querySelectorAll("th"),t=>t.textContent);
 body.replaceChildren();
 for(const values of rows){
   const tr=document.createElement("tr");
   values.forEach((value,i)=>{const td=document.createElement("td");td.dataset.field=fields[i];td.textContent=value;tr.append(td);});
   body.append(tr);
 }
}
function verdict(j){
 if(j.outcome==="unknown")return "미상";
 if(j.outcome==="quiet")return "무표시";
 if(j.spill)return "종료 후 잔류";
 return j.strict?"성공":"실패";
}
function detail(){
 const r=records[$("panel").value][Number($("detail").value)];
 $("range").textContent="처음 예고 "+(r.ad*1000)+" ms · 실제 행사 "+(r.start*1000)+" ms 이상 "+((r.start+4)*1000)+" ms 미만";
 fill("events",r.jobs.map((j,i)=>[names[r.experiment-1][i],j.cart.join(", ")||"—",j.time??"—",j.last??"—",verdict(j)]));
}
function totals(){
 const key=$("panel").value,controls=key==="controls",rows=records[key];
 $("allow").disabled=controls;
 $("metric").textContent=controls?"무표시":"성공";
 $("meaning").textContent=controls?"알림 없이 지나가야 정상인 조건입니다.":$("allow").checked?"첫 표시가 행사 중이고 한 번만 보였다면 종료 후 잔류를 허용합니다.":"행사 중 한 번만 정확하게 보이고 종료 이후에는 남지 않아야 성공입니다.";
 fill("summary",names[rows[0].experiment-1].map((label,k)=>{
   const jobs=rows.map(r=>r.jobs[k]);
   const ok=jobs.filter(j=>controls?j.outcome==="quiet":$("allow").checked?j.outcome==="hit":j.strict).length;
   return [controls?"감시 "+String.fromCharCode(65+k):label,ok+"/"+rows.length,jobs.filter(j=>j.spill).length,jobs.filter(j=>j.outcome==="unknown").length,jobs.reduce((n,j)=>n+j.cart.length,0)];
 }));
}
function change(){
 const key=$("panel").value;
 $("help").textContent=help[key];
 $("detail").replaceChildren(...records[key].map((r,i)=>{
   const cause=({shipping:"배송비 초과",revoked:"권한 철회"})[r.case]||("예고 "+r.ad+"초 · 실제 "+r.start+"초");
   return new Option((i+1)+". "+(r.experiment===1?"최초":"정정")+" · "+(r.korean?"한국어":"UTC")+" · "+cause,String(i));
 }));
 totals();detail();
}
$("panel").onchange=change;
$("allow").onchange=totals;
$("detail").onchange=detail;
change();
</script>
</body>
</html>
