<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>한 번에 읽을 수 있는 상품 수 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f6f7f3;color:#153343;font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1080px;padding:0 clamp(14px,4vw,44px) 36px;margin:auto}
header,.controls,.line,.amount{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 14px}
header{padding:17px 0 14px;border-bottom:1px solid #cddbd5;color:#486371;font-size:.9rem}
header b{color:#153343;font-size:1.18rem}
header span,.amount output,.result,.status{color:#006753}
h1,h2,p,fieldset{margin:0}
h1,h2{line-height:1.3;letter-spacing:-.045em;text-wrap:balance}
h1{font-size:clamp(2rem,4.6vw,3.12rem);margin:.56em 0 .22em}
h2{font-size:1.4rem;margin:26px 0 7px}
p{color:#365262}
.controls{margin:19px 0 12px;gap:13px 24px}
label,legend{font-weight:650;font-size:.93rem}
fieldset{padding:0;border:none;min-width:0}
legend{padding:0 0 4px}
button,select{font:inherit;font-weight:600;color:inherit;background:white;border:1px solid #9db7b5;padding:7px 13px;min-height:43px;border-radius:9px;cursor:pointer;max-width:100%}
select{display:block;margin-top:4px}
button:hover{background:#e3f4ed}
button[aria-pressed=true]{color:white;background:#153c4c;border-color:#153c4c}
:focus-visible{outline:3px solid #b8551b;outline-offset:3px}
.panel{background:white;border:1px solid #cbd9d3;border-radius:18px;padding:clamp(13px,2.5vw,25px)}
.amount output{font-size:1.44rem;font-weight:750}
input{accent-color:#006753;width:100%;margin:0;min-height:32px;display:block;cursor:pointer}
.scale{font-size:.84rem;color:#4c6672;margin-top:-3px}
.row{display:grid;grid-template-columns:1.35fr 2fr .72fr .86fr;gap:12px;align-items:center;border-bottom:1px solid #d7e3df;padding:12px 0}
.row>*{min-width:0}
.row>:nth-child(n+3){text-align:right}
.row small{display:block;color:#4f6875;font-size:.86rem}
.head{font-size:.84rem;color:#4b636d;padding-bottom:5px}
.track{display:flex;gap:1px;height:22px;position:relative;margin-right:9px}
.track i{flex:1;background:#e2e9e7;position:relative}
.track i.ok{background:#087e6b}
.track i.mark:after{content:"";position:absolute;right:0;top:-4px;height:30px;border-right:3px solid #142d4c}
.track i.mark:before{content:"";position:absolute;right:-3px;top:-7px;border:5px solid transparent;border-top-color:#142d4c}
.status{font-weight:750}
.cut{color:#a3370e}
#summary{border-radius:11px;margin-top:16px;background:#173d4e;color:white;padding:14px 17px;font-weight:600}
.hint,footer{color:#46616e;font-size:.9rem;margin-top:10px}
table{border-collapse:collapse;width:100%;background:#fff;text-align:right;margin-top:10px}
td,th{border-bottom:1px solid #d1dfda;padding:10px 12px}
th:first-child{text-align:left}
thead{background:#e5efea;color:#2d4f59;font-size:.92rem}
footer{border-top:1px solid #cbd9d3;padding-top:15px;margin-top:22px}
footer p+p{margin-top:7px}
@media(max-width:660px){
.row{grid-template-columns:1.45fr .68fr .8fr;gap:6px 10px;font-size:.94rem}
.row>:nth-child(2){grid-row:2;grid-column:1/-1}
.head>:nth-child(2){display:none}
.track{margin:7px 4px;height:17px}
.track i.mark:after{height:25px}
th,td{padding:8px 4px;font-size:.84rem}
table{table-layout:fixed}
th:first-child{width:28%}
th:last-child{width:18%}
}
@media(max-width:420px){.track{gap:0}.row{font-size:.88rem}.row small{font-size:.8rem}button{font-size:.93rem}}
</style>
</head>
<body>
<main>
<header><b>Offer<span>Watch</span></b> OpenClaw 2026.12.12 · 오프라인 실험</header>
<h1>상품 몇 개까지 한 번에 읽을 수 있을까?</h1>
<p>같은 상품을 네 가지 방식으로 전달했습니다. 출력 한도와 상품 수를 바꿔 에이전트가 목록의 마지막 상품까지 읽었는지 확인하세요.</p>
<div class="controls">
<fieldset><legend>도구 출력 한도</legend>
<button data-limit="4096" aria-pressed="true">4,096자</button>
<button data-limit="20000" aria-pressed="false">20,000자</button></fieldset>
<label>가상 매장과 가격·재고 변경 시점
<select id="sample">
<option>매장 A · 변경 전</option><option>매장 A · 변경 후</option>
<option>매장 B · 변경 전</option><option>매장 B · 변경 후</option>
</select></label>
</div>
<div class="panel">
<div class="amount"><label for="size">한 번에 요청할 상품 수</label><output id="amount" for="size">100개</output></div>
<input type="range" min="1" max="100" value="100" id="size">
<div class="scale line"><span>1개</span><span>50개</span><span>100개</span></div>
<div class="row head" aria-hidden="true"><span>전달 방식</span><span>끝까지 읽은 구간</span><span>최대 개수</span><span>선택한 수량</span></div>
<div id="lanes"></div>
<p id="summary" role="status"></p>
<p class="hint">초록색 구간에서는 원본과 완전히 일치했습니다. 세로선은 선택한 상품 수입니다. 잘린 응답에서는 상품 일부가 보여도 전체 가격표를 검증할 수 없습니다. 100개가 이번 시험의 상한입니다.</p>
</div>
<h2>상품 100개일 때의 전송량과 서버 작업</h2>
<p>두 경로 모두 상품을 한 번에 조회합니다. 가격표는 매장에서 일반 응답을 읽고 필요한 값만 남기며, 공개 상태를 추가로 확인합니다.</p>
<table aria-label="상품 100개의 본문 크기와 서버 쿼리 횟수">
<thead><tr><th>출처</th><th>본문 바이트</th><th>gzip 바이트</th><th>SQL 횟수</th></tr></thead>
<tbody id="cost"></tbody>
</table>
<p class="hint">HTTP 헤더를 제외한 본문과 gzip 수준 6으로 압축한 크기입니다. 출력 글자 수에는 도구가 덧붙이는 문구도 포함됩니다.</p>
<h2>상품 코드가 길어지면 얼마나 들어갈까?</h2>
<p>매장 A의 변경 전 자료로 상품 코드와 ID만 바꿔 4,000회 더 읽었습니다. 위에서 고른 <b id="cap"></b> 한도에서 끝까지 읽은 최대 상품 수입니다.</p>
<table aria-label="코드 길이에 따른 최대 수량"><thead><tr><th>SKU 길이</th><th>ID 자릿수</th><th>기존 JSON</th><th>가격표 JSON</th><th>가격표 .txt</th></tr></thead><tbody id="widths"></tbody></table>
<h2>14초 안에 알림까지 도착했을까?</h2>
<p>별도 일회용 매장 세 곳에서 관심 상품을 등록한 뒤 할인을 예약했습니다. 아래 시간은 할인 시작부터 가상 화면에서 처음 확인하기까지 걸린 시간입니다. 위 조작과 독립된 관측값입니다.</p>
<table aria-label="화면에 표시된 시간"><thead><tr><th>읽기 방식</th><th>정상 작업</th><th>작업 지연</th><th>배송비 초과</th></tr></thead><tbody id="timed"></tbody></table>
<p class="hint">HTML과 JSON-LD는 상품 1개, 목록은 100개를 다뤘습니다. 앞 네 행은 직접 해석했고 아래 네 행은 OpenClaw를 거쳤습니다. 각 행사에서 모든 읽기가 끝난 뒤 장바구니를 조회해 개별 속도 비교에는 쓸 수 없습니다. 총액 한도는 10만 원이고 배송비가 붙은 총액은 104,999원입니다. 실사용자의 기기나 구매 여부는 측정하지 않았습니다.</p>
<footer>
<p><b>실험 방법</b> · 가상 상품 240개 중 처음에 할인 중인 상품이 48개인 매장 A와 160개인 매장 B에서 각각 100개를 선택했습니다. 변경 전후 응답에서 앞쪽 상품을 하나씩 늘려 총 3,200번 읽었습니다. 격리된 환경에서 도구의 결과 캐시를 끄고 재생했습니다.</p>
<p>Store API는 정가와 할인가 등도 제공합니다. 가격표는 ID, SKU, 현재가, 구매 가능 여부를 남깁니다. 이 도구는 JSON을 여러 줄로 펼칩니다. 텍스트 방식은 같은 내용을 한 줄로 전달합니다. Store API 텍스트는 비교를 위해 응답 유형만 바꾼 실험입니다. 플러그인은 실제로 .txt 주소를 제공합니다.</p>
<p>상품 코드 길이와 읽기 도구에 따라 한도가 달라집니다. 실제 매장 속도, 장바구니 총액과 알림 도착 여부는 이 비교로 판단할 수 없습니다.</p>
</footer>
</main>
<script>
"use strict";
const DATA = __PRICE_DATA__;
const $ = id=>document.getElementById(id);
const num = n=>n.toLocaleString("ko-KR");
const paths = [
  ["native","Store API","JSON"],
  ["native_text","Store API","텍스트 · 실험 대조군"],
  ["prices","판매자 가격표","JSON"],
  ["prices_text","판매자 가격표","텍스트 · .txt"]
];
function add(parent,tag,text,cls=""){
  const node=document.createElement(tag);
  node.textContent=text;
  node.className=cls;
  parent.append(node);
  return node;
}
const lanes=paths.map(([key,title,mode])=>{
  const row=add($("lanes"),"div","","row");
  row.id=key;
  const label=add(row,"div","");
  add(label,"b",title);
  add(label,"small",mode);
  const track=add(row,"div","","track");
  track.setAttribute("aria-hidden","true");
  const ticks=Array.from({length:100},()=>add(track,"i",""));
  const count=add(row,"b","","result");
  const cell=add(row,"div","");
  return {key,ticks,count,cell};
});
let limit=4096;
function draw(){
  const sample=DATA.samples[$("sample").selectedIndex];
  const n=Number($("size").value);
  $("amount").textContent=n+"개";
  const results=sample.limits[limit];
  let complete=0;
  for(const {key,ticks,count,cell} of lanes){
    const data=results[key], max=data.complete;
    const ok=n<=max;
    if(ok) complete++;
    count.textContent=max+"개";
    count.setAttribute("aria-label","완전히 읽은 최대 상품 수 "+max+"개");
    ticks.forEach((t,i)=>{t.className=(i<max?"ok ":"")+(i===n-1?"mark":"");});
    cell.replaceChildren();
    add(cell,"span",ok?"전체 읽음":"잘림",ok?"status":"status cut");
    add(cell,"small",num(data.lengths[n-1])+"자");
  }
  $("summary").textContent=num(limit)+"자 한도에서 "+n+"개 상품을 끝까지 읽은 방식은 4개 중 "+complete+"개입니다.";
  $("cap").textContent=num(limit)+"자";
  $("widths").replaceChildren();
  for(const [sku,digits,counts] of DATA.widths){
    const line=add($("widths"),"tr","");
    add(line,"th",sku+"자").scope="row";
    add(line,"td",digits);
    for(const key of ["native","prices","prices_text"]){
      const value=counts[limit][key];
      add(line,"td",value+"개",n>value?"cut":"");
    }
  }
  $("cost").replaceChildren();
  for(const [key,name] of [["native","Store API"],["prices","가격표"]]){
    const line=add($("cost"),"tr","");
    add(line,"th",name).scope="row";
    for(const col of ["bytes","gzip","queries"]) add(line,"td",num(sample[key][col]));
  }
}
const labels={html:"HTML",markup:"HTML + JSON-LD",native:"기존 API",prices:"가격표",
  native4096:"기존 API 4,096자",prices4096:"가격표 JSON 4,096자",
  prices_text4096:"가격표 .txt 4,096자",prices20000:"가격표 JSON 20,000자"};
for (const [arm,values] of DATA.outcomes){
  const line=add($("timed"),"tr","");
  add(line,"th",labels[arm]).scope="row";
  for(const v of values){
    add(line,"td",typeof v==="number"?(v/1000).toFixed(3)+"초":v==="quiet"?"표시 없음":"놓침",v==="miss"?"cut":"");
  }
}
for(const button of document.querySelectorAll("button")){
  button.addEventListener("click",()=>{
    limit=Number(button.dataset.limit);
    for(const b of document.querySelectorAll("button")) b.setAttribute("aria-pressed",String(b===button));
    draw();
  });
}
$("size").addEventListener("input",draw);
$("sample").addEventListener("change",draw);
draw();
</script>
</body>
</html>
