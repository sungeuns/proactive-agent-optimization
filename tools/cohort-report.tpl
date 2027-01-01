<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>할인을 확인하는 100개의 에이전트 · OfferWatch</title>
<style>
*{box-sizing:border-box}
:root{--ink:#173043;--blue:#415cb2;--teal:#007265;--muted:#4a6170;--border:#ccd9d7}
body{margin:0;background:#f5f6f0;color:var(--ink);font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:950px;margin:auto;padding:0 clamp(12px,4vw,40px) 32px}
header,.pair,.line{display:flex;justify-content:space-between;align-items:center;gap:8px 15px;flex-wrap:wrap}
header{border-bottom:1px solid var(--border);padding:16px 0;font-size:.91rem;color:var(--teal)}
header b{font-size:1.15rem;color:var(--ink)}
h1,h2,p{margin:0}
h1,h2{letter-spacing:-.04em;line-height:1.3;text-wrap:balance}
h1{font-size:clamp(1.92rem,5vw,3rem);margin:28px 0 10px}
h2{font-size:clamp(1.25rem,3vw,1.52rem);margin-bottom:8px}
p,small,footer{color:var(--muted)}
section{margin:22px 0;background:white;border:1px solid var(--border);border-radius:16px;padding:clamp(12px,3vw,26px)}
.pair{margin:18px 0;align-items:stretch}
.pair>*{min-width:0;flex:1 1 245px}
label{display:block;font-weight:650;font-size:.945rem}
select,input{min-height:44px;width:100%;display:block;margin:3px 0 0;accent-color:var(--teal);font:inherit;color:inherit}
select{border:1px solid #80999c;border-radius:8px;padding:5px;background:#fff}
option{font:inherit}
input[type=text],button{font:inherit;color:var(--ink);border:1px solid #80999c;background:white;border-radius:8px;padding:6px 10px;min-height:44px}
button{font-size:.91rem;color:var(--teal);cursor:pointer}
button:hover{background:#ecf7f3}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
:focus-visible{outline:3px solid #b44818;outline-offset:3px}
output{color:var(--teal)}
.metric{border-radius:11px;padding:15px;background:#f1f4fd;color:var(--blue)}
.metric.alt{background:#ecf7f3;color:var(--teal)}
.metric strong{font-size:clamp(1.65rem,4vw,2.1rem);line-height:1.2}
.metric small{display:block;margin-top:6px}
progress{display:block;appearance:none;border:none;width:100%;height:12px;background:#dce2e9;border-radius:7px;margin:11px 0;overflow:hidden;color:inherit;accent-color:currentColor}
progress::-webkit-progress-bar{background:#dce2e9}
progress::-webkit-progress-value{background:currentColor}
progress::-moz-progress-bar{background:currentColor}
.note{padding:10px 13px;border-left:3px solid var(--teal);background:#f6faf8;color:var(--ink);font-size:.94rem;margin-top:12px}
table{border-collapse:collapse;width:100%;margin:12px 0;font-size:.94rem;table-layout:fixed}
th,td{text-align:right;border-bottom:1px solid var(--border);padding:8px 4px}
th{color:var(--muted);font-weight:600}
th:first-child,td:first-child{text-align:left;width:34%}
tr.good{background:#ecf7f3;color:#045b51}
small,footer{font-size:.87rem}
summary{cursor:pointer;font-weight:650;color:var(--teal)}
details{margin-top:15px}
details p{margin-top:8px;font-size:.94rem}
@media(max-width:430px){table{font-size:.79rem}th,td{padding:7px 1px}th:first-child,td:first-child{width:30%}}
</style>
</head>
<body>
<main>
<header><b>OfferWatch</b><span>매장 실험실 &nbsp; / &nbsp; 동시 조회</span></header>
<h1>할인을 100명이 함께 확인하면<br>더 빨리 알 수 있을까?</h1>
<p>공개 가격표를 한 번만 읽어도 최종 결제액은 각자 확인해야 합니다. WooCommerce 실험에서 기록을 마친 시각과 매장이 처리한 작업량을 따로 비교해 보세요.</p>
<noscript>저장된 측정값과 비교표를 보려면 JavaScript를 켜 주세요.</noscript>
<section>
<h2>시간 안에 몇 명이 확인했나</h2>
<p>100명이 지켜보는 상품의 배송 규칙이 바뀌면서 결제액이 105,000원에서 90,000원으로 내렸습니다. 선택한 시간보다 먼저 장바구니를 확인하고 개인 보관함에 기록한 사람을 셉니다.</p>
<div class="pair">
<label>예산을 충족하는 인원과 실행 순서<select id="case"></select></label>
<label>조회 시작 후 제한 시간 &nbsp;<output id="seconds" for="deadline"></output>
<input type="range" id="deadline" min="0.5" max="10" step="0.5" value="3"></label>
</div>
<div aria-live="polite">
<div class="pair">
<div class="metric"><div class="line">장바구니 직접 확인<strong><span id="directCount"></span><span class="base"></span></strong></div><progress id="directBar" aria-label="직접 확인 비율"></progress><small id="directTime"></small></div>
<div class="metric alt"><div class="line">가격표로 먼저 선별<strong><span id="estimateCount"></span><span class="base"></span></strong></div><progress id="estimateBar" aria-label="선별 후 확인 비율"></progress><small id="estimateTime"></small></div>
</div>
<p id="reading" class="note"></p>
</div>
<details><summary>기록 시각을 해석하는 방법</summary>
<p>개인 한도는 10만 원 또는 8만 9천 원입니다. 직접 확인은 기존 장바구니 100개를 다시 조회합니다. 선별은 한 지역의 공용 가격표와 배송 조건을 함께 읽고 예산 안에 들 수 있는 사람만 새 장바구니에서 검증합니다. 1만 원 쿠폰은 필수입니다.</p>
<p>첫 실험은 등록 후 여러 차례 확인했고, 후속 실험은 등록 직후 규칙을 바꿨습니다. 같은 컴퓨터에서 두 방식을 한 번씩 차례로 실행했습니다. 각 방식의 조회 시작부터 시간을 재고 나중에 가상 마감을 대입했습니다. 기기 표시와 실제 행사 만료는 측정하지 않았습니다.</p></details>
</section>
<section>
<h2>100명이 가격표를 몇 번 나눠 읽나</h2>
<p>첫 실험에서 각 100명이 겪는 두 가격 경로를 28번씩 관측했습니다. 등록과 개인별 확인을 포함합니다. 공개 조회를 매번 한 번에 처리한 실측값에서 출발해, 같은 일을 여러 번 할 때의 비용을 계산합니다.</p>
<div class="pair"><label>관측당 공개 조회 횟수 &nbsp;<output id="nGroups" for="groups"></output><input id="groups" type="range" min="1" max="100" value="1"></label>
<label>배송 변경 전 그대로인 관측 &nbsp;<output id="nQuiet" for="quiet"></output><input id="quiet" type="range" min="0" max="20" value="20"></label></div>
<div aria-live="polite">
<div class="pair">
<div class="metric"><div class="line">SQL 실행 횟수<strong id="sqlRatio"></strong></div><small id="sqlCost"></small></div>
<div class="metric alt"><div class="line">PHP CPU 시간<strong id="cpuRatio"></strong></div><small id="cpuCost"></small></div>
</div>
<p class="note" id="conclusion"></p>
</div>
<small>배수는 직접 확인 비용을 선별 비용으로 나눈 값입니다. 1배 미만이면 직접 확인 비용이 더 적습니다. CPU 시간은 모든 PHP 프로세스에서 쓴 시간을 더한 값입니다.</small>
<details><summary>기존 추정과 이번 실측 비교 · 원래 28회 기준</summary>
<table><thead><tr><th>같이 읽기 1회</th><th>이전 추정</th><th>100명 실측</th></tr></thead><tbody id="baseline"></tbody></table>
<p>이전 추정은 한 사람의 작업을 반복한 계산입니다. 이번에는 매장별 PHP 바이트코드 캐시와 최대 6개 작업자를 사용했습니다. 두 실험 간 CPU 절댓값은 직접 비교하기 어렵습니다. 이 실험은 개인 확인에 쓴 비용만으로 이미 직접 확인 비용의 1%를 넘었습니다.</p></details>
</section>
<section>
<h2>요청이 흩어지면 어떻게 달라질까</h2>
<p>별도 HTTP 실험에서 100명이 같은 상품 100개와 배송 조건을 요청했습니다. 대기 중인 요청만 합치고 이미 계산한 결과는 저장하지 않았습니다.</p>
<div class="pair"><label>첫 요청부터 마지막 요청까지 예정 간격<select id="arrival"><option value="0">동시에 출발</option><option value="2000">2초에 걸쳐 출발</option><option value="20000">20초에 걸쳐 출발</option></select></label></div>
<table id="transport"><thead><tr><th>방식 · 쿠폰 기준</th><th>매장 조회</th><th>응답 p95</th><th>3초 전 완료</th></tr></thead><tbody></tbody></table>
<small>쿠폰 적용 전·후는 무료 배송 기준입니다. 대기열에 50ms를 더 주는 방식도 시험했습니다. p95는 요청마다 연결을 시작한 뒤 응답을 검증하기까지 걸린 시간의 95번째 값입니다. 3초 전 완료는 100명 공통 시작 시각을 기준으로 셉니다. HTTP 응답 수와 같은 조건의 본문 총량은 그대로입니다.</small>
</section>
<section id="merchant">
<h2>우리 매장도 10배 줄일 수 있을까?</h2>
<p>같은 기간, 상품, 구독 수와 최초 등록을 포함한 두 방식의 합계를 넣으세요. SQL 실행 횟수 또는 CPU 마이크로초 중 한 단위로 통일하세요. 고객별 정보는 입력하지 않습니다.</p>
<div class="controls"><button type="button" id="sqlExample">실험 SQL 대입</button><button type="button" id="cpuExample">실험 CPU 대입</button><button type="button" id="clear">비우기</button></div>
<div class="pair">
<label>직접 확인 전체<input id="directWork" type="text" inputmode="numeric" autocomplete="off" placeholder="예시 352314"></label>
<label>선별 후 개인 작업<input id="personalWork" type="text" inputmode="numeric" autocomplete="off" placeholder="예시 23400"></label>
<label>선별용 공개 작업<input id="publicWork" type="text" inputmode="numeric" autocomplete="off" placeholder="예시 3248"></label>
</div>
<div class="note" aria-live="polite"><b id="benefit"></b><div id="ten"></div><div id="hundred"></div></div>
<small>개인 확인 비용을 유지하고 공개 작업만 줄일 때의 상한입니다. 단위별로 따로 계산하세요. 기존에 가능했던 확인을 놓쳤거나 원치 않는 알림이 늘면 비용 절감과 함께 보고하세요.</small>
</section>
<footer>격리된 로컬 매장 · 가상 구독 · 실제 주문 0건<br>모든 수치는 이 파일에 들어 있습니다. 외부 연결과 개인 정보 입력이 필요 없습니다.</footer>
</main>
<script>
"use strict";
const data=__DATA__;
const el=id=>document.getElementById(id);
const set=(id,value)=>{el(id).textContent=value;};
const sec=n=>(n/1e6).toFixed(3)+"초";
const ratio=(a,b)=>(a/b).toFixed(2)+"배";
const fmt=n=>n.toLocaleString("ko-KR");
function row(body,cells,good=false){
  const tr=body.insertRow();
  if(good)tr.className="good";
  for(const cell of cells)tr.insertCell().textContent=cell;
}
function timing(){
  const current=data.rows[Number(el("case").value)];
  const seconds=Number(el("deadline").value);
  set("seconds",seconds+"초");
  const n=current.direct.length;
  const counts=[];
  for(const lane of ["direct","estimate"]){
    const x=current[lane],count=x.filter(t=>t<seconds*1e6).length;
    counts.push(count);
    set(lane+"Count",count);
    const bar=el(lane+"Bar");
    bar.max=n;bar.value=count;
    set(lane+"Time","첫 기록 "+sec(x[0])+" · 마지막 "+sec(x[x.length-1]));
  }
  document.querySelectorAll(".base").forEach(b=>{b.textContent=" / "+n+"명";});
  const diff=counts[1]-counts[0];
  const verdict=diff===0?"두 방식의 기록 수가 같습니다.":(diff>0?"선별한 쪽이 ":"직접 확인한 쪽이 ")+Math.abs(diff)+"명 더 기록했습니다.";
  set("reading",verdict+" 이번 비교에서 선별 후 개인 확인은 "+n+"회, 직접 확인은 100회였습니다. 화면 도달 여부는 별도로 확인해야 합니다.");
}
function costs(){
  const keep=Number(el("quiet").value);
  const {direct,private:own,public:feed}=data.shorter[keep];
  set("nQuiet",keep+"회");
  const n=Number(el("groups").value);
  set("nGroups",n+"회 · "+(100/n).toFixed(1)+"명씩 평균");
  for(const [field,name,format] of [["sql","sql",v=>fmt(v)+"회"],["cpu_us","cpu",sec]]){
    const sum=own[field]+n*feed[field];
    set(name+"Ratio",ratio(direct[field],sum));
    set(name+"Cost","직접 "+format(direct[field])+" → 선별 "+format(sum));
  }
  const bound=Math.min(...["sql","cpu_us"].map(k=>Math.floor((direct[k]/10-own[k])/feed[k])));
  const label=n===1&&keep===20?"실측 결과입니다. ":"가정에 따른 계산입니다. 변동 없는 관측을 앞에서 "+keep+"회 유지하고 공개 비용을 "+n+"배로 계산했습니다. ";
  set("conclusion",label+(bound<1?"모두 함께 읽어도 SQL과 CPU에서 동시에 10배 차이가 나지 않습니다.":"관측당 "+bound+"회 이내로 묶으면 SQL과 CPU가 모두 10배 이상 차이 납니다."));
}
function transport(){
  const body=el("transport").tBodies[0];
  body.replaceChildren();
  const labels={direct:"개별",waiting:"대기열",gather50:"50ms"};
  const methods=Object.keys(labels);
  const records=data.http.filter(t=>t.ms===Number(el("arrival").value));
  records.sort((a,b)=>Number(a.before)-Number(b.before)||methods.indexOf(a.method)-methods.indexOf(b.method));
  for(const t of records)row(body,[labels[t.method]+" · "+(t.before?"전":"후"),t.calls,sec(t.p95_us),t.before_ms["3000"]],t.method==="waiting");
}
const fields=["directWork","personalWork","publicWork"].map(el);
function merchant(){
  const raw=fields.map(f=>f.value.trim());
  const valid=raw.every(v=>/^[1-9][0-9]{0,14}$/.test(v));
  if(!valid){
    set("benefit","세 칸에 쉼표 없이 1~15자리 양의 정수를 넣으세요.");
    set("ten","");set("hundred","");return;
  }
  const [d,e,p]=raw.map(Number);
  set("benefit","현재 비용 차이 약 "+ratio(d,e+p)+" · 직접 "+fmt(d)+" → 선별 "+fmt(e+p));
  for(const [id,factor] of [["ten",10],["hundred",100]]){
    const available=Math.floor(d/factor)-e;
    const verdict=available<1?"개인 작업만으로 한도에 도달해 공개 작업을 줄여도 어렵습니다.":
        available>=p?"입력값이 목표를 충족합니다.":"공개 작업을 "+fmt(available)+" 이하로 줄여야 합니다.";
    set(id,factor+"배 목표 · "+verdict);
  }
}
function example(key){
  ["direct","private","public"].forEach((name,i)=>{fields[i].value=key?String(data.costs[name][key]):"";});
  merchant();
}
for(const f of fields)f.addEventListener("input",merchant);
for(const [id,key] of [["sqlExample","sql"],["cpuExample","cpu_us"],["clear",null]])el(id).addEventListener("click",()=>example(key));
merchant();
for(const [index,record] of data.rows.entries())el("case").add(new Option(record.label,String(index)));
for(const [field,label] of [["sql","SQL"],["cpu_us","PHP CPU"],["dispatches","내부 REST 호출"]]){
  const c=data.costs;
  row(el("baseline"),[label,ratio(...data.expected[field]),ratio(c.direct[field],c.private[field]+c.public[field])]);
}
for(const [id,fn] of [["case",timing],["deadline",timing],["groups",costs],["quiet",costs],["arrival",transport]])el(id).addEventListener("input",fn);
timing();costs();transport();
</script>
</body>
</html>
