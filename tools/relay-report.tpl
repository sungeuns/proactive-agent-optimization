<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>세 번의 기회 · OfferWatch</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f2;color:#163034;font:16px/1.58 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1120px;padding:0 clamp(14px,4vw,44px) 40px;margin:auto}header,.flex,.pair,.controls,.costs{display:flex;gap:15px;align-items:center;justify-content:space-between;flex-wrap:wrap}
header{border-bottom:1px solid #c7d5d3;padding:20px 0;font-size:14px;color:#455e62}header strong{color:#005c51;font-size:18px}
h1,h2,h3,p{margin:0}h1,h2,h3{line-height:1.32;letter-spacing:-.04em}h1{font-size:clamp(28px,4vw,45px);margin:30px 0 8px}h2{font-size:clamp(20px,3vw,26px)}h3{font-size:16px}p{max-width:80ch}section{margin:23px 0;background:white;padding:clamp(14px,2.5vw,26px);border-radius:16px;border:1px solid #d4dedc}
small,.note{font-size:14px;color:#455e62}.note{margin-top:10px}.eyebrow{display:block;color:#006555;font-size:13px;font-weight:800;margin-bottom:6px}label{display:block;font-size:14px;font-weight:600;color:#355152}
select,button,input{font:inherit;color:#153435;min-height:42px;border:1px solid #95aca9;background:white;border-radius:8px;margin-top:4px;padding:6px 9px;max-width:100%}
button{cursor:pointer;padding-inline:13px;background:#ecf6f0;color:#08554b;font-weight:700}
button:hover{background:#d4ede2}select{display:block;width:100%}input{width:100px;display:block}
:focus-visible{outline:3px solid #d47d32;outline-offset:2px}.controls{justify-content:start;align-items:end;margin:14px 0;gap:10px}.controls label{flex:1;min-width:min(150px,100%);max-width:100%}
.costs{align-items:end;justify-content:start;gap:14px;margin:16px 0}.costs label{max-width:100%}.pair{gap:12px;align-items:stretch}.card{border-radius:12px;padding:18px;flex:1 1 260px;min-width:0;border-left:4px solid #3668a0;background:#f1f5fc}.card:last-child{background:#edf7ef;border-color:#007558}
.big{font-size:30px;line-height:1.45;font-weight:750;letter-spacing:-.04em}.big span{font-size:15px}.card p{font-size:14px;margin-top:4px}meter{width:100%;display:block;height:14px;accent-color:#007558}
#diff{background:#12383b;border-radius:9px;margin-top:13px;padding:14px;color:#f2fff6;max-width:none;font-weight:650}#diff.bad{background:#833810}
.timeline{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:4px;margin:6px 0 16px}.tick{display:flex;align-items:center;flex-direction:column;gap:3px;min-width:0;border-radius:5px;padding:7px 0;background:#f0f3f4;font-size:13px;font-weight:700}.tick span{font-size:11px;color:#536b6f;font-weight:400}.tick.good{color:#074a3d;background:#c7efda}.tick.check{background:#f7e6c6;color:#7e4407}.tick.mark{background:#dbe8fa;color:#143a81}
details{border-top:1px solid #d4dedc;margin-top:16px;padding-top:12px}summary{cursor:pointer;font-weight:650;min-height:35px}summary::marker{color:#087561}li{margin-bottom:6px}.trace{margin-top:15px}#caseInfo{margin-bottom:14px}.trace b{font-weight:600}
@media(max-width:620px){.timeline{grid-template-columns:repeat(6,minmax(0,1fr))}.controls label{flex:1 1 100%}.card{padding:12px}.costs{gap:10px}.costs label{font-size:13px;flex:1 1 85px}.costs input{width:100%}header{gap:4px}section{margin:16px 0}}
</style>
</head><body><main>
<header><strong>OfferWatch　/　실험실</strong><span>오프라인 · 임시 매장 · 가상 화면 168개</span></header>
<h1>할인을 찾을 기회가 세 번이라면</h1>
<p>페이지 열기, 매장 소식 구독, 결제액 확인을 각각 한 번으로 셌습니다. 같은 2초 할인에서 어떤 방식을 쓸지 비교하세요. 결제액은 배송비와 쿠폰을 반영해 10만 원 이하여야 합니다.</p>
<section>
<span class="eyebrow">01　비용과 효과</span><h2>어디에 확인 기회를 쓸까요?</h2>
<div class="controls">
<label>비교 대상<select id="group"><option value="all">전체 21건</option><option value="normal">변경 없는 일정</option><option value="edits">예약 정정과 추가</option><option value="delivery">배송비와 무관한 변경</option><option value="lost">신호 유실</option><option value="safe">알리면 안 되는 경우</option></select></label>
<label>방식 A<select id="armA"></select></label><label>방식 B<select id="armB"></select></label>
</div>
<div class="controls"><button id="markup">구조화 데이터만 추가</button><button id="fee">배송비만 변경</button><button id="missing">시작 신호 유실</button><button id="reset">초기화</button></div>
<p class="note">아래 숫자는 사용자가 정하는 상대 비용입니다. 구독에는 연결 유지비까지 포함해 보세요. 비용을 바꿔도 관측 결과는 그대로입니다.</p>
<div class="costs"><label>페이지 한 번<input id="page" type="number" min="0" max="10000" step="0.1" value="1"></label><label>결제액 한 번<input id="cart" type="number" min="0" max="10000" step="0.1" value="1"></label><label>구독 한 번<input id="open" type="number" min="0" max="10000" step="0.1" value="1"></label></div>
<div class="pair"><article id="a" class="card"></article><article id="b" class="card"></article></div>
<p id="diff" role="status"></p>
<p class="note">기한 안에 정확한 금액을 한 번 표시하고 이후 표본에 남지 않아야 성공입니다. 화면 표본에 문제가 있으면 미확정으로 두며 성공에서 뺍니다. 억제 대상은 별도로 셉니다. 본문은 공개 문서와 변경 신호·유지용 주석만 합산합니다. 개인 장바구니, 헤더, 판매자의 매초 관측 비용은 본문 크기에 들어가지 않습니다.</p>
</section>
<section>
<span class="eyebrow">02　한 건씩 다시 보기</span><h2>같은 상품을 언제 확인했나요?</h2>
<div class="controls"><label>관측 사례<select id="case"></select></label></div>
<p id="caseInfo"></p>
<div id="line"></div>
<p class="note">윗줄은 기준 시각부터 흐른 초, 아랫줄은 천 원 단위의 실제 결제액입니다. 문서는 페이지 확인, 제외는 높은 공개가로 건너뜀, 보류는 8초 확인을 위해 남긴 기회입니다. 점은 결제액을 읽지 않은 시점입니다. 판매자 대조 금액은 채점에만 사용했습니다.</p>
<details><summary>비교 방법과 도입 조건</summary><ul>
<li>HTML 두 경로는 4초와 9초에 확인하고 가격이 낮으면 결제액을 봅니다. 직접 확인은 2·6·10초, 예정 시각 활용은 등록 때 승인된 시작 시각과 2·10초를 씁니다. 겹치거나 없으면 6초를 추가합니다.</li>
<li>나머지는 구독 한 번과 결제액 두 번까지입니다. 상품 번호는 가격 변경만, 배송 변경 포함은 배송 조건에도 반응합니다. 공개 가격 포함은 쿠폰을 빼도 비싸면 확인하지 않습니다. 8초 확인 유지는 그 전까지 한 번만 쓰고 남긴 기회를 8초에 씁니다.</li>
<li>가격은 임시 WooCommerce의 결과입니다. 1초마다 상품과 배송 설정을 읽어 신호를 만들었습니다. 비용 비교에는 판매자의 관측, 재접속, 운영 인건비가 추가로 필요합니다. 250ms 가상 표시를 사람이 읽었다고 가정하지 않습니다.</li>
</ul></details>
</section>
<footer class="note">네트워크와 저장소를 사용하지 않습니다. 실제 알림이나 구매를 만들지 않습니다.</footer>
</main><script>
"use strict";
const model=__DATA__;
const $=id=>document.getElementById(id);
const node=(tag,txt,cls)=>{const el=document.createElement(tag);if(txt!==undefined)el.textContent=txt;if(cls)el.className=cls;return el;};
const fmt=n=>n.toLocaleString("ko-KR",{maximumFractionDigits:2});
for(const id of ["armA","armB"]) model.names.forEach((v,i)=>$(id).add(new Option(v,i)));
const groups={normal:["normal"],edits:["earlier","later","added"],delivery:["delivery","noise"],lost:["lost"],safe:["revoke","cancel","paid"]};
function indices(){return [Number($("armA").value),Number($("armB").value)];}
function names(t){return [t.title,t.planned===null?"일정 없음":t.planned+"초 예정",t.actual===null?"취소":t.actual+"초 시작"].join(" · ");}
function refresh(reset){
 const g=$("group").value;
 const rows=model.rows.filter(t=>g==="all"||groups[g].includes(t.kind));
 if(reset){
  $("case").replaceChildren();rows.forEach(t=>$("case").add(new Option(names(t),model.rows.indexOf(t))));
 }
 const values=["page","cart","open"].map(k=>$(k).validity.valid?$(k).valueAsNumber:NaN);
 const valid=values.every(Number.isFinite);
 const eligible=rows.reduce((s,t)=>s+t.eligible,0);
 const totals=indices().map((k,i)=>{
   const sum=key=>rows.reduce((s,t)=>s+t.lanes[k][key],0);
   const ok=sum("ok"),missing=sum("unknown"),c=sum("c"),p=sum("p"),o=sum("o");
   const cost=p*values[0]+c*values[1]+o*values[2];
   const root=$(i?"b":"a");
   const head=node("h3",(i?"B":"A")+"　"+model.names[k]);
   const metric=node("div",eligible?ok+" / "+eligible:"대상 없음","big");
   metric.append(node("span",eligible?"　제때 표시":""));
   root.replaceChildren(head,metric);
   if(eligible){const meter=node("meter");meter.min=0;meter.max=eligible;meter.value=ok;meter.setAttribute("aria-label","기한 내 표시");root.append(meter);}
   for(const t of ["수신함 "+sum("inbox")+" · 미확정 "+missing+" · 억제 대상 저장 "+rows.filter(r=>!r.eligible&&r.lanes[k].inbox).length,
     "총 "+(p+c+o)+"회　문서 "+p+" · 결제액 "+c+" · 구독 "+o,
     "공개 본문 "+fmt(sum("b"))+" B",
     valid?"환산 비용 "+fmt(cost)+(ok?" · 성공당 "+fmt(cost/ok):""):"비용 입력 확인"]) root.append(node("p",t));
   return {cost,ok};
 });
 const [a,b]=totals,delta=b.cost-a.cost;
 $("diff").className=valid?"":"bad";
 $("diff").textContent=valid?"A와 비교한 B의 "+(eligible?"확정 표시 "+(a.ok===b.ok?"동일":Math.abs(b.ok-a.ok)+"건 "+(a.ok<b.ok?"증가":"감소"))+" · ":"")+"환산 비용 "+(Math.abs(delta)<1e-8?"동일":fmt(Math.abs(delta))+(delta>0?" 증가":" 감소")):"0~10,000 사이의 값을 소수점 첫째 자리까지 입력하세요.";
 trace();
}
function trace(){
 const t=model.rows[Number($("case").value)];
 $("caseInfo").textContent=names(t)+(t.kind==="revoke"?" · 1초에 철회":"")+(t.eligible?"":" · 알림 금지");
 const box=$("line");box.replaceChildren();
 function draw(name,steps,detail){
  box.append(node("h3",name,"trace"));
  if(detail)box.append(node("p",detail,"note"));
  const grid=node("div",undefined,"timeline");
  steps.forEach((v,i)=>{
    const s=String(v),el=node("div",undefined,"tick "+(s==="90"?"good":/^\d+$/.test(s)?"check":s?"mark":""));
    el.append(node("span",i+"초"),document.createTextNode(s||"·"));
    grid.append(el);
  });box.append(grid);
 }
 draw("판매자 대조 금액",t.truth);
 indices().forEach((k,i)=>{
   const p=t.lanes[k];draw((i?"B":"A")+"　"+model.names[k],p.steps,p.status+(p.first===null?"":" · 첫 표시 표본 "+fmt(p.first)+"ms"));
 });
}
function compare(g,a,b){
 $("group").value=g;$("armA").value=a;$("armB").value=b;refresh(true);
}
function reset(){for(const k of ["page","cart","open"])$(k).value="1";compare("all",2,6);}
$("markup").onclick=()=>compare("all",0,1);
$("fee").onclick=()=>compare("delivery",4,6);
$("missing").onclick=()=>compare("lost",6,7);
$("reset").onclick=reset;
$("case").onchange=trace;
for(const k of ["armA","armB","group"])$(k).onchange=()=>refresh(k==="group");
for(const k of ["page","cart","open"])$(k).oninput=()=>refresh(false);
reset();
</script></body></html>
