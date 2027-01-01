<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>같은 상품을 다시 읽으면 새 가격이 보일까 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f6f7f3;color:#153343;font:16px/1.58 system-ui,"Noto Sans CJK KR",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1140px;margin:auto;padding:0 clamp(14px,4vw,46px) 38px}
header,.bar,.choices,.legend,.tabs,.move{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
header,.bar,.choices,.move{justify-content:space-between}
header{padding:18px 0 15px;border-bottom:1px solid #c7d3ce;color:#455e69;font-size:.9rem}
header b{font-size:1.18rem;letter-spacing:-.04em;color:#153343}
header b span,h1 span,.step{color:#006855}
h1,h2,h3,p,dl,dd{margin:0}
h1,h2,h3{line-height:1.34;letter-spacing:-.04em;text-wrap:balance}
h1{font-size:clamp(1.93rem,4.5vw,3.08rem);margin:.55em 0 .22em}
h2{font-size:clamp(1.32rem,2.6vw,1.65rem)}
h3{font-size:1.08rem}
.lead{max-width:84ch;color:#355364;font-size:1.04rem}
section{margin-top:27px}
.step{font-weight:750;font-size:.86rem;letter-spacing:.02em;margin-bottom:6px}
.minor,footer,.legend,dt,small{font-size:.9rem;color:#455e69}
.panel{background:white;border:1px solid #cbd9d3;border-radius:17px;padding:clamp(12px,2.2vw,22px);margin-top:14px}
button,select,input{cursor:pointer;font:inherit}
button,select{color:inherit;background:white;border:1px solid #a5b7b5;border-radius:9px;min-height:43px;max-width:100%;font-size:.93rem;font-weight:650;padding:7px 13px}
button:hover{background:#ebf6f1;border-color:#20725f}
button[aria-pressed=true]{color:white;background:#153a49;border-color:#153a49}
button:disabled{opacity:.45;cursor:default}
:focus-visible{outline:3px solid #b95812;outline-offset:3px}
.choices{margin-top:15px}
.tabs{gap:7px}
label{font-size:.94rem;font-weight:650}
select{margin-left:6px;font-weight:550}
#scope{font-weight:620;margin:0 0 16px}
.row{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(0,2.55fr) minmax(0,.59fr) minmax(0,.83fr) minmax(0,.93fr);gap:10px;align-items:center;border-bottom:1px solid #dee7e6;padding:13px 0}
.row>*{min-width:0;text-align:right}
.row>:first-child,.row>.line{text-align:left}
.row button{font-size:.94rem;padding:6px 10px;text-align:left;width:100%}
.row small{display:block;line-height:1.4;font-size:.81rem}
.heading{font-size:.85rem;font-weight:620;color:#47616c;padding:0 0 5px}
.outcome{font-weight:720}
.hit,.quiet{color:#006451}
.unknown,.miss,.wrong{color:#a33a0f}
.line{display:flex;height:26px;gap:2px}
.tick{display:block;flex:1;min-width:0;position:relative;background:#b6c7cd;border-radius:2px}
.tick:first-child{margin-right:4px}
.in{background:#04866c}
.stale{background:repeating-linear-gradient(155deg,#b24014 0 5px,#ffcdad 5px 7px)}
.tick.active:after{content:"";position:absolute;left:0;right:0;bottom:-5px;height:3px;background:#354eab}
.tick.selected{outline:2px solid #172f40;outline-offset:1px;z-index:1}
.legend{gap:7px 17px;margin:16px 0 8px}
.legend span{display:flex;align-items:center;gap:6px}
.legend .tick{width:13px;flex:none;height:13px;margin:0}
.legend .active{background:none;border-bottom:3px solid #354eab}
.legend .active:after{display:none}
.mobile{display:none}
#cue{background:#163b4b;color:white;border-radius:11px;padding:13px 16px;margin-top:13px}
#cue strong{color:#9ff1d4;margin-right:8px}
#policy{color:#365965;margin-top:7px}
.move{gap:5px 10px}
.move button{padding:6px 11px}
#readout{font-size:1.1rem;font-weight:750}
#timeline{margin:16px 8px 0}
input[type=range]{width:100%;accent-color:#006c5a;margin:6px 0 0;display:block;min-height:32px}
.scale{display:flex;justify-content:space-between;color:#47616c;font-size:.83rem}
dl{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin:16px 0}
dl div{background:#eff4f2;border-radius:10px;padding:12px 15px}
dt{font-weight:580}
dd{font-size:1.17rem;font-weight:750}
dd small{font-weight:450;display:block}
#notes{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px}
article{padding-top:13px;border-top:2px solid #355465}
article p{margin-top:7px}
#tools{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:13px 0}
#tools div{background:#e4edea;border-radius:9px;padding:10px 13px}
#tools b{display:block;color:#124d43}
footer{margin-top:23px;border-top:1px solid #c7d3ce;padding-top:13px}
@media(max-width:900px){
.row{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) minmax(0,1fr) minmax(0,1.1fr);gap:10px 6px;padding:13px 0 16px}
.row>.line{grid-column:1/-1;grid-row:2}
.heading>.line{display:none}
dl{grid-template-columns:repeat(2,minmax(0,1fr))}
#notes{grid-template-columns:1fr}
}
@media(max-width:590px){
header{font-size:.78rem}
.lead{font-size:.97rem}
.tabs{display:grid;width:100%;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.tabs button{padding:6px 2px;font-size:.85rem}
.row{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);font-size:.9rem}
.row button{font-size:.86rem;padding:6px 8px}
.row>.line{grid-row:3}
.row>.outcome{grid-row:1;grid-column:2}
.row>.requests{text-align:left}
.mobile{display:inline;font-size:.82rem}
.heading{display:none}
.line{gap:1px;height:21px}
.move{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
#readout{grid-row:1;grid-column:1/-1}
#timeline{margin:13px 0 0}
dl{grid-template-columns:1fr}
dl div{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 10px}
dd{text-align:right;font-size:1.02rem}
footer,.minor,.legend,dt,small{font-size:.85rem}
}
</style>
</head>
<body>
<main>
<header><b>Offer<span>Watch</span></b><span>WooCommerce · 가상 화면 실험</span></header>
<h1>할인이 시작됐는데 <span>왜 예전 가격이 보일까?</span></h1>
<p class="lead">배송비와 쿠폰을 반영한 금액이 10만 원 이하면 한 번만 알려 달라는 요청을 저장했습니다. 같은 브라우저가 같은 상품을 다시 읽을 때 판매자의 캐시 설정에 따라 무엇이 달라지는지 확인해 보세요.</p>
<noscript>이 보고서를 보려면 자바스크립트를 허용하세요.</noscript>
<section aria-labelledby="compare">
  <p class="step">01 &nbsp; 판매자 설정 비교</p>
  <h2 id="compare">저장된 가격과 새 가격, 브라우저는 어느 쪽을 봤을까?</h2>
  <div class="choices">
    <div class="tabs" role="group" aria-label="시험 매장">
      <button type="button" data-store="prompt">정상 진행</button>
      <button type="button" data-store="delayed">작업 지연</button>
      <button type="button" data-store="shipping">배송비 변동</button>
    </div>
    <label>상품 페이지<select id="format"><option value="0">일반 HTML</option><option value="1">HTML + JSON-LD</option></select></label>
  </div>
  <div class="panel">
    <p id="scope" aria-live="polite"></p>
    <div id="summary"></div>
    <div class="legend">
      <span><i class="tick"></i>일반가 일치</span>
      <span><i class="tick in"></i>할인가 일치</span>
      <span><i class="tick stale"></i>매장과 다름</span>
      <span><i class="tick active"></i>행사 구간</span>
    </div>
    <p class="minor">첫 칸은 행사 등록 전 조회입니다. 테두리는 선택한 회차를 가리킵니다. 이어지는 36칸은 조회 순서이며 칸 너비는 실제 경과 시간을 뜻하지 않습니다. 서버 요청 수와 전송량은 전체 상품 조회에 대한 값입니다. 장바구니 요청과 HTTP 헤더는 제외했습니다.</p>
    <p id="cue" aria-live="polite"></p>
  </div>
</section>
<section aria-labelledby="drill">
  <p class="step">02 &nbsp; 조회 한 건 살펴보기</p>
  <div class="bar"><h2 id="drill">저장된 가격을 언제 다시 확인했을까?</h2>
    <label>캐시 설정<select id="lane"></select></label>
  </div>
  <div class="panel">
    <div class="move">
      <button type="button" id="prev">이전 조회</button><label id="readout" for="index"></label><button type="button" id="next">다음 조회</button>
    </div>
    <div id="timeline">
      <div id="strip" class="line" aria-hidden="true"></div>
      <input type="range" id="index" min="0" max="36" step="1">
      <div class="scale"><span>사전 조회</span><span>18회</span><span>36회</span></div>
    </div>
    <div aria-live="polite">
      <dl>
        <div><dt>매장 상품가</dt><dd id="source"></dd></div>
        <div><dt>브라우저 상품가</dt><dd id="price"></dd></div>
        <div><dt>서버 응답</dt><dd id="status"></dd></div>
        <div><dt>장바구니 총액</dt><dd id="cart"></dd></div>
      </dl>
      <p id="explain"></p><p id="policy" class="minor"></p>
    </div>
  </div>
</section>
<section id="notes">
  <article><h3>브라우저 밖에서도 같은 결과가 나올까?</h3>
    <p>별도 실험에서 OpenClaw의 web_fetch 도구로 가상 상품을 읽었습니다. 아래 숫자는 도구 호출 중 판매자 서버에 실제로 요청이 도달한 횟수입니다.</p>
    <div id="tools"></div>
    <p class="minor">도구 자체에도 캐시가 있어 서버에서 저장을 금지해도 할인 전 가격이 남은 경우가 있었습니다. 이 실험은 다른 가상 상품을 썼고 화면 알림을 측정하지 않았습니다. 새 주소는 변경 사실과 주소를 받는 별도 경로가 필요합니다.</p>
  </article>
  <article><h3>결과를 해석할 때</h3>
    <p>동일한 시점에 수집한 시험 매장 상품가를 각 방식에 제공했습니다. 캐시 설정은 실험용 서버에서 정했습니다. 실제 쇼핑몰의 기본 동작은 설정에 따라 달라집니다.</p>
    <p>브라우저의 상품가가 조건에 들어오면 장바구니에서 쿠폰 1만 원과 배송비까지 확인했습니다. 알림이 한 번 기록되면 이후에도 상품 조회 비교를 이어갔습니다.</p>
    <p class="minor">주어진 조건에서 관찰한 개별 사례입니다. 첫 표시는 가상 화면에서 처음 확인한 시각으로, 실제 표시가 시작된 시각과 차이가 있을 수 있습니다. 고객에게 알림을 보내지 않았습니다.</p>
  </article>
</section>
<footer>OfferWatch 실험 보고서 · 모든 시각은 실험 기준점부터의 경과 시간입니다. 이 파일은 저장된 관측 기록만 읽으며 외부 서버에 접속하지 않습니다.</footer>
</main>
<script>
"use strict";
const DATA = __FRESH_DATA__;
const el = id => document.getElementById(id);
const make = (tag,text,cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const seconds = n => (n/1000).toFixed(3)+"초";
const num = n => n.toLocaleString("ko-KR");
const money = n => num(n)+"원";
const policies = [
  ["120초 저장","max-age=120","120초 동안 저장한 응답을 그대로 쓸 수 있습니다."],
  ["저장 안 함","no-store","응답을 저장하지 않도록 지시합니다."],
  ["본문으로 재검사","no-cache · ETag","매번 서버에 묻고 응답 본문 전체로 변경 여부를 판단합니다."],
  ["수정일로 재검사","no-cache · ETag","마지막 편집 시각만 비교합니다. 예약 할인이 시작돼도 편집 시각은 그대로일 수 있습니다."]
];
const outcomes = {hit:"제때 표시",miss:"표시 놓침",quiet:"정상 · 알림 없음",wrong:"잘못된 알림",unknown:"판정 보류"};
const modes = [...document.querySelectorAll("[data-store]")];
let store = "prompt";
const current = () => DATA.stores[store];
const keys = () => el("format").value==="0" ? "aceg" : "bdfh";
const lane = () => current().lanes[keys()[+el("lane").value]];
const inSale = r => r.ms>=current().start && r.ms<current().end;
const stale = r => r.price!==r.source;
const reads = rows => rows.filter(stale).length;
for (const [i,p] of policies.entries()) el("lane").add(new Option(p[0],String(i)));
for (const [key,label] of Object.entries({default:"기본 설정",noStore:"서버 no-store",off:"도구 캐시 끔",revision:"새 버전 주소"})) {
  const [count,total] = DATA.openclaw[key];
  const card = make("div",label);
  card.append(make("b",count+" / "+total+"회"));
  el("tools").append(card);
}
function strip(holder,rows){
  const cells=rows.map((r,i)=>{
    const t=make("i",undefined,"tick");
    if(stale(r)) t.classList.add("stale");
    else if(r.source<150000) t.classList.add("in");
    if(inSale(r)) t.classList.add("active");
    t.title=(i ? i+"회" : "사전 조회")+" · 매장 "+money(r.source)+" · 브라우저 "+money(r.price);
    return t;
  });
  holder.replaceChildren(...cells);
}
function card(id,title,sub) {
  el(id).replaceChildren(document.createTextNode(title),make("small",sub));
}
function detail() {
  const idx=+el("index").value, key=keys()[+el("lane").value], row=lane().rows[idx];
  for (const btn of el("summary").querySelectorAll("button")) btn.setAttribute("aria-pressed",String(btn.dataset.key===key));
  el("prev").disabled=idx===0;
  el("next").disabled=idx===36;
  el("readout").textContent=(idx ? idx+"회차" : "사전 조회")+" · "+seconds(row.ms);
  el("index").setAttribute("aria-valuetext",el("readout").textContent);
  for(const bar of document.querySelectorAll(".line:not(.empty)")) {
    bar.querySelector(".selected")?.classList.remove("selected");
    bar.children[idx].classList.add("selected");
  }
  card("source",money(row.source),"매장 공통 표본");
  card("price",money(row.price),stale(row) ? "매장과 다름" : "매장과 일치");
  card("status",row.status===null ? "캐시 사용" : "HTTP "+row.status,num(row.bytes)+" B 전송");
  card("cart",row.cart===null ? "조회 없음" : money(row.cart),row.cart===null ? "총액 미확인" : row.cart<=100000 ? "한도 이내" : "한도 초과");
  const status = row.status===null ? "서버에 묻지 않고 저장된 상품 정보를 사용했습니다." :
    row.status===304 ? "서버가 변경이 없다고 답해 저장된 본문을 다시 사용했습니다." :
    "서버가 상품 정보를 담은 본문을 전송했습니다.";
  el("explain").textContent=status+" "+(stale(row) ? "브라우저와 매장의 상품가가 달랐습니다." :
    "브라우저가 본 상품가는 매장 표본과 같았습니다.");
}
function pick() {
  const p=policies[+el("lane").value];
  el("policy").textContent=p[0]+" · "+p[2]+" 사전 조회를 포함한 37회 중 매장과 상품가가 다른 경우는 "+reads(lane().rows)+"회였습니다.";
  strip(el("strip"),lane().rows);
  detail();
}
function compare(reset) {
  const panel=current();
  for(const btn of modes) btn.setAttribute("aria-pressed",String(btn.dataset.store===store));
  el("scope").textContent="행사 "+seconds(panel.start)+"부터 "+seconds(panel.end)+" 전까지 · "+
    (panel.eligible ? "장바구니 총액이 한도 이내라 알림이 필요합니다." : "배송비를 반영하면 한도를 넘어 알림이 없어야 합니다.");
  const head=make("div",undefined,"row heading");
  for(const title of ["캐시 설정","조회별 가격 비교","서버 요청","전송 본문","화면 알림"]) head.append(make("span",title));
  head.children[1].className="line empty";
  el("summary").replaceChildren(head);
  for(const [i,key] of [...keys()].entries()){
    const v=panel.lanes[key], p=policies[i], count=reads(v.rows);
    const row=make("div",undefined,"row entry");
    row.dataset.lane=key;
    const select=make("button",p[0]);
    select.type="button";
    select.dataset.key=key;
    select.onclick=()=>{el("lane").value=String(i);pick();};
    const name=make("div");
    name.append(select,make("small",p[1]));
    const line=make("div",undefined,"line");
    line.setAttribute("role","img");
    line.setAttribute("aria-label",p[0]+" · 매장과 다른 상품가 "+count+"건");
    strip(line,v.rows);
    const requests=make("span",undefined,"requests");
    requests.append(make("span","서버 요청 ","mobile"),v.requests+"회");
    const bytes=make("span",undefined,"bytes");
    bytes.append(make("span","전송 ","mobile"),num(v.bytes)+" B");
    const outcome=make("span",outcomes[v.outcome],"outcome "+v.outcome);
    outcome.append(make("small",v.first===null ? "첫 표시 미관측" : "첫 표시 "+seconds(v.first)));
    row.append(name,line,requests,bytes,outcome);
    el("summary").append(row);
  }
  const pairs=["aceg","bdfh"].map(group=>[...group].map(k=>panel.lanes[k].outcome));
  const changed=pairs[0].filter((v,i)=>v!==pairs[1][i]).length;
  el("cue").replaceChildren(make("strong","일반 HTML과 JSON-LD 추가 비교"),
    "같은 캐시 설정 네 쌍 중 화면 판정이 달라진 쌍은 "+changed+"개입니다.");
  const full=panel.lanes[keys()[1]], checked=panel.lanes[keys()[2]];
  if(full.bytes>0 && full.requests===checked.requests){
    const share=(100*checked.bytes/full.bytes).toFixed(1);
    const stop=full.rows.findIndex(r=>r.cart===90000);
    if(stop>=0 && checked.rows[stop].cart===90000) {
      const size=v=>v.rows.slice(0,stop+1).reduce((a,r)=>a+r.bytes,0);
      el("cue").append(" 첫 한도 충족을 확인한 "+(stop+1)+"회까지 전송한 본문은 저장 안 함 "+num(size(full))+" B, 본문 재검사 "+num(size(checked))+" B입니다.");
    }
    el("cue").append(" 전체 "+full.requests+"회 동안 두 방식의 요청 수는 같았고, 본문 재검사로 전송한 본문 크기는 저장 안 함의 "+share+"%였습니다.");
  }
  if(reset){
    const rows=panel.lanes[keys()[0]].rows;
    const n=rows.findIndex(r=>inSale(r)&&stale(r));
    el("index").value=String(n>=0 ? n : Math.max(0,rows.findIndex(inSale)));
  }
  pick();
}
for(const btn of modes) btn.onclick=()=>{store=btn.dataset.store;compare(true);};
el("format").onchange=()=>compare(false);
el("lane").onchange=pick;
el("index").oninput=detail;
for(const [id,step] of [["prev",-1],["next",1]]) el(id).onclick=()=>{el("index").stepUp(step); detail();};
compare(true);
</script>
</body>
</html>
