<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>배송비와 할인 알림 점검 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f0;color:#153344;font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1050px;padding:0 clamp(14px,4vw,42px) 42px;margin:auto}
header,nav,.controls,.row{display:flex;align-items:center;gap:10px 18px;flex-wrap:wrap}
header{border-bottom:1px solid #cad8d4;padding:17px 0 14px;color:#436075;font-size:.88rem;justify-content:space-between}
header b{font-size:1.18rem;color:#153344}
header span,a{color:#006555}
nav{font-size:.94rem;margin:14px 0}
h1,h2,h3,p{margin:0}
h1,h2,h3{letter-spacing:-.045em;line-height:1.3;text-wrap:balance}
h1{font-size:clamp(1.95rem,4.7vw,3.1rem);margin:26px 0 8px}
h2{font-size:1.52rem;margin:32px 0 8px}
h3{font-size:1.1rem;margin:15px 0 5px}
p,small{color:#435c65}
label{font-size:.92rem;font-weight:700;display:block;flex:1;min-width:min(145px,100%)}
input,button,textarea,select{width:100%;display:block;background:#fff;color:inherit;border:1px solid #90aba9;font:inherit;font-size:1rem;min-height:44px;padding:7px 10px;border-radius:9px}
textarea{font-size:.9rem;min-height:180px;font-weight:400;resize:vertical;margin-top:5px}
input,select{margin-top:5px}
select,button{cursor:pointer}
button{width:auto}
button[aria-pressed=true],button.primary{background:#006454;color:white;border-color:#006454}
button:disabled{opacity:.55;cursor:default}
:focus-visible{outline:3px solid #b8551b;outline-offset:3px}
.controls{margin:16px 0;align-items:flex-end}
.row{gap:8px;margin:10px 0}
.panel{background:#fff;border-radius:16px;overflow:hidden;border:1px solid #d0ded6}
.grid{display:grid;grid-template-columns:1fr 1fr}
.grid section{padding:16px clamp(12px,2vw,22px)}
.grid p{font-size:.92rem}
.grid b{display:block;font-size:clamp(1.35rem,4vw,2.1rem);letter-spacing:-.03em}
.better{background:#153e4d;color:#fff}
.better b{color:#a2f1d0}
.better p{color:#def4ed}
.content{padding:14px clamp(12px,2vw,22px)}
.hint,footer{font-size:.91rem;color:#486370;margin-top:10px}
.note{padding:12px 15px;background:#e4f1e9;border-radius:10px;color:#154d41;font-weight:650}
.warn{background:#fae4ce;color:#7b3203}
#preview{font:inherit;color:#173c49;background:white;border-left:4px solid #00725d;padding:12px 16px}
table{border-collapse:collapse;width:100%;background:#fff;text-align:right;margin:12px 0;font-size:.96rem}
td,th{padding:9px 12px;border-bottom:1px solid #d0ded6}
th:first-child{text-align:left}
thead{background:#e3eeea;color:#2e4e5c;font-size:.92rem}
.good{color:#006454;font-weight:700}
.unknown{color:#853904;font-weight:700}
footer{padding-top:16px;border-top:1px solid #cad8d4;margin-top:26px}
@media(max-width:650px){th,td{padding:8px 4px;font-size:.84rem}table{table-layout:fixed}label{min-width:min(132px,100%)}.controls{gap:9px}.grid section{padding:10px}button{font-size:.92rem}}
</style>
</head>
<body>
<main>
<header><b>Offer<span>Watch</span></b> 매장 점검 · 오프라인</header>
<nav><a href="#check">결제액 계산</a><a href="#copy">안내문 만들기</a><a href="#screens">알림 확인</a><a href="#cost">매장 비용</a></nav>
<h1 id="check">가격은 그대로인데 할인이 생겼나요?</h1>
<p>무료 배송 기준을 쿠폰 적용 전과 후에 각각 계산해 보세요. 입력값은 이 화면에만 머뭅니다.</p>
<div class="controls" id="amounts">
<label>상품 가격 (원)<input id="price" inputmode="numeric" value="100000"></label>
<label>정액 쿠폰 (원)<input id="coupon" inputmode="numeric" value="10000"></label>
<label>무료 배송 기준 (원)<input id="minimum" inputmode="numeric" value="100000"></label>
<label>기본 배송비 (원)<input id="fee" inputmode="numeric" value="15000"></label>
<label>예시 알림 한도 (원)<input id="limit" inputmode="numeric" value="100000"></label>
</div>
<div class="row"><button id="minus">상품가 1원 내리기</button><button id="plus">1원 올리기</button><button id="reset">처음 값</button></div>
<div class="panel" aria-live="polite">
<div class="grid">
<section><strong>쿠폰 사용 · 적용 후 기준</strong><b id="after"></b><p id="feeAfter"></p></section>
<section class="better"><strong>쿠폰 사용 · 적용 전 기준</strong><b id="before"></b><p id="feeBefore"></p></section>
</div>
<div class="content">
<p id="outcome" class="note"></p>
<h3>쿠폰을 쓰지 않으면</h3>
<p id="noCoupon"></p>
<div class="controls"><label>사용자 요청<select id="couponPolicy"><option value="required">이 쿠폰을 써서 한도 이내</option><option value="optional">쿠폰 사용은 선택, 더 싼 방법 찾기</option></select></label></div>
<p id="strategy"></p>
<h3>상품가를 바꾸지 않아도 알림 조건을 새로 만족하는 구간</h3>
<strong id="range"></strong>
<p class="hint">기준을 ‘적용 후’에서 ‘적용 전’으로 바꿀 때의 상품가 범위입니다. 쿠폰을 써도 안 써도 되는 경우에는 두 경로 중 더 싼 쪽으로 비교합니다. 쿠폰을 전액 적용할 수 있는 상품 한 개, 정액 배송비 한 종류, 추가 세금과 수수료 없음, 재고 있음으로 가정합니다. 실제 결제 확인은 별도로 필요합니다.</p>
</div></div>
<h2 id="copy">공개 배송 안내문 만들기</h2>
<p>매장 설정과 일치하는 기준을 직접 선택하세요. 상품 가격, 쿠폰 금액, 예시 알림 한도는 문구에 넣지 않습니다.</p>
<div class="controls">
<label>배송 지역<select id="zone"><option>KR</option><option>JP</option></select></label>
<label>무료 배송 기준<select id="basis"><option value="after">쿠폰 적용 후</option><option value="before">쿠폰 적용 전</option></select></label>
</div>
<p id="preview"></p>
<div class="row"><button class="primary" id="save">안내문 저장 (.txt)</button><button id="clip">문구 복사</button><span role="status" id="copied"></span></div>
<p class="hint">지정한 국가 전체에 한 가지 배송 규칙만 적용될 때의 실험용 문구입니다. 지역별 추가 요금, 회원 전용 혜택 또는 상품별 예외가 있으면 방문자가 적용 조건을 확인할 수 있게 따로 안내하세요.</p>
<h2 id="verify">에이전트가 읽은 본문과 대조하기</h2>
<p>공개 상품의 추출 본문을 아래에 붙여 넣으세요. 상품 한 개의 원화 가격, 재고, 한국과 일본의 배송 요약 두 줄과 두 지역 설명이 있는 실험 양식만 지원합니다. 고객 정보는 넣지 마세요.</p>
<div class="row"><button id="example">정상 예시</button><button id="old">오래된 요약 예시</button><button id="clear">비우기</button></div>
<label>읽어 온 텍스트<textarea id="article" rows="7" spellcheck="false" autocomplete="off" autocapitalize="none"></textarea></label>
<p class="note" role="status" id="verdict"></p>
<p class="hint">금액과 쿠폰 기준이 같은지 확인합니다. 매장 설정과 문구가 모두 잘못됐을 수도 있습니다. 적용하려는 상품과 실제 장바구니에서 별도로 확인하세요.</p>
<h2 id="screens">행사가 끝나기 전에 알림이 보였나요?</h2>
<p>격리된 WooCommerce 매장에서 1만 원 쿠폰을 꼭 쓰는 구매자를 가정한 가상 화면 관측입니다. 위 계산기의 값과 별개입니다. 같은 문구에 기계가 읽는 정보만 추가한 두 쌍을 비교하세요.</p>
<div class="controls"><label>에이전트가 받은 자료<select id="channel"><option value="text">OpenClaw 추출 본문</option><option value="direct">HTML 원본</option></select></label><label>실험 선택<select id="case"></select></label></div>
<p id="description" class="note"></p>
<p id="effect" class="hint"></p>
<table aria-label="실험별 구매자 가상 화면 관측"><thead><tr><th>감지 기준</th><th>장바구니 확인</th><th>화면 결과</th><th>시작 후 표시</th></tr></thead><tbody id="episodes"></tbody></table>
<p class="hint">가상 매장에 배송 조건이 반영된 뒤 나타난 정확한 알림만 셉니다. 단위는 초입니다. 판독하지 못한 화면은 미확인으로 표시합니다. 모든 방식이 같은 간격으로 여섯 번 읽고, 등록 후 장바구니를 최대 두 번 확인합니다. 매번 확인하는 방식만 횟수 제한을 풀었습니다. 실제 구매자 기기의 도달률은 아직 모릅니다.</p>
<h2 id="cost">가격표를 공유하면 매장 비용이 어떻게 달라질까요?</h2>
<p>별도 매장에서 같은 상품을 관찰한 두 시험의 조회 비용입니다. 한 시험은 조건을 충족하고, 다른 시험은 끝까지 충족하지 않습니다. 최초 등록부터 각 28회까지 측정한 작업을 구매자 수에 따라 합산합니다.</p>
<div class="controls">
<label>각 시험의 구매자 수<select id="readers"><option>1</option><option>2</option><option selected>10</option><option>100</option></select></label>
<label>공개 목록 조회<select id="share"><option value="yes">공통으로 한 번</option><option value="no">각자 따로</option></select></label>
<label>공개 조회 종료<select id="stop"><option value="fixed">끝까지 유지</option><option value="on_demand">알림 성공 시 중단</option></select></label>
</div>
<table aria-label="매장 SQL 조회 및 PHP CPU 사용 합계 모형"><thead><tr><th>경로</th><th>매장 호출</th><th>SQL 조회</th><th>PHP CPU 초</th></tr></thead><tbody id="usage"></tbody></table>
<p class="hint">마지막 행은 정액 쿠폰을 꼭 쓰고 공개 조건이 모두 맞을 때의 추정입니다. 쿠폰을 안 쓸 수 있거나 알려지지 않은 요금이 있다면 결과가 달라집니다. 한 호출은 한 번의 PHP 실행입니다. 실제 처리 시간, 비용이나 동시 접속량을 예측하지 않습니다. 공개 목록을 공유하는 조건은 판매자가 같은 시점과 같은 상품의 공개 조회를 한 번에 처리할 때만 가능합니다. 개인별 장바구니는 공유하지 않습니다. 현재 플러그인은 응답을 캐시하지 않습니다.</p>
<footer>OfferWatch 연구 미리보기 · 네트워크 전송과 자동 게시 기능이 없습니다. 일반 문구, 기계용 정보, 결제 확인이 서로 다르면 매장 설정부터 다시 확인하세요.</footer>
</main>
<script>
"use strict";
const data=__DATA__;
const $=id=>document.getElementById(id);
const num=n=>n.toLocaleString("ko-KR");
const krw=n=>num(n)+"원";
const fields=["price","coupon","minimum","fee","limit"];
function value(id){
  const raw=$(id).value;
  return /^(?:0|[1-9][0-9]{0,8})$/.test(raw)?Number(raw):NaN;
}
function verifyArticle(text){
  if(text.length>16384) return null;
  const rows=text.split(/\r?\n/).filter(Boolean);
  if(rows.length!==6) return null;
  const head=/^(?:## )?([A-Za-z0-9][A-Za-z0-9_.-]{0,63}) · KRW ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})$/.exec(rows[0]);
  if(!head||!["재고 있음","In stock"].includes(rows[1])) return null;
  const zones=["KR","JP"].map((region,i)=>{
    const m=/^(KR|JP) 배송비 ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})원, 쿠폰 적용 (전|후) ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})원 이상 무료\.$/.exec(rows[2+i]);
    if(!m||region!==m[1]) return null;
    return {region,fee:m[2],basis:m[3]==="전",minimum:m[4]};
  });
  if(zones.includes(null)) return null;
  for(const [style,formats] of Object.entries(data.templates)){
    if(style.startsWith("ko")!==(rows[1]==="재고 있음")) continue;
    const valid=zones.every(z=>rows.slice(4).includes(formats[Number(z.basis)]
      .replace("REGION",z.region).replace("FEE",z.fee).replace("MINIMUM",z.minimum)));
    if(valid) return {sku:head[1],price:head[2],zones};
  }
  return null;
}
function checkText(){
  const view=$("verdict");
  const text=$("article").value;
  const result=verifyArticle(text);
  const zone=result?.zones.find(s=>s.region===$("zone").value);
  const match=zone&&zone.fee===num(value("fee"))&&zone.minimum===num(value("minimum"))&&
    zone.basis===($("basis").value==="before")&&result.price===num(value("price"));
  view.classList.toggle("warn",Boolean(text)&&!match);
  if(!text) view.textContent="정상 예시와 오래된 요약 예시를 번갈아 확인해 보세요.";
  else if(!result) view.textContent="보류 · 요약과 설명이 서로 다르거나 필수 정보가 빠졌습니다. 지원하는 본문 형식도 확인하세요.";
  else if(!match) view.textContent="보류 · 요약과 설명은 같지만 위에 입력한 상품가 또는 선택한 지역의 설정과 다릅니다.";
  else view.textContent="일치 · "+result.sku+" 상품의 두 지역 요약과 본문이 같습니다. 상품가와 "+zone.region+" 배송 기준도 입력값과 같습니다.";
}
$("article").oninput=checkText;
for(const [i,id] of ["example","old","clear"].entries()){
  $(id).onclick=()=>{ $("article").value=data.examples[i]||""; checkText(); };
}
function calculate(p,c,t,f,b){
  const net=p-c;
  const left=net+(net>=t?0:f);
  const right=net+(p>=t?0:f);
  const lo=Math.max(t,c+1,b+c-f+1);
  const hi=Math.min(t+c-1,b+c,999999999);
  return {left,right,lo,hi};
}
function update(){
  const numbers=fields.map(value);
  const [p,c,t,f,b]=numbers;
  $("copied").textContent="";
  checkText();
  const valid=numbers.every(Number.isInteger)&&Math.min(p,t,f,b)>0&&p>c;
  $("clip").disabled=$("save").disabled=!valid;
  $("outcome").classList.toggle("warn",!valid);
  if(!valid){
    for(const id of ["after","before","range","preview","feeAfter","feeBefore","noCoupon","strategy"]) $(id).textContent="—";
    $("outcome").textContent="쉼표 없이 9자리 이내의 양의 정수를 입력하세요. 쿠폰은 0원부터 상품가 미만까지 가능합니다.";
    return;
  }
  const calc=calculate(p,c,t,f,b);
  const optional=$("couponPolicy").value==="optional";
  const {left,right,hi}=calc;
  const lo=optional?Math.max(calc.lo,b+1):calc.lo;
  const none=p+(p>=t?0:f);
  $("noCoupon").textContent=krw(none)+" · "+(none<=b?"한도 이내":"한도 초과")+". "+(left>none?"쿠폰 적용 후 금액이 무료 배송 기준이면 쿠폰을 쓰는 쪽이 "+krw(left-none)+" 더 비쌉니다.":"이 조건에서 쿠폰을 쓰면 두 기준 모두 결제액이 늘지 않습니다.");
  $("noCoupon").classList.toggle("unknown",left>none);
  $("after").textContent=krw(left);
  $("before").textContent=krw(right);
  for (const [id,v] of [["feeBefore",right],["feeAfter",left]]){
    $(id).textContent="배송비 "+krw(v-p+c)+" · "+(v<=b?"한도 이내":"한도 초과");
  }
  const oldCost=optional?Math.min(none,left):left;
  const newCost=optional?Math.min(none,right):right;
  $("strategy").textContent="요청에 맞춰 확인할 결제액 · 적용 후 기준 "+krw(oldCost)+" → 적용 전 기준 "+krw(newCost)+(optional&&none<left?". 적용 후 기준이라면 쿠폰 없이 먼저 확인하세요.":".");
  $("outcome").textContent=oldCost>b&&newCost<=b?"기준만 바꾸면 한도 안에 들어옵니다. 결제액이 "+krw(oldCost-newCost)+" 줄어듭니다.":oldCost<=b?(optional&&none<left?"적용 후 기준에서는 쿠폰 없이 "+krw(none)+", 적용 전 기준에서는 쿠폰을 써서 "+krw(right)+"으로 둘 다 한도 이내입니다.":"두 방식 모두 한도 안에 들어옵니다."):"두 방식 모두 한도를 넘습니다.";
  $("range").textContent=lo>hi?"해당 구간 없음":krw(lo)+" ~ "+krw(hi);
  $("preview").textContent=$("zone").value+" 배송비 "+krw(f)+", 쿠폰 적용 "+($("basis").value==="before"?"전":"후")+" "+krw(t)+" 이상 무료.";
}
for(const id of [...fields,"zone","basis","couponPolicy"]) $(id).addEventListener("input",update);
for(const [button,step] of [["plus",1],["minus",-1]]) $(button).onclick=()=>{
  const n=value("price")+step;
  if(n>value("coupon")&&n<=999999999) $("price").value=String(n);
  update();
};
$("reset").onclick=()=>{
  for (const id of fields) $(id).value=$(id).defaultValue;
  $("zone").selectedIndex=$("basis").selectedIndex=$("couponPolicy").selectedIndex=0;
  update();
};
$("save").onclick=()=>{
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([$("preview").textContent+"\n"],{type:"text/plain;charset=utf-8"}));
  a.download="offerwatch-shipping-"+$("zone").value+".txt";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),500);
};
$("clip").onclick=async()=>{
  const s=$("preview").textContent;
  try { await navigator.clipboard.writeText(s); $("copied").textContent="복사했습니다."; }
  catch { $("copied").textContent="위 문구를 선택해 복사하세요."; }
};
function appendCells(parent,values){
  const row=parent.insertRow();
  values.forEach((v,i)=>{
    const cell=document.createElement(i===0?"th":"td");
    cell.textContent=v;
    if(i===0) cell.scope="row";
    row.append(cell);
  });
  return row;
}
const descriptions={
  stable:"일본 배송 조건이 먼저 바뀝니다. 한국 고객의 문구는 그대로입니다.",
  reword:"일본 조건을 바꾼 뒤 한국어 안내 표현을 바꿉니다. 한국의 실제 혜택은 이후에 시작합니다.",
  english:"일본 조건과 영어 안내 표현이 먼저 달라집니다. 한국의 실제 혜택은 이후에 시작합니다.",
  first_stale:"할인이 시작된 뒤 첫 조회에 이전 페이지가 한 번 더 보입니다.",
  all_stale:"할인 중에 두 번 모두 이전 페이지가 보입니다. 장바구니는 최신 상태입니다.",
  conflict:"화면의 배송 요약 한 줄을 이전 상태로 두었습니다. 요약과 설명을 함께 대조하는 경로는 보류합니다.",
  near_miss:"상품 가격이 99,999원입니다. 쿠폰 적용 전 가격도 기준에 1원 모자랍니다."
};
const names=["가격만","페이지 전체","지역 문구","지역 문구 + 구조화","전용 해석기","전용 해석기 + 구조화","매번 확인","예상 총액 + 실결제 확인"];
function show(){
  const viaText=$("channel").value==="text";
  const test=data[$("channel").value][Number($("case").value)];
  const labels=viaText?["가격만","페이지 전체","지역 문구","지역 문구 + 숨은 JSON","전용 해석기","요약과 본문 대조","매번 확인","요약으로 예상 후 확인"]:names;
  $("effect").textContent=viaText?"본문 추출 과정에서 숨은 JSON이 사라졌습니다. 요약은 페이지에 보이는 두 줄입니다. 종료 시각을 전달했지만 이 시험에서는 표시 시간 제한이 작동할 만큼 늦은 요청이 없었습니다.":"원본 HTML에 접근할 수 있는 조건입니다. 표시 시간은 0.75초입니다. 종료 시각 뒤에도 보인 알림은 따로 표시했습니다.";
  $("description").textContent=descriptions[test.case];
  $("episodes").replaceChildren();
  test.rows.forEach(([calls,status,time],i)=>{
    const label={hit:"제때 표시",quiet:"정상 보류",unknown:"미확인",linger:"종료 후 잔류",miss:"놓침"}[status]||"오류";
    const row=appendCells($("episodes"),[labels[i],calls+"회",label,time===null?"—":(time/1000).toFixed(2)]);
    row.cells[2].className=status==="unknown"?"unknown":status==="hit"?"good":"";
  });
}
function usage(){
  $("usage").replaceChildren();
  const n=Number($("readers").value);
  for(const [label,path] of Object.entries(data.cost[$("stop").value])){
    const total=k=>path.public[k]*($("share").value==="yes"?1:n)+path.private[k]*n;
    appendCells($("usage"),[label,num(total("calls")),num(total("sql")),(total("cpu_us")/1000000).toFixed(2)]);
  }
}
function chooseChannel(){
  const i=$("case").selectedIndex;
  $("case").replaceChildren();
  const list=data[$("channel").value];
  list.forEach((t,index)=>$("case").add(new Option(t.label,String(index))));
  $("case").selectedIndex=i>=0&&i<list.length?i:1;
  show();
}
$("channel").onchange=chooseChannel;
chooseChannel();
$("case").onchange=show;
for(const id of ["readers","share","stop"]) $(id).onchange=usage;
update();show();usage();
</script>
</body>
</html>
