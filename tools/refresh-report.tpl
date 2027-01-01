<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>가격표 갱신 비용 비교 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f0;color:#153344;font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1070px;padding:0 clamp(14px,4vw,42px) 36px;margin:auto}
header,.controls,.legend{display:flex;align-items:center;justify-content:space-between;gap:8px 18px;flex-wrap:wrap}
header{border-bottom:1px solid #cad8d4;padding:17px 0 14px;color:#436075;font-size:.88rem}
header b{font-size:1.18rem;color:#153344}
header span,.best strong{color:#006555}
h1,h2,p{margin:0}
h1,h2{letter-spacing:-.045em;line-height:1.3;text-wrap:balance}
h1{font-size:clamp(1.94rem,4.6vw,3.04rem);margin:26px 0 8px}
h2{font-size:1.42rem;margin:29px 0 6px}
p{color:#334f5d}
label{font-size:.92rem;font-weight:700;display:block;flex:1;min-width:min(190px,100%)}
select{width:100%;display:block;background:#fff;color:inherit;border:1px solid #90aba9;font:inherit;font-size:1rem;margin-top:4px;min-height:44px;padding:7px 12px;border-radius:9px;cursor:pointer}
select:hover{border-color:#006555}
:focus-visible{outline:3px solid #b8551b;outline-offset:3px}
.controls{margin:17px 0 14px;justify-content:flex-start}
.panel{background:#fff;border-radius:16px;overflow:hidden;border:1px solid #d0ded6}
.banner{background:#143c4e;color:#fff;display:grid;grid-template-columns:1fr auto;gap:2px 20px;align-items:center;padding:18px clamp(13px,2.5vw,25px)}
.banner p{color:#def4ed;font-size:.94rem}
.banner strong{font-size:1.3rem}
.banner b{grid-column:2;grid-row:1/3;color:#a2f1d0;font-size:clamp(1.5rem,3.4vw,2rem);letter-spacing:-.04em}
.content{padding:14px clamp(12px,2.4vw,23px)}
.legend{font-size:.86rem;color:#435c65;justify-content:flex-start}
.legend span:before{content:"";display:inline-block;width:13px;height:13px;background:#087664;border-radius:2px;vertical-align:-1px;margin-right:7px}
.legend span+span:before{background:#d79b42}
.line{display:grid;grid-template-columns:1.25fr 1.85fr .52fr .72fr;gap:5px 12px;align-items:center;padding:10px 0;border-bottom:1px solid #dbe3e1}
.line small{display:block;color:#486370;font-size:.83rem}
.line>:nth-child(n+3){text-align:right}
.best strong:after{content:" · 최소";font-size:.78rem}
.line svg{width:100%;height:15px;display:block;border-radius:3px;background:#e6eeeb}
.head{font-size:.86rem;color:#486370}
.hint,footer{font-size:.91rem;color:#486370;margin-top:12px}
.note{padding:14px 16px;background:#e4f1e9;border-radius:12px;color:#154d41;font-weight:650}
table{border-collapse:collapse;width:100%;background:#fff;text-align:right;margin:12px 0;font-size:.98rem}
td,th{padding:9px 13px;border-bottom:1px solid #d0ded6}
th:first-child{text-align:left}
thead{background:#e3eeea;color:#2e4e5c;font-size:.92rem}
footer{padding-top:14px;border-top:1px solid #cad8d4;margin-top:22px}
footer p+p{margin-top:7px}
@media(max-width:660px){
.line{grid-template-columns:1.6fr .55fr .8fr;font-size:.92rem;gap:5px 7px}
.line>:nth-child(2){grid-column:1/-1;grid-row:2}
.head>:nth-child(2){display:none}
.banner{grid-template-columns:1fr}
.banner b{grid-column:auto;grid-row:auto}
.line svg{height:10px}
.line small{font-size:.77rem}
td,th{padding:8px 5px;font-size:.84rem}
table{table-layout:fixed}
th:first-child{width:19%}
}
@media(max-width:380px){td,th{padding:7px 2px;font-size:.77rem}}
</style>
</head>
<body>
<main>
<header><b>Offer<span>Watch</span></b> 가격표 갱신 · 오프라인 모형</header>
<h1>가격이 바뀌면 얼마나 다시 받아야 할까?</h1>
<p>이미 가격표를 받은 에이전트가 다음 가격표를 한 번 확인합니다. 같은 상품 수에서 변경 패턴을 바꾸면 어떤 방식이 가장 적게 전송하는지 볼 수 있습니다.</p>
<div class="controls">
<label>이전 가격표 상품 수
<select id="size"><option value="100">100개</option><option value="1000">1,000개</option><option value="10000" selected>10,000개</option></select></label>
<label>변경 패턴
<select id="change">
<option value="unchanged">변경 없음</option>
<option value="one" selected>한 상품 가격 변경</option>
<option value="cluster">1% 변경 · 연속된 상품</option>
<option value="scattered">1% 변경 · 흩어진 상품</option>
<option value="ten_percent">10% 가격 변경</option>
<option value="half">50% 가격 변경</option>
<option value="all">전 상품 가격 변경</option>
<option value="withdraw">한 상품 목록에서 제외</option>
</select></label>
</div>
<div class="panel">
<div class="banner" role="status"><strong id="winner"></strong><p id="scope"></p><b id="minimum"></b></div>
<div class="content">
<div class="legend"><span>압축한 응답 본문</span><span>요청 및 응답 헤더 등</span></div>
<div class="line head" aria-hidden="true"><span>방식</span><span>총 전송량 · 같은 눈금</span><span>요청</span><span>바이트</span></div>
<div id="comparison"></div>
<p class="hint" id="insight"></p>
</div>
</div>
<h2>첫 다운로드를 포함하면 어떻게 달라질까?</h2>
<p>별도의 반복 실험입니다. 첫 조회에서 전체 가격표를 받고 이후 5초마다 상품 하나의 가격을 100원씩 올렸습니다. 총 360회까지 요청과 응답을 합산했습니다.</p>
<div class="controls">
<label>반복 실험 상품 수
<select id="series"><option value="100">100개</option><option value="10000" selected>10,000개</option></select></label>
</div>
<table aria-label="첫 조회부터 누적한 전송량, 단위 바이트">
<thead><tr><th scope="col">조회 수</th><th scope="col">조건부 전체</th><th scope="col">변경분</th><th scope="col">Zstd 사전</th></tr></thead>
<tbody id="timeline"></tbody>
</table>
<p class="note" id="loss" role="status"></p>
<p class="hint">모든 값은 바이트입니다. 변경분 복구 실험에서는 첫 다운로드 후 120번째 갱신 응답을 받은 다음 로컬에서 잃어버렸습니다. 다음 갱신에 기준이 맞지 않아 전체 가격표를 다시 받았습니다.</p>
<h2>보관된 상품 가격의 변동 패턴을 적용하면</h2>
<p>미국 가격 자료의 연속 관측 24쌍에서 매번 1만 개를 골라 가격이 오르거나 내린 위치와 다음 가격이 없는 위치만 가상 목록에 옮겼습니다. 각 쌍마다 첫 목록을 새로 받는 비용을 포함해 비교할 수 있습니다.</p>
<div class="controls"><label>합산 범위<select id="start"><option value="archive">갱신 24회</option><option value="cold">첫 목록 24회와 갱신 24회</option></select></label></div>
<table aria-label="변동 패턴 재생 24쌍의 합계"><thead><tr><th>조건부 전체</th><th>누락 시 전체</th><th>위치로 삭제</th><th>Zstd 사전</th></tr></thead><tbody><tr id="archive"></tr></tbody></table>
<p class="hint">처음에는 상품 하나가 빠져도 전체 가격표를 다시 보냈습니다. 개선판은 이전 목록에서 빠진 위치만 지정하고 나머지 상품의 ID와 SKU를 대조합니다. 관측 사이 가격이나 실제 품절 여부는 알 수 없습니다. 원래 관측 간격과 무관하게 20초 뒤 새로 조회해 직전 압축 사전이 유효하다고 가정했습니다.</p>
<h2>상품가가 같아도 결제액이 바뀐다면?</h2>
<p>1만 원 쿠폰을 반드시 쓰는 요청입니다. 쿠폰을 쓰지 않아도 된다면 10만 원 상품은 이미 한도 안에 들 수 있습니다. 가상 매장에서 배송비를 계산할 때 쿠폰을 반영하는 방식만 바꿨습니다. 각 시험에서 상품 100개의 가격표와 배송 설정을 28번 읽었습니다. 표시한 비용은 등록 후 구매자별로 장바구니 총액을 확인한 횟수입니다.</p>
<div class="controls">
<label>쿠폰 적용 전 상품가
<select id="item"><option value="100000">100,000원 · 총액 105,000원 → 90,000원</option><option value="99999">99,999원 · 총액 104,999원 유지</option></select></label>
<label>배송 조건 변경 신호
<select id="signal"><option value="terms">정상 수신</option><option value="lost">누락</option></select></label>
</div>
<table aria-label="가상 구매자의 장바구니 확인과 기록 시점">
<thead><tr><th>확인 방식</th><th>총액 확인</th><th>개인 수신함 기록</th></tr></thead>
<tbody id="shipping"></tbody>
</table>
<p class="hint">0번에 등록하고 1번에 가격이 내려갔습니다. 22번에 배송 조건이 바뀌었습니다. 주기 확인은 신호와 별개로 4회마다 실행합니다. 가상 에이전트의 로컬 기록이며 사용자 화면에 도착한 시각은 측정하지 않았습니다.</p>
<p class="note">별도 가상 매장에서 변경 번호를 매번 제공하자 22번에 번호나 장바구니 응답이 사라져도 23번에 복구했습니다. 22~26번 내내 번호가 사라지면 놓쳤습니다. 장바구니 응답을 받은 뒤에만 마지막 확인 번호를 저장했습니다.</p>
<h2>결제액을 두 번만 확인할 수 있다면?</h2>
<p>위 매장에서 확인한 네 가지 결제액으로 짧은 행사를 재구성한 모의실험입니다. 첫 번째 장바구니는 상품 가격이 내려간 1번에 확인합니다. 2~26번 중 언제 무료 배송이 시작될지 모르는 상황에서 남은 한 번을 언제 쓰면 좋을까요?</p>
<div class="controls">
<label>무료 배송 지속 횟수
<select id="duration"><option>1</option><option selected>2</option><option>3</option><option>4</option><option>5</option><option>10</option></select></label>
<label>이전 조건이 계속 보이는 횟수
<select id="gap"><option>0</option><option selected>1</option><option>2</option><option>5</option></select></label>
<label>다른 지역의 배송 조건
<select id="zone"><option value="same">변경 없음</option><option value="other">먼저 변경</option></select></label>
</div>
<p id="explain" class="note" role="status"></p>
<table aria-label="합성 행사 중 조건을 충족한 장바구니 확인 결과">
<thead><tr><th>확인 기준</th><th>성공 / 조합</th><th>성공률</th><th>평균 확인</th></tr></thead>
<tbody id="windows"></tbody>
</table>
<p class="hint">기간과 지연은 관측 횟수입니다. 첫 네 방식은 등록 뒤 장바구니를 두 번까지 확인합니다. 마지막 두 방식은 한도를 풀었습니다. 성공은 행사 중 10만 원 이하 결제액을 확인한 경우입니다. 평균 확인은 적격 경로당 횟수이며 공용 설정 조회는 따로 듭니다. 실제 알림 전송을 측정한 수치는 없습니다.</p>
<p class="hint">가능한 시작 시점마다 같은 시험을 합니다. 고정 시점은 가능한 25가지 선택을, 4회 주기는 4가지 시작 위치를 모두 조합합니다. 다른 지역이 먼저 바뀌면 2번에 그 변경이 발생하고 행사는 3번부터 시작할 수 있습니다. 배송 정보가 늦어도 장바구니는 최신 총액을 돌려준다고 가정합니다.</p>
<footer>
<p><b>방식별 차이</b> · 조건부 전체 조회는 내용이 같으면 본문을 생략합니다. 변경분 방식은 바뀐 행, 전체 가격·재고 값, 전체 목록 중 압축한 본문이 가장 작은 것을 보냅니다. Zstd 사전 방식은 직전 가격표를 압축 사전으로 사용합니다.</p>
<p>페이지별 확인은 구간마다 같은지 묻습니다. 색인 방식은 구간별 확인값이 담긴 색인을 먼저 보고 바뀐 구간만 다시 받습니다. 구간이 둘 이상일 때만 비교했습니다.</p>
<p><b>측정 범위</b> · 합성 가격표를 실제로 압축하고 HTTP/1.1 요청과 응답을 모형으로 계산했습니다. 사전 방식 외에는 gzip 수준 6을 썼습니다. 연결 설정과 장바구니 확인은 제외했습니다. 전송량만으로 서버 부하, 속도, 알림 도달률을 알 수 없습니다. 1만 개는 모형의 규모이며 WooCommerce 시험 플러그인은 최대 100개를 선택합니다.</p>
</footer>
</main>
<script>
"use strict";
const DATA = __REFRESH_DATA__;
const labels = {
  full:"항상 전체 · gzip",conditional:"조건부 전체",delta:"변경분",dictionary:"Zstd 사전",
  pages100:"페이지별 확인 · 100개",pages1000:"페이지별 확인 · 1,000개",
  directory100:"색인 · 100개",directory1000:"색인 · 1,000개"
};
const modes = {changes:"변경된 행",values:"전체 가격과 재고 값",full:"전체 목록"};
const $ = id=>document.getElementById(id);
const num = value=>value.toLocaleString("ko-KR");
const bytes = value=>num(value)+"바이트";
function add(parent,tag,text,cls=""){
  const e=document.createElement(tag);
  e.textContent=text;
  e.className=cls;
  parent.append(e);
  return e;
}
function bars(row,cost,maximum){
  const ns="http://www.w3.org/2000/svg";
  const bar=document.createElementNS(ns,"svg");
  bar.setAttribute("aria-hidden","true");
  for (const [start,width,color] of [[0,cost.body,"#087664"],[cost.body,cost.total-cost.body,"#d79b42"]]){
    const rect=document.createElementNS(ns,"rect");
    rect.setAttribute("x",(start/maximum*100)+"%");
    rect.setAttribute("width",(width/maximum*100)+"%");
    rect.setAttribute("height","100%");
    rect.setAttribute("fill",color);
    bar.append(rect);
  }
  row.append(bar);
}
function draw(){
  const sample=DATA.panels[$("size").value][$("change").value];
  const values=Object.entries(sample.costs).sort((a,b)=>a[1].total-b[1].total);
  const minimum=values[0][1].total;
  const maximum=values[values.length-1][1].total;
  const leaders=values.filter(([,v])=>v.total===minimum).map(([key])=>labels[key]);
  $("winner").textContent=leaders.join(" · ")+" 방식이 가장 적게 전송했습니다.";
  $("scope").textContent="가격 변경 "+num(sample.changes)+"개 · 목록 제외 "+num(sample.missing)+"개 · 갱신 1회";
  $("minimum").textContent=bytes(minimum);
  $("comparison").replaceChildren();
  for (const [name,c] of values){
    const row=add($("comparison"),"div","",c.total===minimum?"line best":"line");
    row.dataset.key=name;
    const label=add(row,"div","");
    add(label,"strong",labels[name]);
    add(label,"small","본문 "+num(c.body)+" · 기타 "+num(c.total-c.body));
    bars(row,c,maximum);
    add(row,"span",num(c.requests)+"회");
    add(row,"b",num(c.total));
  }
  const diff=sample.costs.conditional.total-sample.costs.delta.total;
  const effect=diff===0?"조건부 전체 조회와 전송량이 같습니다.":"조건부 전체 조회보다 "+bytes(Math.abs(diff))+(diff>0?" 적게":" 더 많이")+" 전송했습니다.";
  const mode=sample.changes+sample.missing===0?"빈 갱신 기록":modes[sample.mode];
  $("insight").textContent="변경분 방식의 응답은 "+mode+"입니다. "+effect;
}
function sequence(){
  const sample=DATA.periods[$("series").value];
  $("timeline").replaceChildren();
  for (const [n,cell] of Object.entries(sample.totals)){
    const row=add($("timeline"),"tr","");
    add(row,"th",n+"회").scope="row";
    for(const key of ["conditional","delta","dictionary"]) add(row,"td",num(cell[key]));
  }
  const base=sample.totals["360"].delta;
  $("loss").textContent="360회 누적 변경분 전송량은 "+bytes(base)+"입니다. 한 번 누락되면 전체 복구 비용을 포함해 "+bytes(sample.recovered)+"로 늘어납니다.";
}
for(const id of ["size","change"]) $(id).addEventListener("change",draw);
$("series").addEventListener("change",sequence);
function historyTotals(){
  $("archive").replaceChildren();
  const totals=DATA[$("start").value];
  for(const key of ["conditional","reset_on_missing","delta","dictionary"]) add($("archive"),"td",num(totals[key]));
}
$("start").addEventListener("change",historyTotals);
historyTotals();
function shipping(){
  const all=DATA.shipping[$("item").value], signal=$("signal").value;
  $("shipping").replaceChildren();
  for(const [key,title] of [["always","후보 매번"],["item_only","상품 변경"],[signal,"상품 또는 배송 변경"],[signal+"_periodic","변경과 주기 확인"]]){
    const line=add($("shipping"),"tr","");
    const result=all[key];
    add(line,"th",title).scope="row";
    add(line,"td",result.post_enrollment_carts+"회");
    const when=result.recorded_step;
    add(line,"td",when===null?($("item").value==="100000"?"기회 놓침":"정상 보류"):when+"번 관측");
  }
}
for (const id of ["item","signal"]) $(id).addEventListener("change",shipping);
function windows(){
  const other=$("zone").value==="other";
  const cell=DATA.windows.find(r=>r.unrelated===other&&r.duration===Number($("duration").value)&&r.missing===Number($("gap").value));
  const paths=cell.paths;
  const detail=cell.missing>=cell.duration?"새 배송 정보가 보일 때는 행사가 끝났습니다.":other?"다른 지역 변경에 두 번째 확인을 쓰면 정작 내 행사 때 확인할 수 없습니다.":cell.missing?"첫 신호를 놓쳐도 매번 현재 조건을 받으면 남은 시간에 확인할 수 있습니다.":"배송 조건이 바뀌는 시점에 즉시 확인할 수 있습니다.";
  $("explain").textContent="가능한 시작 시점 "+cell.starts+"개를 비교했습니다. "+detail;
  $("windows").replaceChildren();
  for(const [key,label] of [["fixed","고정 시점"],["pulse","일회 신호"],["revision","매장 전체 변경 번호"],["scoped","해당 지역 조건"],["periodic","4회 주기"],["always","매번 확인"]]){
    const row=add($("windows"),"tr","");
    const result=paths[key];
    add(row,"th",label).scope="row";
    add(row,"td",num(result.hits)+" / "+num(result.opportunities));
    add(row,"td",num(100*result.hits/result.opportunities)+"%");
    add(row,"td",num(result.positive_carts/result.opportunities)+"회");
  }
}
for(const id of ["duration","gap","zone"]) $(id).addEventListener("change",windows);
windows();
shipping();
draw();
sequence();
</script>
</body>
</html>
