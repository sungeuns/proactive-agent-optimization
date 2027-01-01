<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>할인 시각이 바뀌었다면 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f3f5f8;color:#142a48;font:16px/1.6 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1000px;width:94%;margin:30px auto}
header,section{margin:0 0 18px;padding:clamp(16px,3.5vw,35px);background:white;border-radius:20px;border:1px solid #d9e0ea}
header{background:#112c46;color:white;border-color:#112c46}
small{color:#93dfcd;font-weight:bold;letter-spacing:.1em}
h1,h2,p{margin:0 0 12px}h1{font-size:clamp(26px,4vw,42px);letter-spacing:-.04em;margin-top:12px;line-height:1.24}
h2{font-size:1.35rem;line-height:1.35}p{max-width:74ch}
select,button,textarea{font:inherit;max-width:100%;background:white;color:inherit;border:1px solid #8c9db1;border-radius:9px;padding:10px}
label{font-weight:650;display:block}
select,textarea{width:100%;display:block;margin:6px 0 12px}
button{cursor:pointer;font-weight:650;padding:9px 14px}button:hover{background:#e0f3f2}
#zip{background:#006454;color:white;border-color:#006454}
textarea{resize:vertical;font:14px/1.55 ui-monospace,monospace;min-height:140px;word-break:break-all}
:focus-visible{outline:3px solid #e59134;outline-offset:3px}
.pair,.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.stats{grid-template-columns:repeat(3,minmax(0,1fr));margin-bottom:16px}
.stats div{padding:14px;background:#eef5f6;color:#37516b;border-radius:11px;font-size:.93rem}
strong{color:#005d51}
.stats strong{display:block;font-size:1.26rem}
#score{font-size:1.4rem;margin:14px 0 6px}
#log{padding:0 0 0 20px}#log li{margin-bottom:5px}
.box{padding:14px 0 10px;margin:12px 0;border-block:1px solid #d4ddea}
.strip{display:grid;grid-template-columns:78px 1fr;gap:6px;align-items:center;font-size:.9rem;margin-bottom:6px}
.strip svg{width:100%;height:20px;background:#f2f5fa;border-radius:3px}
aside,summary{font-size:.92rem;color:#4a5f79}
summary{cursor:pointer;font-weight:700}
table{font-size:.94rem;width:100%;text-align:right;border-collapse:collapse;margin-bottom:12px}
td,th{padding:10px 5px;border-bottom:1px solid #d8e0ec}
th:first-child{text-align:left}tbody th{font-weight:500}
.focus{background:#e6f7f3;color:#004b40}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
#description{border-left:4px solid #b86d17;padding-left:10px}
@media(max-width:650px){.pair,.stats{grid-template-columns:minmax(0,1fr);gap:6px}.stats strong{font-size:1rem}.stats div{display:flex;align-items:center;justify-content:space-between;padding:9px;gap:6px}table{font-size:.84rem;table-layout:fixed}td,th{padding:9px 1px}th:first-child{width:32%}.strip{grid-template-columns:60px 1fr;font-size:.8rem}}
</style>
</head>
<body><main>
<header><small>OFFERWATCH　/　일정 정정 실험</small>
<h1>할인 시각이 바뀌면 알림도 따라갈까?</h1>
<p>에이전트가 처음 읽은 행사 시작은 7초였습니다. 매장이 일정을 다시 저장한 뒤 공개 공지를 읽는 방식에 따라 장바구니를 확인한 시각과 화면에 뜬 알림이 어떻게 달라졌는지 비교하세요.</p>
</header>
<section>
<h2>1. 매장이 일정을 바꾼 순간부터 보기</h2>
<label>실험<select id="panel"><option value="cases">첫 비교 · 15건</option><option value="reserve">두 번째 대기를 남기는 후속 비교 · 8건</option></select></label>
<div class="pair">
<label>행사<select id="case"></select></label>
<label>다시 읽는 방법<select id="lane"></select></label></div>
<p id="description"></p>
<div aria-live="polite">
<div class="stats">
<div>화면 판정<strong id="status"></strong></div>
<div>추가 요청 수<strong id="calls"></strong></div>
<div>장바구니 확인 · ms<strong id="cart"></strong></div>
</div>
<p id="summary"></p>
</div>
<div class="box" aria-label="기준점부터 18초까지 시간 순서">
<div class="strip">행사 기간<svg id="sale" aria-hidden="true"></svg></div>
<div class="strip">공지 변경<svg id="changes" aria-hidden="true"></svg></div>
<div class="strip">HTTP 요청<svg id="fetch" aria-hidden="true"></svg></div>
<div class="strip">결제 확인<svg id="checkout" aria-hidden="true"></svg></div>
<div class="strip">첫 표시<svg id="shown" aria-hidden="true"></svg></div>
<aside>왼쪽 0초부터 오른쪽 18초까지, 세로 눈금은 3초 간격입니다. 파란 막대는 요청이 열려 있던 시간으로 짧은 요청도 표시합니다.</aside>
</div>
<details open><summary>서버에서 돌아온 응답</summary><ol id="log"></ol></details>
<aside id="totals"></aside>
</section>
<section>
<h2>2. 같은 조회 기회에서 비교하기</h2>
<label>대상<select id="group"><option value="changed">시각이 변경된 적격 11건</option><option value="all">정시 포함 적격 12건</option><option value="single">한 번 변경 7건</option><option value="repeat">두세 번 변경 4건</option><option value="controls">배송비 초과, 철회, 매장 취소</option></select></label>
<table>
<thead><tr><th>방식</th><th id="metric">제때</th><th id="strict">엄격</th><th>미상</th><th>HTTP</th><th>결제 조회</th></tr></thead>
<tbody id="rows"></tbody>
</table>
<p id="outcome"></p>
<aside>제때는 종료 전에 정확히 한 번 표시됐다는 뜻입니다. 엄격 통과에는 종료 뒤 남은 알림도 없어야 합니다. 미상은 일부 화면을 판정할 수 없었던 경우로 분모에 포함했습니다. HTTP는 최초 1회를 뺀 요청 합계입니다. 결제 조회는 배송비와 쿠폰을 포함한 실제 장바구니 확인 횟수입니다.</aside>
</section>
<section>
<h2>3. 내 에이전트의 다음 확인 시각 채점하기</h2>
<p>가상 상품 Q의 정정, 취소, 재시작을 담은 12개 이력을 HTML 두 형식으로 연습합니다. 각 단계가 끝나면 에이전트가 다음 조회를 언제 예약했는지 적습니다. 예약이 없으면 null입니다.</p>
<div class="actions"><button id="zip">연습 ZIP 저장</button><button id="sample">도착순 예시</button><button id="reference">기준 답안</button></div>
<label for="trace">실습 기록 JSON</label>
<textarea id="trace" spellcheck="false" autocomplete="off" placeholder="연습 ZIP의 example.json을 붙여 넣거나 예시 버튼을 누르세요."></textarea>
<strong id="score" aria-live="polite"></strong><p id="error"></p>
<details><summary>실습 방법과 해석</summary><p>drill.json의 각 이력을 새 감시로 시작합니다. 같은 판매처, 시장, 상품이 맞는지 확인하고 최신 순번을 보존합니다. 같은 순번의 상충 공지는 보류하고 철회 뒤에는 다시 예약하지 않습니다. 아무 소식도 오지 않는 silent 단계에서는 기존 예약을 기억합니다. 주문이나 알림을 실행하지 마세요.</p><p>실습의 상품과 네 단계 시각만 사용하세요. 이 페이지에서 직접 채점하며 외부로 보내지 않습니다. 기준 답안을 넣어 얻은 점수는 실제 연동의 증거가 될 수 없습니다.</p></details>
<aside>일정 실습 점수와 화면 측정은 별개입니다. 모든 관측은 격리된 매장과 가상 화면에서 진행했습니다.</aside>
</section></main>
<script>
"use strict";
const data=__RECHECK__;
const el=id=>document.getElementById(id),put=(id,value)=>el(id).textContent=value;
const keys="abcdefgh",labels=["첫 공지 유지","시작 직전","두 번 조회","두 번 + Offer","변경 대기","대기 + Offer","1초 간격","늦은 접속"];
const how=["최초 공지를 유지합니다.","처음 예고한 시작 직전인 6.2초에 다시 읽습니다.","2.2초와 6.2초에 읽습니다.","같은 두 시각에 JSON-LD가 추가된 HTML을 읽습니다.","0.2초에 변경 대기를 시작합니다. 요청당 최대 6초씩 두 번입니다.","변경 대기 조건은 같고 JSON-LD가 추가된 HTML을 읽습니다.","0.2초부터 최대 열두 번 확인합니다.","5.2초에야 접속해 대기 요청을 최대 두 번 보냅니다."];
const types={four:"네 번 변경",stable:"정시",early:"앞당김",late:"연기",twice:"두 번 변경",three:"세 번 변경",revoked:"관심 철회",shipping:"배송비 초과",cancel:"매장 취소"};
const short=n=>(n/1000).toFixed(2)+"초";
let chosen,delayed;
const previous=Array.from(el("group").options);
function setup(){
 delayed=el("panel").value==="reserve";chosen=data[el("panel").value];
 el("case").replaceChildren();el("lane").replaceChildren();
 labels[2]=delayed?"대기 간격 확보":"두 번 조회";
 labels[3]=delayed?"간격 + Offer":"두 번 + Offer";
 el("group").replaceChildren(...(delayed?[new Option("후속 비교 8건","reserve")]:previous));
 el("group").selectedIndex=0;
 chosen.forEach((r,i)=>el("case").add(new Option((i+1)+". "+types[r.kind]+(r.kind==="cancel"?"":" · "+r.start/1000+"초 시작"),String(i+1))));
labels.forEach((s,i)=>el("lane").add(new Option(s,keys[i])));
el("case").value=delayed?"1":"10";el("lane").value=delayed?"c":"e";update();
}
function draw(id,segments,color){
 const svg=el(id);svg.replaceChildren();
 function bar(x,w,fill){const r=document.createElementNS("http://www.w3.org/2000/svg","rect");r.setAttribute("x",x/180+"%");r.setAttribute("width",w);r.setAttribute("y","2");r.setAttribute("height","16");r.setAttribute("fill",fill);svg.append(r)}
 for(let x=3000;x<18000;x+=3000)bar(x,"1","#c3cedd");
 for(const [x,y] of segments)bar(x,y!=null&&y-x>300?(y-x)/180+"%":"4",color);
}
function table(){
 const group=el("group").value,control=group==="controls";
 const list=delayed?chosen:chosen.filter((r,i)=>({changed:i>0&&i<12,all:i<12,single:i>0&&i<8,repeat:i>=8&&i<12,controls:i>=12})[group]);
 put("metric",control?"무표시":"제때");put("strict",control?"오표시":"엄격");
 el("rows").replaceChildren();
 labels.forEach((label,i)=>{
 const jobs=list.map(t=>t.jobs[i]),count=fn=>jobs.filter(fn).length,add=fn=>jobs.reduce((n,j)=>n+fn(j),0);
 const tr=el("rows").insertRow(),th=document.createElement("th");th.scope="row";th.textContent=label;tr.append(th);
 if(keys[i]===el("lane").value)tr.className="focus";
 [count(j=>j.status===(control?"quiet":"hit")),count(j=>control?j.first!==null:j.strict),count(j=>j.status==="unknown"),add(j=>j.reads.length),add(j=>j.cart.length)].forEach((v,k)=>tr.insertCell().textContent=k<2?v+"/"+list.length:String(v));
 });
 put("outcome",delayed?"앞 실험의 실패를 보고 만든 후속 사례입니다. 세 번 이상 수정된 일정은 요청 두 번만으로 복구하지 못할 수 있습니다.":control?"배송비를 더한 금액, 사용자 철회와 매장의 취소를 각각 확인합니다.":"변경 대기는 판매자 서버의 지원과 열린 연결이 필요합니다. HTTP 요청 수만으로 서버 사용량을 판단하기 어렵습니다.");
}
function update(){
 const r=chosen[+el("case").value-1],i=keys.indexOf(el("lane").value),j=r.jobs[i];
 put("status",j.status==="unknown"?"미상":j.strict?"성공":j.spill?"종료 후 잔류":j.status==="quiet"?"무표시":"실패");
 const policy=delayed&&(i===2||i===3)?"0.2초에 변경을 기다리고 다음 대기는 3.2초부터 허용합니다."+(i===3?" JSON-LD를 함께 읽습니다.":""):how[i];
 put("description",policy+" "+(r.changes.length?r.changes.map(([t,v])=>short(t)+"에 "+(v===null?"취소":short(v)+" 시작으로 변경")).join(", ")+".":"일정을 그대로 뒀습니다."));
 put("cart",j.cart.join(" · ")||"없음");put("calls",j.reads.length);
 put("summary",(r.kind==="cancel"?"매장에서 취소한 행사입니다.":"행사 "+short(r.start)+" ~ "+short(r.start+4000)+".")+(j.first===null?" 화면에 표시된 알림이 관측되지 않았습니다.":" 첫 표시 관측 "+short(j.first)+"."));
 draw("sale",r.kind==="cancel"?[]:[[r.start,r.start+4000]],"#00826e");draw("changes",r.changes.map(([t])=>[t]),"#af5807");
 draw("fetch",j.reads,"#4168bf");draw("checkout",j.cart.map(t=>[t]),"#394f75");draw("shown",j.first===null?[]:[[j.first]],"#007755");
 const list=el("log");list.replaceChildren();
 const log=text=>{const item=document.createElement("li");item.textContent=text;list.append(item)};
 log("최초 공지 · "+j.primed);
 for(const [a,b,status,time,bytes,used] of j.reads)log(short(b)+" 응답 · "+status+" · "+(status===304?"변경 없음":time||"취소")+" · "+bytes+" B"+(used?"":" · 종료 뒤 무시"));
 put("totals","추가 요청에 걸린 시간 합계 "+short(j.reads.reduce((s,[a,b])=>s+b-a,0))+" · 화면 표본 "+j.samples+"개. 304 응답은 기존 본문을 유지합니다.");
 table();
}
function score(){
 const raw=el("trace").value;
 put("score","");put("error","");
 if(!raw.trim())return;
 try{
 const ids=Object.keys(data.expected);
 if(raw.length>16384||raw.includes("\\")||raw.match(/"[\w.]+"\s*:/g)?.length!==ids.length)throw Error();
 const steps=JSON.parse(raw),allowed=new Set(Object.values(data.expected).flat());
 if(!steps||Array.isArray(steps)||Object.keys(steps).length!==ids.length)throw Error();
 const fail=[];
 for(const id of ids){
 const a=steps[id],b=data.expected[id];
 if(!Array.isArray(a)||a.length!==b.length)throw Error();
 a.forEach((x,i)=>{if(!allowed.has(x))throw Error();if(x!==b[i])fail.push(id+" "+(i+1)+"단계")});
 }
 const n=Object.values(data.expected).flat().length;
 put("score",(n-fail.length)+" / "+n+"단계 일치");
 put("error",fail.length?"먼저 확인할 차이 · "+fail.slice(0,3).join(", "):"기준 예약 시각과 일치합니다. 실기기 알림은 별도로 확인하세요.");
 }catch{put("error","이 실습용 JSON 이력 24개와 각 네 단계를 확인하세요.")}
}
el("trace").oninput=score;
for(const button of ["sample","reference"])el(button).onclick=()=>{el("trace").value=JSON.stringify(button==="sample"?data.example:data.expected,null,2);score()};
el("zip").onclick=()=>{const blob=new Blob([Uint8Array.from(atob(data.zip),x=>x.charCodeAt(0))],{type:"application/zip"});
 const a=document.createElement("a");a.download="OfferWatch-Changes.zip";a.href=URL.createObjectURL(blob);a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000)};
el("case").onchange=el("lane").onchange=update;el("group").onchange=table;el("panel").onchange=setup;setup();
</script></body>
</html>
