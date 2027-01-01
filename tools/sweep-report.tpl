<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>100개 중 한 상품이 잠깐 할인한다면 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f2f5fc;color:#152846;font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
main{width:min(942px,96%);margin:auto;padding-block:2rem 4rem}
header{padding:1.4rem 1.6rem;border-radius:20px;background:#152846;color:#fff}
h1,h2,p{margin:.55rem 0}h1{font-size:clamp(1.8rem,4.8vw,2.65rem);line-height:1.23;letter-spacing:-.045em}
h2{font-size:1.3rem;line-height:1.45;letter-spacing:-.02em}
mark{background:#bdf2d8;color:#123f36;font:bold .84rem/1.5 ui-monospace,monospace;letter-spacing:.06em;border-radius:.35em;padding:.25em .6em}
header p{max-width:49rem;color:#e3eefe}header strong{color:#bdf2d8}
section{background:white;margin:1.2rem 0;border:1px solid #d8deeb;border-radius:18px;padding:clamp(.9rem,2.6vw,1.55rem)}
label,caption,th,summary{font-size:.91rem;font-weight:650}
select,input,button{color:#112946;font:inherit}
select,input{display:block;width:100%;padding:.75rem .6rem;border:1px solid #879ab0;border-radius:7px;background:white;margin:.32rem 0;font-size:1rem}
button,summary,select{cursor:pointer}
button{background:#e9f0fc;border:1px solid #ccdcf4;border-radius:8px;padding:.4rem .75rem}
:is(select,input,button,summary):focus-visible{outline:3px solid #315add;outline-offset:2px}
.choices{display:grid;grid-template-columns:1fr 1fr;gap:.8rem;margin:.9rem 0}
.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-block:1px solid #d7e0f0;padding:1rem 0;gap:.7rem}
.metrics div{border-left:3px solid #bfd0f4;padding-left:1rem}
.metrics b{display:block;font-size:1.55rem;font-weight:750}
small,.sub,footer{font-size:.9rem;color:#455d77}
#message,#verdict,#plan{background:#e8f5ef;padding:.85em 1em;border-radius:.6rem;margin:1rem 0;color:#134535}
#message.warn,#plan.warn{background:#fff1db;color:#713419}
#ticks{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:.48rem;margin:.9rem 0}
#ticks div{background:#f4f6fc;border-top:4px solid #b6c6e0;padding:.44rem .5rem;font-size:.86rem;border-radius:4px}
#ticks .sale{background:#e6f3ff;border-color:#2854be}
#ticks strong,#ticks span{display:block}
#ticks .sale b{color:#114ca5}
table{border-collapse:collapse;width:100%;margin:1rem 0;text-align:right;font-size:.95rem}
caption{text-align:left;margin-bottom:.35rem}
th,td{border-bottom:1px solid #e1e7ef;padding:.5rem .45rem}
th{color:#425873}
td:first-child,th:first-child{text-align:left}
tr.active{background:#e8f3ff;font-weight:650}
td button{font:inherit;background:none;padding:0;text-align:left;color:#184c9c;border:none;text-decoration:underline;text-underline-offset:3px}
summary{margin:.8rem 0}
.controls{display:flex;flex-wrap:wrap;gap:.4rem;margin:.6rem 0;font-size:.9rem}
#choice{font-size:1.5rem;color:#113e35}
#plan{display:flex;align-items:center;gap:1rem;flex-wrap:wrap}
#plans{font-size:.93rem}
footer{padding:0 .75rem}
@media(max-width:650px){
 main{padding-top:.7rem}header{padding:1rem}.metrics{grid-template-columns:1fr 1fr}.metrics div{padding-left:.55rem}.metrics b{font-size:1.3rem}.choices{grid-template-columns:1fr;gap:.35rem}
 table,td,th{font-size:.82rem}td,th{padding:.47rem .17rem}#compare td:first-child{max-width:7rem}
 #ticks{grid-template-columns:1fr;gap:.28rem}#ticks div{display:grid;grid-template-columns:1.15fr 1fr 1.25fr 1fr;border-top:none;border-left:4px solid #b6c6e0;font-size:.79rem;gap:.12rem;padding:.45rem .3rem}
 #wire th{max-width:4rem}#plan{gap:.3rem}
}
</style>
<main>
<header>
<mark>OFFERWATCH / 상품 100개</mark>
<h1>100개 중 한 상품이 잠깐 할인한다면?</h1>
<p>2.4초마다 공개 정보를 최대 10번 확인합니다. 행사 중에 주어진 두 차례의 기회로 100개를 다 살펴볼 수 있을까요?</p>
<p id="lead"></p>
</header>
<section>
<mark>01 / 실제 시계로 진행한 가상 매장 시험</mark>
<h2>어느 순서에서 할인을 놓쳤을까?</h2>
<div class="choices">
<label>할인 상품의 위치와 조건<select id="event"></select></label>
<label>에이전트의 조회 방식<select id="method"></select></label>
</div>
<div class="metrics" aria-live="polite">
<div><small>가상 화면</small><b id="status"></b></div>
<div><small>공개 요청 수</small><b id="gets"></b></div>
<div><small>왕복 바이트</small><b id="bytes"></b></div>
<div><small>개인 확인 수</small><b id="carts"></b></div>
</div>
<p id="message"></p>
<div id="ticks"></div>
<p class="sub" id="stats"></p>
<table><caption>같은 행사에서 비교하기 · 방식 이름을 누르세요</caption>
<thead><tr><th>방식</th><th>표시</th><th>요청</th><th>왕복 B</th><th>정상 10건<br>성공</th></tr></thead>
<tbody id="compare"></tbody></table>
<details><summary>읽은 상품 수와 전송량, 알림의 판정 기준</summary>
<p>100개를 감시하는 한 사람의 조건을 여덟 방식에 복제했습니다. 총 다섯 차례 중 파란색 두 차례가 행사입니다. 매장의 판매가를 15만 원에서 10만 원으로 바꾸고 개별 장바구니로 1만 원 쿠폰과 무료 배송을 확인합니다. 한도는 10만 원입니다.</p>
<p>한 개씩 읽을 때는 순서대로 매번 다음 열 개를 확인합니다. 마지막 방식만 요청 제한을 풀었습니다. 묶음은 한 번에 100개를 받습니다. 두 HTML 비교에서 보이는 내용은 같고 구조화 쪽은 상품별 JSON-LD가 더 있습니다. 가격표는 관측 시각을 본문 또는 별도 응답 헤더에 넣어 비교했습니다.</p>
<p>왕복 바이트는 로컬 HTTP/1.1 요청과 응답 헤더, gzip 본문의 합입니다. 감시 등록, 매장이 원본을 생성하는 비용, 개인별 결제 확인과 하위 네트워크 계층은 제외했습니다. 본문이 그대로인 304 응답도 요청으로 셉니다. 오래된 관측값은 제외합니다.</p>
<p>행사 안에 정확한 금액이 한 번 보이고 종료 뒤 남지 않아야 성공입니다. 화면을 충분히 관측할 수 없으면 미상으로 남깁니다. 철회와 한도 초과 시에는 무표시가 정상입니다. 실제 기기와 자발적 구매는 시험하지 않았습니다.</p>
</details>
</section>
<section>
<mark>02 / 후속 시험</mark>
<h2>상품 가격이 그대로인데 배송비만 내려간다면?</h2>
<p>처음에는 쿠폰 적용 후 금액이 10만 원보다 낮아 배송비가 붙었습니다. 다음 조회 때 무료 배송 기준이 바뀌면 총액은 105,000원에서 90,000원으로 내립니다. 두 응답에 같은 번호를 붙이면 새로운 결제액이 중복으로 처리될 수 있습니다.</p>
<label>같은 결제액을 확인한 경로<select id="again"></select></label>
<table><caption>별도 행사 6회 · 개인 결제액과 표시 결과</caption><thead><tr><th>견적 구분</th><th>첫 금액</th><th>다음 금액</th><th>화면</th></tr></thead><tbody id="retry"></tbody></table>
<p class="sub" id="retryNote"></p>
<p class="sub">25번째와 35번째에 상품을 둔 두 경우를 비교했습니다. 1개씩 읽는 제한 방식은 행사 중 둘 중 한 번만 이 상품을 읽습니다. 마지막 두 행은 변경이 없거나 철회한 경우의 대조군입니다. 대시는 확인을 건너뛴 경우입니다.</p>
</section>
<section>
<mark>03 / HTTP/2 전송 실측</mark>
<h2>관심 상품이 훨씬 적어도 묶는 편이 나을까?</h2>
<p>별도의 217개 합성 가격표를 한 연결에서 24차례 갱신했습니다. 관심 상품 수와 위치가 다르면 가장 효율적인 묶음도 달라집니다.</p>
<div class="choices">
<label>관심 상품의 분포<select id="portfolio">
<option value="sample1">1개</option><option value="sample8">흩어진 8개</option><option value="packed8">첫 8개</option><option value="sample32">흩어진 32개</option><option value="packed32">첫 32개</option><option value="sample217" selected>전체 217개</option>
</select></label>
<label>회차별 가격 변경 확률<select id="rate"><option value="1">1%</option><option value="10">10%</option><option value="100">100%</option></select></label>
</div>
<table id="wire"><caption>24회 합계 · 왕복량이 가장 작은 행을 표시합니다</caption><thead><tr><th>묶음</th><th>요청</th><th>304 응답</th><th>본문 B</th><th>왕복 B</th></tr></thead><tbody></tbody></table>
<p id="verdict" aria-live="polite"></p>
<p class="sub">초기 연결과 HTTP/2 프레임을 포함합니다. 암호화, 재접속과 결제 확인 비용은 빠져 있습니다. 여기서의 1회는 합성 가격표 한 시점이며 시간 간격은 재현하지 않았습니다.</p>
</section>
<section>
<mark>04 / 내 목록으로 계산</mark>
<h2>갱신 전에 묶음 크기 고르기</h2>
<p>실제 상품명이나 사용자 정보 없이 217개 목록에서 관심 상품이 몇 번째에 있는지만 넣어 보세요. 이 파일은 인터넷에 연결하지 않습니다.</p>
<label>상품 위치 · 1~217, 쉼표로 구분<input id="positions" type="text" value="1-8" maxlength="900" autocomplete="off" autocorrect="off" spellcheck="false"></label>
<div class="controls"><button id="load">위 실측 목록 넣기</button><button id="first">첫 32개</button><button id="spread">띄엄띄엄 8개</button></div>
<div id="plan" aria-live="polite"><span>추천 묶음 크기 <strong id="choice"></strong></span><span id="plans"></span></div>
<p class="sub">24회 갱신을 가정한 계산입니다. 새로 만든 조건 100개 중 81개에서 전송량이 가장 적은 묶음을 골랐고 4개에서는 개별 조회보다 더 많이 전송했습니다. 실제로 가장 저렴한 방식을 보장하지는 않습니다.</p>
<details><summary>선택 방법과 도입 전 확인 사항</summary>
<p>한 요청에 96바이트, 변경된 페이지 본문에 96바이트와 상품당 12바이트를 가정합니다. 변동 확률 0부터 100%까지 열 가지 조건에서 개별 조회보다 예상량이 큰 경우가 있는 묶음을 제외합니다. 남은 후보 중 조건별 최소량 대비 가장 불리한 비율이 작은 묶음을 고릅니다. 동률이면 작은 묶음을 씁니다.</p>
<p>상품 순서가 안정적이고 공개 범위, 가격 유효성, 시점이 같은 페이지에만 적용하세요. 상품이 빠지거나 페이지가 바뀌면 다시 확인합니다. 묶음을 공유해도 개인별 동의와 쿠폰, 배송료는 각각 확인해야 합니다.</p>
</details>
</section>
<footer>OfferWatch · 2026-12-26 · 로컬 연구용. 판매자 지연과 고객 기기 수신은 실제 매장 환경에서 별도로 검증해야 합니다.</footer>
</main>
<script>
"use strict";
const data=__SWEEP__;
const get=id=>document.getElementById(id);
const put=(id,v)=>{get(id).textContent=v};
const fmt=x=>x.toLocaleString("ko-KR");
const eventNames={live:"정상",fee:"배송비 추가",revoke:"철회",late:"한 차례 지연",blackout:"행사 내내 지연"};
const labels={item:"한 개씩 HTML",item_data:"한 개씩 + 구조화",grid:"묶음 HTML",grid_data:"묶음 + 구조화",api:"Store API 묶음",clock:"시각 포함 가격표",stable:"시각 분리 가격표",unlimited:"한 개씩 제한 해제"};
const series=data.events;
series.forEach((e,i)=>get("event").add(new Option((i+1)+"회 · "+e.position+"번째 · "+eventNames[e.kind],String(i))));
for(const [k,name] of Object.entries(labels))get("method").add(new Option(name,k));
const hits=k=>series.filter(e=>e.kind==="live"&&e.methods[k].result==="성공").length;
put("lead","정상 행사 10건에서 한 개씩 본 HTML은 "+hits("item")+"건, 묶음 HTML은 "+hits("grid")+"건에 정확한 알림이 표시됐습니다. 각각 구조화 정보를 더한 결과는 "+hits("item_data")+"건과 "+hits("grid_data")+"건입니다.");
function receipt(){
 const e=series[+get("event").value], k=get("method").value, a=e.methods[k];
 put("status",a.result);put("gets",a.gets);put("bytes",fmt(a.bytes));put("carts",a.carts);
 const detail=a.result==="미상"?"화면 표본이 불충분합니다.":a.result==="성공"?"행사 시작 "+fmt(a.first)+"ms 뒤 처음 관측했습니다.":e.kind==="fee"?"배송비가 붙어 총액이 한도를 넘습니다.":e.kind==="revoke"?"행사 시작 전에 알림 동의를 철회했습니다.":e.kind==="blackout"?"공개 가격이 끝까지 갱신되지 않았습니다.":a.result==="누락"?"행사 중에 최신 할인 가격을 확인하지 못했습니다.":"표시 기록을 다시 확인하세요.";
 put("message",detail+" 대조 장바구니의 총액은 "+fmt(e.total)+"원입니다.");
 get("message").className=["미상","누락","기타"].includes(a.result)?"warn":"";
 const ticks=get("ticks");ticks.replaceChildren();
 for(const [i,t] of a.trace.entries()){
  const card=document.createElement("div");if(t.active)card.className="sale";
  const cols=[[ "strong",(i+1)+"차 "+(t.active?"행사":"확인")],["span",t.items+"개 유효"],["b",t.stale?"발행 지연":t.candidate?"후보 발견":"후보 없음"],["span",t.price?fmt(t.price)+"원":"확인 생략"]];
  for(const [tag,v] of cols){const x=document.createElement(tag);x.textContent=v;card.append(x)}
  ticks.append(card);
 }
 put("stats","실제 행사 "+fmt(e.duration)+"ms · 304 응답 "+fmt(a.unchanged)+"회 · 본문 "+fmt(a.body)+"바이트 · 개인 확인은 결제액 조회입니다.");
 const table=get("compare");table.replaceChildren();
 for(const [code,name] of Object.entries(labels)){
  const x=e.methods[code], row=table.insertRow(), button=document.createElement("button");
  if(k===code){row.className="active";button.setAttribute("aria-current","true")}
  button.textContent=name;row.insertCell().append(button);
  button.onclick=()=>{get("method").value=code;receipt();get("method").focus()};
  for(const n of [x.result,fmt(x.gets),fmt(x.bytes),hits(code)+"/10"])row.insertCell().textContent=n;
 }
}
const widths=[1,8,32,217];
for(const [k,name] of Object.entries(labels))get("again").add(new Option(name,k));
get("again").value="stable";
function again(){
 const key=get("again").value,tbl=get("retry");
 const names={fixed_key:"번호 고정",per_quote:"견적별 번호",still_high:"무료 배송 불가",withdrawn:"두 번째 전 철회"};
 tbl.replaceChildren();let blocked=0,unchanged=0;
 for(const e of data.retries){
  const [a,b,state,result,count]=e.states[key],r=tbl.insertRow();
  for(const v of [names[e.kind]+" · "+e.position+"번",a===null?"—":fmt(a),b===null?"—":fmt(b),result])r.insertCell().textContent=v;
  if(state==="duplicate")blocked++;
  if(count)unchanged++;
 }
 put("retryNote","선택한 경로에서 두 번째 확인 때 304 응답이 있었던 행사는 "+unchanged+"회, 다음 결제액을 중복으로 처리한 경우는 "+blocked+"회입니다. 304는 공개 문서의 상태만 알려 줍니다.");
}
get("again").onchange=again;again();
function wire(){
 const tbl=get("wire").tBodies[0];tbl.replaceChildren();
 const lines=widths.map(w=>data.profiles[get("portfolio").value+".c"+get("rate").value+".w"+w]);
 const least=Math.min(...lines.map(x=>x.total_bytes));
 for(const [i,x] of lines.entries()){
  const r=tbl.insertRow();if(x.total_bytes===least)r.className="active";
  for(const v of [widths[i],x.requests,x.status304,x.body_bytes,x.total_bytes])r.insertCell().textContent=fmt(v);
 }
 const ratio=lines[0].total_bytes/least;
 put("verdict","이 실측에서는 "+widths[lines.findIndex(x=>x.total_bytes===least)]+"개씩 읽을 때 왕복량이 가장 작았습니다. "+(ratio===1?"개별 조회가 유리한 경우입니다.":"개별 조회에 비해 "+(100/ratio).toFixed(1)+"%의 데이터를 보냈습니다."));
}
function positions(s){
 if(!s||s.length>900)return [];
 const list=new Set();
 for(const token of s.split(",")){
  if(!/^[1-9]\d{0,2}(-[1-9]\d{0,2})?$/.test(token.trim()))return [];
  const [a,b]=token.trim().split("-").map(Number);
  if(a>217||(b!==undefined&&(a>=b||b>217)))return [];
  for(let i=a;i<=(b??a);i++){if(list.has(i-1))return [];list.add(i-1)}
 }
 return [...list];
}
function pages(items,w){
 return [...new Set(items.map(n=>n-n%w))].sort((a,b)=>a-b).map(n=>Math.min(w,217-n));
}
function choose(items){
 const grid=[0,1/256,1/128,1/64,1/32,1/16,1/8,1/4,1/2,1];
 const cost=widths.map(w=>grid.map(p=>pages(items,w).reduce((a,n)=>a+((96*24)+(96+12*n)*(1+23*(1-(1-p)**n))),0)));
 const floor=grid.map((_,i)=>Math.min(...cost.map(row=>row[i])));
 const worst=cost.map(row=>row.some((n,i)=>n>cost[0][i])?Infinity:Math.max(...row.map((n,i)=>n/floor[i])));
 return widths[worst.indexOf(Math.min(...worst))];
}
function plan(){
 const items=positions(get("positions").value);
 get("plan").className=items.length?"":"warn";
 get("positions").setAttribute("aria-invalid",String(items.length===0));
 if(!items.length){put("choice","—");put("plans","1~217을 중복 없이 입력하세요. 예시 1,3-5,217");return}
 const w=choose(items),count=pages(items,w).length;
 put("choice",w);
 put("plans","관심 상품 "+items.length+"개 · 회차당 "+count+"회 · 24회 합계 "+fmt(count*24)+"건 예상");
}
function fill(s){get("positions").value=s;plan()}
get("load").onclick=()=>fill(data.portfolios[get("portfolio").value].map(i=>i+1).join(","));
get("first").onclick=()=>fill("1-32");
get("spread").onclick=()=>fill(data.portfolios.sample8.map(i=>i+1).join(","));
get("positions").oninput=plan;
get("event").onchange=get("method").onchange=receipt;
get("portfolio").onchange=get("rate").onchange=wire;
receipt();wire();plan();
</script>
</html>
