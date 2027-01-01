<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'sha256-__STYLE__'; script-src 'sha256-__SCRIPT__'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>내 배송비까지 맞아야 오는 알림 · OfferWatch</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f4ef;color:#132f35;font:16px/1.65 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1024px;margin:auto;padding:2.2rem 5% 4rem}header{border-top:4px solid #132f35;padding-top:1rem}h1,h2,p{margin:.65rem 0}h1{font-size:clamp(1.8rem,5vw,3.2rem);line-height:1.2;letter-spacing:-.05em}h2{font-size:1.35rem;line-height:1.4}small,.hint,footer{color:#4b6063;font-size:.9rem}
b.tag{font:700 .86rem ui-monospace,monospace;letter-spacing:.08em;color:#00634c}section{margin:1.6rem 0;background:white;padding:clamp(.8rem,3vw,1.6rem);border:1px solid #d9ded9;border-radius:18px}
.controls,.stats,.receipt{display:grid;gap:.7rem;grid-template-columns:repeat(3,minmax(0,1fr));margin:1.1rem 0}
select,button{font:inherit;color:inherit;cursor:pointer}select{display:block;border:1px solid #9badad;background:#fff;padding:.6rem .3rem;width:100%;border-radius:7px;margin-top:.35rem;font-size:.98rem}
label,th{font-size:.9rem;font-weight:650}select:focus-visible,button:focus-visible{outline:3px solid #255bbd;outline-offset:2px}
.stats{background:#133b42;color:#fff;padding:1.1rem;border-radius:12px}.stats span{display:block;color:#c8e9e5;font-size:.9rem}.stats strong{font-size:1.75rem}.stats div{text-align:center}
table{width:100%;font-size:.94rem;border-collapse:collapse;text-align:right}th,td{padding:.58rem .4rem;border-bottom:1px solid #dce1de}th:first-child,td:first-child{text-align:left}th{color:#3d5355}tr.active{background:#dbf6e9}
td button{background:none;border:none;padding:0;text-align:left;font-weight:650;text-decoration:underline;text-underline-offset:.23em}
.receipt{grid-template-columns:repeat(4,minmax(0,1fr));border-block:1px dashed #79928c;padding:.9rem 0}.receipt strong{display:block;font-size:1.15rem}
#story,#message{padding:.87rem 1rem;background:#e3f6ee;border-radius:10px}#message.warning{background:#fce9d9;color:#743315}
#badge{font-size:1.2rem}#status{font-weight:800}.hint{margin-top:.9rem}details{margin:.8rem 0}summary{cursor:pointer;font-weight:bold}footer{border-top:1px solid #b2bfba;padding-top:1rem}caption{text-align:left;font-weight:650;margin:.8em 0 .4em}
@media(max-width:690px){main{padding:1.2rem 3% 2rem}.controls{grid-template-columns:1fr}.receipt{grid-template-columns:1fr 1fr}.stats{gap:.3rem;padding:.8rem .3rem}.stats span{font-size:.78rem}.stats strong{font-size:1.35rem}th,td{font-size:.81rem;padding:.58rem .18rem}th{font-size:.77rem}#traffic th{max-width:4rem}small{font-size:.81rem}h2{font-size:1.17rem}}
</style>
<main>
<header>
<b class="tag">OFFERWATCH / 16개 감시 · 18회 행사</b>
<h1>무료 배송이 바뀌면 누가 알림을 놓칠까?</h1>
<p>같은 10만 원 상품이라도 쿠폰을 적용하는 순서에 따라 배송비가 15,000원 달라집니다. 일본으로 배송받는 P04의 한도는 104,999원입니다. 예고 때는 1원이 모자랐습니다.</p>
<p id="story">배송 조건이 바뀐 행사에서 예고대로 대상을 고르면 8건 중 5건만 표시됐습니다. 시작 직후 한 번 더 읽으면 8건 모두 제때 표시됐습니다. 두 방식 모두 HTML에 구조화 정보를 추가해도 성공 수가 같았습니다.</p>
<small>격리된 WooCommerce 매장과 가상 리눅스 화면에서 기록한 결과입니다. 이 파일은 외부로 연결하지 않습니다.</small>
</header>
<section>
<b class="tag">01 / 행사 기록</b>
<h2>내 조건에서 알림이 왔을까?</h2>
<div class="controls">
<label>행사 조건<select id="case"><option value="stable">배송 기준 유지</option><option value="flip" selected>배송 기준 변경</option><option value="sparse">대상자 한 명</option></select></label>
<label>조회 방식<select id="method">
<option value="individual">A · 개인별 조회</option><option value="shared">B · 공지만 공유</option><option value="forecast" selected>C · 예고로 선별</option><option value="forecast_data">D · 예고 + 구조화</option><option value="current">E · 시작 때 재확인</option><option value="current_data">F · 재확인 + 구조화</option></select></label>
<label>가상 사용자<select id="person"></select></label>
</div>
<div aria-live="polite">
<div id="badge"><span id="who"></span> · <span id="status"></span></div>
<div class="receipt"><div><small>내 한도</small><strong id="limit"></strong></div><div><small>공지로 계산</small><strong id="guess"></strong></div><div><small>실제 배송비</small><strong id="shipping"></strong></div><div><small>대조 장바구니</small><strong id="total"></strong></div></div>
<p id="message"></p>
<p id="trace" class="hint"></p>
</div>
<h2>16개 감시를 함께 보면</h2>
<div class="stats"><div><span>정확한 표시</span><strong id="hits"></strong></div><div><span>공개 조회</span><strong id="public"></strong></div><div><span>개인 확인</span><strong id="private"></strong></div></div>
<p class="hint" id="footprint"></p>
<table><caption>방식 이름을 누르면 같은 사람의 결과가 바뀝니다.</caption>
<thead><tr><th>방식</th><th>성공/대상</th><th>공개</th><th>개인</th><th>미상</th></tr></thead>
<tbody id="compare"></tbody></table>
<details><summary>조건과 판정 기준</summary>
<p>각 조건과 방식 조합을 한 번씩 실행했습니다. 시작 예고를 8초에서 4초로 앞당겼습니다. 모두 예고 정정을 확인했습니다. 배송 기준 변경 행사에서는 그 후 한국은 쿠폰 적용 후, 일본은 적용 전 금액으로 무료 배송을 정하도록 바뀌었습니다.</p>
<p>A와 B는 조회 전에 철회한 P13을 제외하고 모두 결제액을 확인합니다. C와 D는 마지막 예고로 계산합니다. E와 F는 행사가 시작된 직후 공지를 다시 검증합니다. D와 F에는 HTML 본문과 같은 내용의 구조화 정보가 있습니다. P14는 결제 확인 직후 철회했습니다.</p>
<p>지역과 쿠폰별로 별도 확인한 금액과 대조합니다. 유효한 감시에 정확한 금액이 5초 행사 안에 한 번 표시되고 종료 후 남지 않아야 성공입니다. 화면 표본이 불충분하면 미상으로 남깁니다. 적격이 아닌 감시는 무표시가 정상입니다.</p>
</details>
</section>
<section>
<b class="tag">02 / 비용 추정</b>
<h2>상품이 다르면 얼마나 묶어 읽을 수 있을까?</h2>
<p>2008년 의류몰의 클릭 165,474건에서 다른 상품을 본 뒤 처음 돌아온 모델을 세션당 하나씩 골랐습니다. 3,578개 세션이 아래 조건으로 참여한다고 가정해 비교해 보세요.</p>
<div class="controls">
<label>관심 유지 기간<select id="days"><option value="1">하루</option><option value="7">7일</option><option value="28" selected>28일</option></select></label>
<label>참여 확률<select id="rate"><option value="1">1%</option><option value="10" selected>10%</option><option value="100">100%</option></select></label>
<label>회차별 상품 변경 확률<select id="change"><option value="1" selected>1%</option><option value="10">10%</option><option value="100">100%</option></select></label>
</div>
<label><input type="checkbox" id="skip"> 양쪽 모두 상품 정보가 그대로면 본문을 생략할 수 있다고 가정하기</label>
<table id="traffic"><caption id="baseline"></caption>
<thead><tr><th>묶음 크기</th><th>조회 절감 배수</th><th id="full">전체 본문 전송량</th><th>변경분 활용 전송량</th></tr></thead><tbody id="costs"></tbody></table>
<p id="take" aria-live="polite"></p>
<p class="hint">배수는 기존 공개 요청 수를 묶은 요청 수로 나눈 값입니다. 전송량은 100%보다 낮을수록 적게 보냅니다. 최초 전체 1회와 갱신 23회의 합성 가격표를 gzip으로 압축했습니다. 개인별 결제 확인, HTTP 헤더, 처리 시간은 빠져 있습니다.</p>
<p class="hint">공개 조건과 조회 시점을 함께 쓸 수 있을 때의 추정치입니다. 클릭은 등록이나 알림 동의를 뜻하지 않습니다. 출처는 UCI Clickstream Data for Online Shopping, DOI 10.24432/C5QK7X입니다.</p>
</section>
<footer>2026-12-26 · 연구용 시제품. 실제 구매자 기기 수신과 매장의 반복 사용은 측정 전입니다. 판매자에게 개인의 한도와 쿠폰 정보를 전달하지 마세요. 공개 조건이 다르거나 개인별 응답이면 따로 확인하세요.</footer>
</main>
<script>
"use strict";
const data=__PERSONAL__;
const el=id=>document.getElementById(id), set=(id,v)=>{el(id).textContent=v};
const money=n=>n===null?"계산 안 함":n.toLocaleString("ko-KR")+"원";
const ratio=r=>r.hits+"/"+r.eligible;
const fields=["case","method","person"], prices=["days","rate","change"];
const person=el("person");
for(const k of Object.keys(data.trials.stable.individual.people))person.add(new Option(k,k));
person.value="P04";
function show(){
 const [scenario,method,key]=fields.map(id=>el(id).value);
 const rows=data.trials[scenario], r=rows[method], p=r.people[key];
 for(const id of ["limit","guess","shipping","total"])set(id,money(p[id]));
 for(const id of ["public","private"])set(id,r[id]);
 set("status",p.result);
 set("who",key+" · "+(p.country==="KR"?"한국":"일본")+" · "+(p.coupon?money(p.coupon)+" 쿠폰":"쿠폰 없음"));
 let reason;
 if(p.result==="미상")reason="판독할 수 없는 화면 표본이 있어 무표시로 단정할 수 없습니다.";
 else if(p.result==="기타")reason="정확한 표시 조건을 충족하지 못했습니다.";
 else if(key==="P13")reason="장바구니 확인 전에 감시를 철회했습니다.";
 else if(key==="P14")reason="장바구니 응답을 받은 직후, 표시를 결정하기 전에 철회했습니다.";
 else if(p.result==="누락")reason="공지로 계산한 값이 한도보다 "+money(p.guess-p.limit)+" 높아 장바구니 확인을 건너뛰었습니다. 대조 금액은 한도 안이었습니다. E 또는 F로 바꿔 비교하세요.";
 else if(p.eligible)reason="배송비를 합쳐도 한도 안입니다. 행사 시작 후 "+p.observed+"ms에 정확한 금액을 처음 관측했습니다.";
 else reason="배송비를 합친 금액이 한도보다 "+money(p.total-p.limit)+" 높습니다.";
 set("message",reason);
 el("message").className=["성공","무표시"].includes(p.result)?"":"warning";
 set("trace",(p.duration===null?"개인 확인 생략":"개인 확인 "+p.duration+"ms")+" · 화면 표본 "+p.samples+"개 · 대조 금액은 별도 장바구니에서 확인했습니다.");
 set("hits",ratio(r));
 set("footprint","공개 응답 본문 "+r.bytes.toLocaleString("ko-KR")+"바이트 · 304 응답 "+r.unchanged+"회 · 최초 등록 16회와 실험 대조용 6회를 빼고 센 값입니다.");
 const body=el("compare");body.replaceChildren();
 for(const opt of el("method").options){
  const row=body.insertRow(), rec=rows[opt.value], b=document.createElement("button");
  b.textContent=opt.text;b.onclick=()=>{el("method").value=opt.value;show();el("method").focus()};
  row.insertCell().append(b);
  if(method===opt.value){row.className="active";b.setAttribute("aria-current","true")}
  for(const v of [ratio(rec),rec.public,rec.private,rec.unknown])row.insertCell().textContent=v;
 }
}
function update(){
 const [d,p,c]=prices.map(id=>el(id).value), body=el("costs");
 body.replaceChildren();
 const percent=x=>(x*100).toFixed(1)+"%", skip=el("skip").checked;
 el("full").hidden=skip;
 set("baseline",skip?"상품 한 개씩 조회하면서 변경이 없을 때 본문을 생략하는 경우와 비교":"한 사람씩 상품 하나의 전체 본문을 읽는 경우와 비교");
 let best;
 for(const w of [1,8,32,217]){
  const [factor,full,patch,omitted]=data.costs[d+"."+w+".p"+p+".c"+c], row=body.insertRow(), delta=skip?omitted:patch;
  const cols=[w+"개",factor.toFixed(2)+"배",percent(delta)];
  if(!skip)cols.splice(2,0,percent(full));
  for(const v of cols)row.insertCell().textContent=v;
  if(!best||delta<best.delta)best={w,delta};
 }
 set("take","이 조건에서 변경분을 활용하면 본문 전송량이 가장 적은 묶음은 "+best.w+"개입니다. 개별 조회의 "+percent(best.delta)+"입니다. "+(skip?"묶음 안에서 한 상품만 바뀌어도 전체 묶음에 변경 응답을 보냅니다.":"매회 새 확인 시각을 전송합니다. 위 체크 상자를 눌러 갱신 방식에 따른 차이를 보세요."));
}
fields.forEach(id=>el(id).onchange=show);
[...prices,"skip"].forEach(id=>el(id).onchange=update);
show();update();
</script>
</html>
