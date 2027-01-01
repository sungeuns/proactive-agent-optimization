"""Build the two offline browser-closed lab views from validated observations."""

import argparse
import base64
import hashlib
import json

from .closed_proof import ROOT, collect

PAGE = ROOT / "docs/closed.ko.html"

HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-@JS'; style-src 'sha256-@CSS'; connect-src 'none'; form-action 'none'; base-uri 'none'">
<title>브라우저를 닫은 뒤의 할인 알림 · OfferWatch</title>
<style>
:root{--ink:#123532;--green:#066652;--mist:#e8f3ed;--rule:#d5dfd9;--grey:#506761;--paper:#f5f7f2;--amber:#885110;--red:#aa422a}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;letter-spacing:-.015em;font-variant-numeric:tabular-nums}
main{max-width:1144px;padding:0 clamp(12px,4vw,46px) 46px;margin:auto}
h1,h2,h3,h4,p{margin:0}
h1,h2,h3,h4{line-height:1.3;letter-spacing:-.045em;text-wrap:balance}
h1{font-size:clamp(30px,4.4vw,46px);margin:14px 0 16px}
h2{font-size:clamp(23px,3vw,29px);margin-bottom:8px} h3{font-size:19px} h4{font-size:16px}
p{max-width:54em}
a{color:inherit;text-decoration-thickness:1px;text-underline-offset:4px}
aside,header,nav,.flex,.nav,.brand,.tabs,.legend,.rowtitle,.seg{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
aside,header,.flex,.rowtitle{justify-content:space-between}
header{padding:19px 0;border-bottom:1px solid var(--rule);font-size:14px}
.brand{font-weight:800;font-size:20px;letter-spacing:-.045em}
nav{gap:18px}
nav a{text-decoration:none;color:var(--grey);font-weight:650}
nav a:hover{text-decoration:underline}
.hero{display:grid;grid-template-columns:1.3fr 1fr;align-items:center;gap:28px;padding:34px 0 25px}
.hero p,section>p,footer p{color:var(--grey)}
.kicker,.num{color:var(--green);font-size:13px;font-weight:750;letter-spacing:.05em}
.score{background:#093e36;color:#f5fff6;border-radius:20px;padding:20px 24px;box-shadow:0 8px 18px #0c423411}
.score p{color:#bedbd1;font-size:13px;margin-top:12px}
.score h3{font-size:15px;letter-spacing:-.015em}
.score .rowtitle{margin:10px 0 3px;font-size:14px}
.score b{font-size:21px;line-height:1.3}
.ticks{display:grid;grid-template-columns:repeat(9,1fr);gap:5px}
.ticks i{height:13px;background:#36655c;border-radius:3px}
.ticks .on{background:#b5f4bf}
aside{position:sticky;top:0;z-index:3;border-block:1px solid var(--rule);padding:10px 0;background:var(--paper)}
button,select,summary{scroll-margin-top:100px}
button,select,input{font:inherit;color:inherit;cursor:pointer}
button,select{border:1px solid #aec4ba;border-radius:9px;background:white;min-height:42px;padding:7px 13px;font-size:14px;font-weight:650;max-width:100%}
button:hover,select:hover{border-color:var(--green);background:var(--mist)}
button[aria-pressed=true]{background:var(--green);border-color:var(--green);color:white}
:focus-visible{outline:3px solid #bd6418;outline-offset:3px}
.seg{gap:4px}
section{scroll-margin-top:94px;margin-top:18px;padding:clamp(14px,3vw,30px);background:#fff;border-radius:20px;border:1px solid var(--rule)}
.num{display:block;margin-bottom:7px}
label{display:flex;align-items:center;gap:10px;color:var(--grey);font-size:14px;font-weight:650;flex-wrap:wrap}
select{color:var(--ink);padding-right:10px}
.controls{margin:21px 0 14px}
.tabs{gap:6px}
.tabs button{font-size:13px;padding:6px 11px;border-radius:24px;min-height:38px}
.note{background:var(--mist);border-radius:12px;padding:13px 16px;font-size:15px}
.note b{display:block;margin-bottom:3px}
.warn{background:#fff5e2;color:#764409}
.side{border-left:3px solid #92c4a9;padding:0 14px;margin-top:17px;font-size:14px}
.small,small,.facts,.legend{color:var(--grey);font-size:13px}
.legend{margin:18px 0 8px;gap:6px 15px}
.legend i{display:inline-block;height:10px;width:10px;vertical-align:0;margin-right:5px;background:#177c59;border-radius:2px}
.legend .closed{background:#ccd3d1}
.legend .queued{background:#b37524}.legend .accepted{background:#6653a6;width:3px;height:12px}.legend .late{background:var(--red)}
details{margin-top:14px;border-radius:10px;background:var(--paper);padding:10px 14px}
summary{font-size:14px;color:var(--green);font-weight:700;cursor:pointer}
table{width:100%;border-collapse:collapse;margin-top:6px;font-size:14px}
td,th{padding:7px 4px;text-align:right;border-bottom:1px solid var(--rule)}
th:first-child{text-align:left;font-weight:500}td span{white-space:nowrap}
th a{color:var(--green);display:block;padding:4px 0}
tr:last-child td,tr:last-child th{border:0}
.lane{padding:14px 0;border-top:1px solid var(--rule)}
.lane h4{font-size:17px}
.state{display:inline-block;padding:3px 9px;border-radius:6px;background:#edf1ed;color:#486057;font-size:13px;font-weight:700}
.good{background:#def3e7;color:#096445}.bad{background:#ffece6;color:#9c371e}.uncertain{background:#fff1cc;color:#754800}
.axis{display:flex;justify-content:space-between;color:var(--grey);font-size:12px;position:relative}
.axis b{position:absolute;left:60%;transform:translateX(-50%);color:var(--red);white-space:nowrap}
.track{width:100%;display:block;height:25px;margin:7px 0 0}
.facts{display:flex;flex-wrap:wrap;gap:2px 16px;margin-top:6px}
.facts strong{color:var(--ink);font-weight:700}
.dual,.columns,.terms{display:grid;grid-template-columns:repeat(2,1fr);gap:16px}
.dual{margin-top:12px}.dual .lane{background:#f5f7f4;border:0;border-radius:12px;padding:12px 15px}
.dual h4{font-size:15px}
h3.sub{margin-top:24px;padding-top:20px;border-top:1px solid var(--rule);margin-bottom:5px}
.terms{margin:14px 0 22px}
.terms div{border-radius:10px;background:#f2f4f1;padding:12px 14px}
.terms .valid{background:#e4f4e8}
.terms b,.terms small{display:block}
#methods{display:grid;gap:8px}
.method{border:1px solid var(--rule);border-radius:12px;padding:15px;display:grid;grid-template-columns:1.1fr 1.6fr 1.6fr;gap:15px;align-items:start}
.method h4{margin:0 0 6px}
.method .state{margin-top:7px}
.method .track{height:18px}
.method .facts{gap:0 9px}
.method .axis b{font-size:11px}
.method .axis{font-size:11px}
.method .phase{padding-left:13px;border-left:1px solid var(--rule)}
.phase strong{font-size:14px}
.foot{margin-top:13px}
.criteria p{font-size:14px;color:var(--grey);margin-top:6px}
footer{margin:18px 0;font-size:13px}
@media(max-width:850px){
 .hero{grid-template-columns:1fr 1fr;gap:16px}
 .hero p{font-size:15px}
 .method{grid-template-columns:1fr 1fr}
 .method>div:first-child{grid-column:1/-1}
 .method .phase{padding:0;border:0}
 .method .state{margin:0 0 0 5px}
 .method h4{display:inline-block;margin-right:8px}
}
@media(max-width:660px){
 .hero,.dual,.columns{grid-template-columns:1fr}
 .hero{padding-top:24px}
 aside .small{display:none}
 .score{padding:16px 18px}
 header{padding:12px 0}
 h1{font-size:31px;margin:9px 0}
 nav{gap:13px;font-size:13px}
 .terms,.dual{gap:8px}
 .terms div{padding:10px}
 .legend{column-gap:11px}
 .terms b{font-size:15px}
 .method .state{margin:4px 0 0}
 .method h4{display:block}
 .score b{font-size:19px}
 .seg button{font-size:13px;padding:6px 10px}
}
@media(max-width:490px){
 .method,.terms{grid-template-columns:1fr}
 details{padding:10px 7px}
 td,th{font-size:13px;padding:4px 2px}
 td .state{font-size:12px;padding:2px 3px}
 .method .phase{border-top:1px solid var(--rule);padding-top:7px}
 .method{gap:10px;padding:12px}
 .controls label,.controls select{width:100%}
 .controls label{gap:4px}
 .tabs button{font-size:12px;padding:6px 9px}
 .tabs{gap:4px}
 .lane h4{font-size:16px}
 aside{gap:5px;font-size:14px}
}
</style>
</head>
<body>
<main id="top">
<header><div class="brand"><svg aria-hidden="true" width="30" height="30" viewBox="0 0 30 30"><circle cx="15" cy="15" r="15" fill="#075d4c"/><circle cx="15" cy="15" r="9" fill="none" stroke="#b5f4bf" stroke-width="3"/><path d="M15 9v6l4 2" stroke="#fff" fill="none" stroke-width="2" stroke-linecap="round"/></svg>OfferWatch</div><nav><a href="#clock">시각 예약</a><a href="#signal">배송 변경</a><a href="#criteria">판정 기준</a></nav></header>
<div class="hero">
<div><span class="kicker">모의 할인 실험 · 2026년 12월 26일</span>
<h1>브라우저를 닫아도<br>할인을 알려 줄 수 있을까?</h1>
<p>배송비까지 10만 원 이하가 되면 한 번만 알려 달라는 요청을 두 곳에 각각 맡겼습니다. 주문 없이 가상 화면에 실제로 뜬 알림을 비교합니다.</p></div>
<div class="score" id="score" aria-live="polite"></div></div>
<aside><b>실험 순서</b><span class="small">두 실험의 기록이 함께 바뀝니다.</span><div class="seg" id="runs">
<button type="button" aria-pressed="true" value="0">1차 · 정순</button>
<button type="button" aria-pressed="false" value="1">2차 · 역순</button>
</div></aside>
<noscript>실험 기록을 보려면 이 파일에서 자바스크립트를 허용해 주세요.</noscript>
<section id="clock">
<span class="num">실험 01 · 시각 예약</span>
<h2>어떤 상황에서 알림을 놓쳤을까?</h2>
<p>모의 매장의 행사 시작을 미리 안다면 확장 프로그램과 독립 실행 에이전트 중 어느 쪽이 제때 표시할까요? 행사 시간은 2.1초입니다.</p>
<div class="flex controls">
<label>시험 상황<select id="scenario"></select></label>
<div class="tabs" id="shortcuts"><button value="closed">종료</button><button value="blocked">표시 보류</button><button value="timeout_only">늦은 표시</button></div></div>
<div id="caseNote" class="note" aria-live="polite"></div>
<div class="legend"><span><i></i>정확한 금액 표시</span><span><i class="queued"></i>표시 대기</span><span><i class="accepted"></i>운영체제 접수</span><span><i class="late"></i>마감 이후 표시</span><span><i class="closed"></i>관찰 종료 후</span></div>
<div id="clockRows"></div>
<p class="small">한 눈금은 0.5초입니다. 각 구간은 첫 표본부터 마지막 표본까지입니다. 브라우저 확장은 운영체제 접수 시각을 별도로 기록하지 않았습니다.</p>
<details><summary>예약 실험의 13개 상황을 한눈에 보기</summary>
<p class="small">상황 이름을 누르면 위에서 표시 시각을 확인할 수 있습니다. 아래쪽 대조 4건은 전체 점수에서 제외했습니다.</p>
<table aria-label="상황별 표시 결과"><thead><tr><th>시험 상황</th><th>확장</th><th>에이전트</th></tr></thead><tbody id="allClock"></tbody></table>
</details>
<h3 class="sub">접수했는데 화면이 멈춰 있었다면</h3>
<p>표시를 막았다가 마감 후에 다시 허용했습니다. 대기 중인 알림을 직접 취소한 경우와 운영체제의 만료 시간만 믿은 경우를 비교하세요.</p>
<div class="dual" id="compare"></div>
<p class="side">두 방식 모두 운영체제가 요청을 접수했습니다. 기한이 지나서 나타난 금액도 실제 화면 기록에 남습니다. 만료 시간만 둔 실험은 실패 원인을 확인하기 위한 별도 대조입니다.</p>
</section>
<section id="signal">
<span class="num">실험 02 · 배송 변경</span>
<h2>개인 견적 한 번은 언제 쓸까?</h2>
<p>이번에는 브라우저가 꺼진 동안 매장이 두 번 배송 조건을 바꿉니다. 상품가 10만 원에 1만 원 쿠폰을 적용하면 배송비에 따라 총액이 9만 원 또는 10만 5천 원이 됩니다.</p>
<div class="flex controls"><label>변경 순서<select id="signalCase"></select></label>
<div class="tabs" id="signalShortcuts"><button value="late">두 번째</button><button value="wording">문구 변경</button><button value="lost">누락</button></div></div>
<div id="signalNote" class="note" aria-live="polite"></div>
<div id="terms" class="terms"></div>
<h3>여섯 방식의 화면 기록</h3>
<p class="small foot">맨 앞의 점수·견적 수·공지 본문 크기는 현재 실행의 네 상황 합계입니다. 시간은 각 변경 순간부터 다시 잽니다. 보라색은 접수, 초록색은 실제 표시, 회색은 관찰이 끝난 구간입니다.</p>
<div class="legend"><span>이번 상황의 판정</span><span class="state good">한 번 표시</span><span class="state">표시 없음</span><span class="state uncertain">판정 보류</span></div>
<div id="methods"></div>
<div id="quality" class="note warn foot"></div>
<p class="side">두 문구를 아는 HTML 해석기와 JSON을 함께 읽는 방식이 같은 기회에 개인 견적을 썼습니다. 마지막 변경을 전달하지 않으면 어느 방식도 새 무료 배송을 알아내지 못했습니다.</p>
</section>
<section id="criteria" class="criteria">
<span class="num">읽는 방법</span><h2>어떤 알림을 성공으로 셌나요?</h2>
<div class="columns"><div><h3 class="sub">금액과 마감</h3>
<p>가상 상품 UTC 한 개에 save10 쿠폰을 적용했습니다. 구매 가능한 2,100ms 동안 정확한 90,000원 알림이 한 번 나타나고, 마감 전에 사라진 화면까지 확인해야 성공입니다. 1,000ms는 1초입니다.</p>
<p>예약 실험은 유효 상황 9개만 집계했습니다. 한도 초과, 승인 취소 두 가지, 만료 처리 대조는 별개입니다. 배송 변경 실험은 두 구간을 한 쌍으로 보고 4개 상황 모두를 분모에 뒀습니다.</p></div>
<div><h3 class="sub">화면 관찰의 한계</h3>
<p>시작 90ms 전부터 종료 1초 뒤까지 관찰하고 표본 간격이 100ms를 넘지 않아야 합니다. 관측이 부족한 쌍은 성공으로 세지 않았습니다. 표본 사이의 짧은 변화는 놓칠 수 있습니다.</p>
<p>임시 WooCommerce와 Chromium, 분리된 가상 데스크톱을 사용한 실험입니다. 같은 사례를 순서만 바꿔 반복했습니다. 실제 고객의 열람이나 구매, 컴퓨터 전원이 꺼진 경우는 확인하지 않았습니다.</p></div></div>
</section>
<footer class="flex"><p>OfferWatch · 저장한 실험 기록을 이 기기에서만 읽습니다.</p><a href="#top">맨 위로 ↑</a></footer>
</main>
<script type="application/json" id="data">@DATA</script>
<script type="application/json" id="endpoints">@ENDS</script>
<script>

"use strict";
const el=id=>document.getElementById(id);
const raw=JSON.parse(el("data").textContent),ends=JSON.parse(el("endpoints").textContent);
const cases={
 open:["브라우저 계속 실행","두 경로 모두 행사 시작을 확인할 수 있습니다."],
 closed:["행사 내내 브라우저 종료","브라우저 확장은 정지했습니다. 독립 실행 에이전트는 배송비를 다시 확인하고 알림을 띄웠습니다."],
 return:["행사 중 브라우저 재실행","행사가 끝나기 전에 같은 프로필로 돌아왔습니다. 두 경로의 첫 표시 시각을 비교해 보세요."],
 agent_restart:["에이전트 재시작","브라우저를 닫고 에이전트도 멈춘 뒤 행사 중에 에이전트만 먼저 재시작했습니다."],
 race:["에이전트 두 개 동시 실행","같은 요청에 두 프로세스가 반응했습니다. 개인 견적과 화면 표시는 각각 한 번이었습니다."],
 offline:["둘 다 행사 내내 종료","브라우저와 에이전트 모두 마감 뒤에 복귀했습니다. 놓친 할인 금액을 나중에 다시 띄우지 않았습니다."],
 resume:["행사 중 표시 재개","알림 서버가 표시를 재개할 때까지 요청이 대기했습니다. 운영체제 접수와 실제 표시의 차이를 확인하세요."],
 blocked:["마감 뒤 표시 재개","운영체제는 요청을 접수했지만, 마감이 임박하자 에이전트가 대기 중인 알림을 취소했습니다."],
 slow:["견적 응답 지연","견적은 행사 중 돌아왔지만 남은 시간이 너무 짧아 두 경로 모두 표시를 보류했습니다."],
 costly:["한도 초과","쿠폰을 써도 배송비를 더하면 한도를 넘습니다. 두 경로 모두 알리지 않아야 합니다."],
 stop:["조회 전 승인 철회","시작 전에 승인을 철회했습니다. 두 경로 모두 개인 견적을 요청하지 않았습니다."],
 cancel:["조회 중 승인 철회","개인 견적을 이미 요청한 상태에서 결과가 돌아오기 전에 철회했습니다. 두 경로 모두 알림을 멈췄습니다."],
 timeout_only:["자동 만료에만 의존","표시가 중지된 상태에서 별도 취소를 생략했습니다. 마감 후에야 알림이 나타났습니다."]
};
const labels={first:"브라우저 확장",agent:"독립 실행 에이전트"};
const signals={
 late:["두 번째에 무료 배송","처음에 무료 배송 기준을 낮춰도 쿠폰을 적용한 9만 원은 기준에 못 미칩니다. 두 번째에 쿠폰 적용 전 가격으로 판정해야 무료입니다."],
 early:["첫 번째만 무료 배송","첫 변경에서 바로 무료가 됩니다. 두 번째 변경까지 기다리면 이 기회를 놓칩니다."],
 wording:["안내 문구만 변경","한국 배송비 대신 ‘한국 · 배송’으로 문구를 바꿨습니다. 두 번째에 무료가 되는 조건은 같습니다. 익숙하지 않은 문구에는 남은 견적 한 번을 씁니다."],
 lost:["두 번째 변경 공지 누락","두 번째에 무료 배송이 시작됐지만 변경 공지가 도착하지 않았습니다. 첫 번째에 견적을 아낀 경로도 확인을 시작하지 못했습니다."]
};
const names={product:"상품 변경만 관찰",plain:"상품가만 읽기",second:"두 번째만 확인",terms:"배송 HTML · 문구 1개",flex:"배송 HTML · 문구 2개",json:"배송 HTML과 JSON"};
const actions={none:"공지 없음",closed:"견적 소진",quote:"개인 견적",skip:"한도 초과 예상",wait:"다음 변경 대기"};
const fmt=n=>n.toLocaleString("ko-KR");
const money=n=>fmt(n)+"원";
const ms=n=>n+"ms";
const bar=(a,b,y,h,fill)=>`<rect x="${a}" y="${y}" width="${b-a}" height="${h}" rx="4" fill="${fill}"/>`;
function track(v,last){
 const tail=last<3500?bar(last,3500,0,25,"#ccd3d1"):"";
 const visible=v.spans.map(([a,b])=>bar(a,b,7,12,b>=2100?"#bd4528":"#177c59")).join("");
 const queue=v.queue.length?bar(...v.queue,16,5,"#b37524"):"";
 const mark=v.accepted==null?"":`<rect x="${v.accepted}" y="1" width="1" height="23" fill="#6653a6" stroke="#6653a6" stroke-width="3" vector-effect="non-scaling-stroke"/>`;
 const grid=[500,1000,1500,2000,2500,3000].map(x=>bar(x,x+6,0,25,"#cad8d3")).join("");
 return `<svg class="track" viewBox="0 0 3500 25" preserveAspectRatio="none" aria-hidden="true">${bar(0,2100,0,25,"#edf4ef")}${bar(2100,3500,0,25,"#fcece7")}${grid}${tail}${bar(2095,2105,0,25,"#aa422a")}${queue}${visible}${mark}</svg><div class="axis"><span>0초</span><b>마감 2.1초</b><span>3.5초</span></div>`;
}
function display(v){
 if(v.flags.includes("outside"))return ["기한 밖 표시","bad"];
 if(v.flags.length)return ["판정 보류","uncertain"];
 return v.hit?["한 번 표시","good"]:["표시 없음",""];
}
const status=([name,color])=>`<span class="state ${color}">${name}</span>`;
const spanText=spans=>spans.map(([a,b])=>a+"~"+ms(b)).join(", ");
function facts(v,extra=""){
 let s="";
 if(v.quote!=null)s+=`<span>견적 시작 ${ms(v.quote)}</span>`;
 else s+="<span>견적 없음</span>";
 if(v.reply!=null)s+=`<span>응답 ${ms(v.reply)}</span>`;
 if(v.accepted!=null)s+=`<span>접수 ${ms(v.accepted)}</span>`;
 if(v.queue.length)s+=`<span>대기 ${spanText([v.queue])}</span>`;
 if(v.spans.length)s+=`<strong>표시 ${spanText(v.spans)}</strong>`;
 else if(v.accepted!=null)s+="<strong>접수 후 미표시</strong>";
 return `<div class="facts">${s}${extra}</div>`;
}
function lane(event,mode,label){
 const v=event.out[mode],t=event.timing;
 let more="";
 if(t.open)more+=`<span>브라우저 복귀 ${ms(t.open[mode])}</span>`;
 if(t.unpause)more+=`<span>표시 허용 ${ms(t.unpause)}</span>`;
 if(t.stop)more+=`<span>철회 ${ms(t.stop[mode])}</span>`;
 return `<div class="lane" data-mode="${mode}" data-case="${event.case}"><div class="rowtitle"><h4>${label}</h4>${status(display(v))}</div>${track(v,ends[run].clock[event.case][mode])}${facts(v,more)}</div>`;
}
let run=0;
const active=(id,key)=>el(id).querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",String(b.value===key)));
const entry=key=>raw.clock[run].events.find(x=>x.case===key);
function clock(){
 const key=el("scenario").value,item=entry(key),sum=raw.clock[run].summary;
 active("shortcuts",key);
 el("score").innerHTML=`<h3>${run+1}차 예약 실험 · 기한 안에 한 번 표시</h3>`+Object.entries(labels).map(([k,label])=>{
   const v=sum[k];
   return `<div class="rowtitle"><span>${label}</span><b>${v.hits} / ${v.eligible}건</b></div><div class="ticks" aria-hidden="true">${Array.from({length:v.eligible},(_,i)=>i<v.hits?'<i class="on"></i>':'<i></i>').join("")}</div>`;
 }).join("")+`<p>유효 상황의 개인 견적은 확장 ${sum.first.eligible_checks}회, 에이전트 ${sum.agent.eligible_checks}회입니다. 사례마다 한 번까지 허용했습니다.</p>`;
 el("caseNote").innerHTML=`<b>${item.eligible?"유효 상황":"별도 대조"} · 배송비 포함 ${money(item.due)}</b>${cases[key][1]}`;
 el("clockRows").innerHTML=Object.entries(labels).map(([k,label])=>lane(item,k,label)).join("");
 el("allClock").innerHTML=raw.clock[run].events.map(e=>'<tr><th scope="row"><a href="#clock" data-select="'+e.case+'">'+cases[e.case][0]+(e.eligible?'':' · 대조')+'</a></th><td>'+status(display(e.out.first))+'</td><td>'+status(display(e.out.agent))+'</td></tr>').join("");
 el("compare").innerHTML=lane(entry("blocked"),"agent","마감 전 직접 취소")+lane(entry("timeout_only"),"agent","자동 만료만 사용");
}
function phase(k,w,index,last){
 const shortfall=3100-last;
 const v=w.out[k],isGap=v.flags.includes("gap");
 const extra=isGap?`<strong>마지막 관찰 ${shortfall}ms 부족</strong>`:"";
 return `<div class="phase" data-index="${index}"><strong>${index+1}차 변경 · ${actions[v.action]}</strong>${track(v,last)}${facts(v,extra)}</div>`;
}
function signalsView(){
 const key=el("signalCase").value,r=raw.signal[run],events=r.cases.find(c=>c.case===key).events;
 active("signalShortcuts",key);
 el("signalNote").textContent=signals[key][1];
 el("terms").innerHTML=events.map((w,i)=>{
   const d=w.delivery;
   return `<div class="${w.due<=100000?"valid":""}"><b>${i+1}차 변경 · ${money(w.due)}</b><small>쿠폰 적용 ${d.before_coupon?"전":"후"} ${money(d.minimum)}부터 무료</small></div>`;
 }).join("");
 el("methods").innerHTML=Object.entries(names).map(([k,name])=>{
   const s=r.summary[k],two=events.map(w=>w.out[k]),result=two.find(v=>v.flags.length)||two.find(v=>v.hit)||two[0];
   const cells=events.map((w,i)=>phase(k,w,i,ends[run].signal[key][i][k])).join("");
   return `<div class="method" data-mode="${k}"><div><h4>${name}</h4><div class="small">전체 ${s.hits} / 4건 · 견적 ${s.checks}회<br>공지 ${fmt(s.bytes)}바이트</div>${status(display(result))}</div>${cells}</div>`;
 }).join("");
 const issueCount=Object.values(r.summary).reduce((n,s)=>n+s.problems,0);
 el("quality").innerHTML=`<b>${run+1}차의 48개 화면 구간 중 ${issueCount}개는 관찰 시간이 부족했습니다.</b>정해 둔 마지막 관찰 시각은 3,100ms입니다. 조금이라도 일찍 끝나면 해당 쌍은 판정을 보류하고 전체 성공에서 뺐습니다. ${run===1?"‘두 번째에 무료 배송’의 JSON 방식은 두 번째 화면에서 금액을 확인했지만 첫 구간 관찰이 3ms 부족해 4건 중 2건만 성공으로 집계했습니다.":"‘안내 문구만 변경’에서 상품 변경만 관찰한 방식과 상품가만 읽은 방식의 첫 구간에 해당합니다."}`;
}
function setup(id,items,buttons,init,fn){
 const sel=el(id);
 for(const [key,info] of Object.entries(items))sel.add(new Option(info[0],key));
 sel.value=init;
 sel.onchange=fn;
 el(buttons).querySelectorAll("button").forEach(b=>b.onclick=()=>{sel.value=b.value;fn()});
}
el("allClock").onclick=e=>{
 const key=e.target.dataset.select;
 if(!key)return;
 e.preventDefault();
 el("scenario").value=key;
 clock();
 el("scenario").focus({preventScroll:true});
 el("clock").scrollIntoView();
};
setup("scenario",cases,"shortcuts","closed",clock);
setup("signalCase",signals,"signalShortcuts","late",signalsView);
function show(i){run=i;active("runs",String(run));clock();signalsView()}
el("runs").querySelectorAll("button").forEach(b=>b.onclick=()=>show(Number(b.value)));
show(0);
</script>
</body>
</html>
"""


def endpoints(data):
    """Give the plots an honest observation boundary. Keep proof flags intact."""
    result = []
    for i, suffix in enumerate(("", "-repeat")):
        source = ROOT / f"results/closed-signal{suffix}.json"
        rows = {r["case"]: r for r in json.loads(source.read_bytes())["rows"]}
        reports = {}
        for c in data["signal"][i]["cases"]:
            key = c["case"]
            for j, w in enumerate(c["events"]):
                for k, v in w["out"].items():
                    last = rows[key]["windows"][j]["frames"][k][-1][0]
                    if ("gap" in v["flags"]) != (last < 3100):
                        raise ValueError("Review gap classification")
                    reports.setdefault(key, {}).setdefault(j, {})[k] = last
        source = ROOT / f"results/closed{suffix}.json"
        limits = {
            r["case"]: {k: f[-1][0] for k, f in r["frames"].items()}
            for r in json.loads(source.read_bytes())["rows"]
        }
        result.append({"signal": reports, "clock": limits})
    return result


def page():
    data = collect()
    html = HTML
    for name, payload in (("@DATA", data), ("@ENDS", endpoints(data))):
        html = html.replace(
            name, json.dumps(payload, separators=(",", ":")).replace("<", r"\u003c")
        )
    for key, tag in (("@JS", "script"), ("@CSS", "style")):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        digest = hashlib.sha256(raw.encode()).digest()
        html = html.replace(key, base64.b64encode(digest).decode())
    return html


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        if PAGE.read_bytes() != page().encode():
            raise ValueError("Offline report has drifted")
    else:
        PAGE.write_text(page(), encoding="utf-8")
