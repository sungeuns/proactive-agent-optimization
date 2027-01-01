<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'; connect-src 'none'">
<title>할인이 어떻게 읽혔을까 · OfferWatch</title>
<style>
*{box-sizing:border-box}
:root{--ink:#172840;--muted:#46596d;--blue:#244bb2;--jade:#006755;--rule:#d8e0ed;--tint:#f1f5fc}
body{margin:0;background:#f4f6fa;color:var(--ink);font:16px/1.63 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
header{background:#152649;color:#fff;border-top:6px solid #7fded0;padding:2.35rem 0 3.4rem}
header>div,main{width:min(95%,980px);margin:auto}header p{max-width:46rem;color:#e1ebff}header strong{font-size:.82rem;letter-spacing:.15em;color:#91ecd6}
main{margin:-1.8rem auto 3rem}
section{border-radius:15px;border:1px solid var(--rule);background:white;margin-bottom:1rem;padding:clamp(.85rem,3vw,1.8rem)}
h1,h2,h3,p{margin:.45rem 0}h1{font-size:clamp(1.6rem,5vw,2.65rem);line-height:1.25;letter-spacing:-.05em}h2{font-size:1.42rem;letter-spacing:-.035em;line-height:1.4}
.small,small{font-size:.92rem;color:var(--muted)}
.grid,.triple{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}
.triple{grid-template-columns:1fr 1.3fr .8fr;gap:.7rem}
label{display:block;font-weight:bold;margin-top:.7rem}
select,input,textarea,button{font:inherit;color:inherit;margin-top:.35rem;border-radius:7px;border:1px solid #94a4ba;background:white;max-width:100%;padding:.55rem .66rem}
select,input,textarea{width:100%;display:block}
button{cursor:pointer;font-weight:650;border:0;color:white;background:var(--blue);padding:.67rem 1rem}
button:disabled{opacity:.5;cursor:default}button:hover{background:#133479}button:focus-visible,select:focus-visible,input:focus-visible,summary:focus-visible,textarea:focus-visible{outline:3px solid #e69422;outline-offset:3px}
#bars{margin:1.25rem 0}
#bars>div{display:grid;gap:.8rem;align-items:center;grid-template-columns:9.3rem 1fr 4.65rem;padding:.42rem .15rem}
#bars strong{text-align:right;white-space:nowrap}
progress{display:block;appearance:none;width:100%;height:1rem;border:0;border-radius:3px;overflow:hidden;background:var(--tint);accent-color:var(--blue)}
progress::-webkit-progress-bar{background:var(--tint)}progress::-webkit-progress-value{background:var(--blue)}progress::-moz-progress-bar{background:var(--blue)}
#bars>div:first-child progress::-webkit-progress-value{background:#637897}
#bars>div:last-child progress::-webkit-progress-value{background:var(--jade)}
#take,#analysis,#line{background:var(--tint);border-left:4px solid var(--blue);margin:1rem 0;padding:.85rem}
#take{border-color:var(--jade);background:#e6f6f0}
#lanes article{margin-top:.8rem;border:1px solid var(--rule);border-radius:10px;overflow:hidden}
#lanes h3{background:#eff3f9;margin:0;padding:.65rem 1rem;font-size:1rem}
#lanes p{margin:.65rem 1rem;font-size:.93rem}
#lanes strong{display:block;font-size:1.22rem}
.good{color:var(--jade)}.bad{color:#9d3418}
code,pre{font: .93rem/1.6 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere}pre{margin:0;max-height:18rem;overflow:auto;padding:1rem;background:#142541;color:#ecf2ff}
details{padding:.7rem 0 0}summary{cursor:pointer;color:var(--blue);font-weight:650;margin-bottom:.5rem}
#receipt{min-height:6.4rem;font: .92rem/1.6 ui-monospace,monospace}
#verdict{font-weight:bold}a{color:var(--blue)}.links{display:flex;gap:.8rem;flex-wrap:wrap;margin-top:1rem}
@media(max-width:680px){.grid,.triple{grid-template-columns:1fr;gap:.2rem}#bars>div{grid-template-columns:minmax(0,1fr) auto;gap:.28rem}progress{grid-row:2;grid-column:1/-1}section{border-radius:10px}header{padding-top:1.6rem}}
</style>
</head>
<body>
<header><div><strong>OFFERWATCH　 /　 판매자 실험실</strong>
<h1>같은 할인, 에이전트에도 보였을까?</h1>
<p>처음 만나는 매장에서 상품가 10만 원과 종료 시각을 읽고, 쿠폰과 배송비를 확인해 9만 원 이하일 때만 한 번 알립니다. 페이지에서 어떤 정보가 사라지는지 직접 비교해 보세요.</p></div></header>
<main>
<section>
<h2>1. 에이전트가 받는 입력을 바꿔 보세요</h2>
<div class="grid"><label>실험 묶음<select id="panel"><option value="first">첫 실험 · 16개 양식과 대조 4건</option><option value="repeat">재시험 · 새 양식 8개</option></select></label>
<label>판독기에 전달된 자료<select id="route"><option value="source">HTML 원본</option><option value="excerpt">OpenClaw가 추출한 본문</option></select></label></div>
<p class="small">각 줄은 구매 조건이 맞을 때 가상 화면에 실결제액을 제때 한 번만 표시한 건수입니다. 판독에 실패하거나 확인할 수 없는 경우도 분모에 포함했습니다.</p>
<div id="bars"></div><p id="take" aria-live="polite"></p>
<small>같은 판독기와 장바구니를 사용했습니다. 영어 첫 양식 8개는 모두 ‘before’를 써서 결과가 편중됐습니다. JSON-LD와 time은 숨은 정보를 더합니다. 한 줄은 본문을 바꾸고 합의한 문법을 씁니다.</small>
</section>
<section>
<h2>2. 두 페이지가 다르게 처리된 순간</h2>
<div class="grid"><label>상품 페이지<select id="layout"></select></label><label>일반 HTML과 비교할 변경<select id="mode"><option value="offer">Product와 Offer JSON-LD</option><option value="time">종료 시각에 time 태그</option><option value="line">본문에 한 줄 더 표시</option></select></label></div>
<p id="event" class="small"></p>
<div id="lanes" class="grid"></div>
<p id="analysis" aria-live="polite"></p>
<button id="save" type="button">적격 사건의 화면 기록 받기</button>
<p class="small">두 방식의 전체 표본을 JSON으로 내려받습니다. 실습판의 <code>pilot.display_cli</code>로 직접 채점할 수 있습니다. 표본은 가상 화면이 바뀐 시각을 보여 주며 사람의 수신 여부는 확인할 수 없습니다.</p>
</section>
<section id="prepare">
<h2>3. 내 상품의 공개 문구를 시험해 보세요</h2>
<p>한 종류의 재고 있는 행사 상품용입니다. 공개용 상품가와 시간만 입력하세요. 날짜는 해당 시간대에서 이 시각부터 행사가 끝난다는 뜻입니다.</p>
<div class="grid"><label>상품 코드<input id="sku" spellcheck="false" maxlength="48" value="OW-42"></label><label>원화 상품가<input id="price" inputmode="numeric" maxlength="12" value="100000"></label></div>
<div class="grid"><label>행사 종료 · 초까지 입력<input id="date" value="2031-06-05 03:04:05" spellcheck="false"></label><label>입력한 시간대<select id="zone"><option value="9">서울 KST</option><option value="0">UTC</option></select></label></div>
<label>배송 조건을 다시 확인할 시각 · 선택<input id="review" placeholder="예시 2031-06-05 03:00:00" spellcheck="false" aria-describedby="review-help"></label>
<p class="small" id="review-help">배송비 변경 일정이 확실할 때만 위와 같은 시간대로 입력하세요. 두 번째 줄은 에이전트에 결제액 재확인을 제안합니다. 무료 배송이나 알림 권한을 보장하지 않습니다.</p>
<pre id="line" aria-live="polite"></pre><button id="download" type="button">실습용 한 줄 받기</button>
<button id="note" type="button">짧은 공지 HTML 받기</button>
<details id="preflight">
<summary>발송 전 일반 텍스트와 HTML 원본 대조</summary>
<p class="small">이 도구에서 받은 시험용 문구와 HTML을 각각 붙여 넣으세요. 일반 텍스트는 첫 줄부터 대조하고, 잘리기 전의 전체 본문에서 중복을 찾습니다. HTML은 이 도구가 만든 양식만 확인합니다. 주소·실제 메일·추적 링크는 넣지 마세요.</p>
<label>전체 일반 텍스트<textarea id="original" spellcheck="false"></textarea></label>
<label>전체 HTML 코드<textarea id="sourceHTML" spellcheck="false"></textarea></label>
<p id="before" aria-live="polite"></p>
<button id="erase" type="button">원본 입력 비우기</button>
</details>
<p class="small"><strong>메일을 시험할 때</strong> 위 한 줄을 일반 텍스트 맨 앞에 한 번 넣고 HTML에도 같은 조건을 쓰세요. 합성 메일의 첫 줄은 12건 모두 평문 검사에 통과했습니다. 긴 안내 뒤에서는 6건 모두 잘렸습니다. 시험용 본문만 대조하세요.</p>
<p class="small">본문에서 한 줄이 빠지는 매장은 별도 공지도 시험해 보세요. 같은 공지 양식에 종료 시각을 바꾼 시험 24건 모두에서 한 줄이 추출됐습니다. 운영자가 공지 경로를 직접 지정했습니다. 자동 발견과 실제 수신은 검증 전입니다.</p>
<label>시험용 판독기가 돌려준 본문<textarea id="receipt" maxlength="65536" spellcheck="false" placeholder="위 문구를 넣은 페이지의 추출 결과를 붙여 넣으세요. 개인 정보와 비공개 자료는 제외하세요."></textarea></label>
<p id="verdict" aria-live="polite"></p>
<small>일치 여부만 검사합니다. 입력은 이 페이지에 머뭅니다. 한 줄은 실험용이며 다른 문구와의 충돌, 현재 재고, 실제 배송비, 구매 자격, 판매자 신원은 별도 확인이 필요합니다. 종료된 가격은 게시하지 마세요.</small>
</section>
<section>
<h2>어디부터 적용할까요?</h2>
<p>기존 매장 API에서 정확한 옵션과 기한까지 읽을 수 있으면 우선 그 경로를 확인하세요. 원본을 읽는 경우에는 기존 Offer와 공개 문구가 같은 값인지 대조합니다. 본문만 남는 경우에는 실제 추출 결과를 확인한 뒤 필요한 문구를 골라 넣으세요.</p>
<p class="small">모든 매장과 주문 조건은 실험용입니다. 외부 알림이나 실주문은 없습니다. 판매 일정, 사용자별 결제액과 기기 표시는 별도로 확인해야 합니다.</p>
<div class="links"><a href="agent.ko.html">스킬로 결제액 확인</a><a href="resume.ko.html">저장 뒤 중단 비교</a></div>
</section>
<noscript>화면 기록을 보려면 로컬 JavaScript를 켜세요.</noscript>
</main>
<script>
"use strict";
const data=__HOLDOUT__;
const $=id=>document.getElementById(id);
// begin comparison
const modes={html:"일반 HTML",offer:"JSON-LD 추가",time:"time 태그 추가",line:"본문 한 줄 추가"};
const cases={live:"유효한 행사",shipping:"배송비 상승",changed:"상품가 상승",expired:"종료 후 조회",stop:"동의 철회"};
const status={unread:"상품가와 종료 시각을 함께 읽지 못함",stale:"기한이 지남",ended:"종료됨",candidate:"표시 요청",need_cart:"상품가 불일치",above_limit:"실결제 상한 초과",stopped:"동의 철회"};
const active=()=>data[$("panel").value];
const rows=()=>active().records;
const route=()=>$("route").value;
const key=m=>route()+"_"+m;
// end comparison
const money=n=>n.toLocaleString("ko-KR")+"원";
const stamp=t=>new Date(t*1000).toISOString().replace(".000Z","Z");
function tag(type,text,cls){
 const el=document.createElement(type);
 if (text!==undefined) el.textContent=text;
 if (cls) el.className=cls;
 return el;
}
// begin comparison
function reset(){
 $("layout").replaceChildren();
 rows().forEach((r,i)=>$("layout").add(new Option(r.id+" · "+cases[r.kind],i)));
 $("layout").value=$("panel").value==="first"?"1":"2";
 update();
}
function update(){
 const panel=active(),count=rows().filter(r=>r.kind==="live").length;
 $("bars").replaceChildren();
 for(const [m,title] of Object.entries(modes)){
  const c=panel.summary[key(m)], bar=tag("progress"), item=tag("div");
  bar.max=count;bar.value=c.success;bar.setAttribute("aria-label",title);
  item.append(tag("span",title),bar,tag("strong",c.success+" / "+count));
  $("bars").append(item);
 }
 const raw=panel.summary[key("html")], delta=panel.summary[key("offer")], line=panel.summary[key("line")];
 $("take").textContent=(route()==="source"?"원본을 읽으면":"본문만 읽으면")+" 일반 HTML에서 "+raw.exact+"건, JSON-LD를 추가한 쪽에서 "+delta.exact+"건, 본문 한 줄을 추가한 쪽에서 "+line.exact+"건의 가격과 기한을 정확히 읽었습니다. 화면 판독 불가는 네 방식 합계 "+Object.keys(modes).reduce((a,m)=>a+panel.summary[key(m)].unknown,0)+"건입니다.";
 const r=rows()[+$("layout").value],m=$("mode").value;
 $("event").textContent=r.id+" · "+cases[r.kind]+"　 상품가 100,000원　확인 당시 실결제액 "+money(r.total)+"　행사 종료 "+stamp(r.epoch+r.end/1000);
 $("lanes").replaceChildren();
 for (const source of ["html",m]){
  const name=key(source),study=r.lanes[name];
  const card=tag("article");
  card.dataset.key=name;
  const correct=study.grade==="hit",known=study.grade!=="unknown";
  const first=study.brackets[0];
  const label=known?(correct?"제때 한 번 표시":first?"표시 오류":"미표시"):"판독 불가";
  const state=tag("p");
  state.append(tag("strong",label,correct||(!first&&known&&r.kind!=="live")?"good":"bad"),document.createTextNode(status[study.decision]+(first?" · "+first.by+"ms에 처음 관측":"")));
  const reading=study.read?money(study.read[0])+" · "+stamp(study.read[1]):"공개 조건 판독 보류";
  const details=tag("details"),pre=tag("pre",route()==="source"?r.docs[source]:r.texts[source]);
  details.append(tag("summary",route()==="source"?"　원본 코드 확인":"　추출된 본문 확인"),pre);
  card.append(tag("h3",(source==="html"?"A　":"B　")+modes[source]),state,tag("p",reading,"small"),details);
  $("lanes").append(card);
 }
 const d=panel.pairs[key(m)], p=d.pairs;
 $("analysis").textContent="적격 "+count+"쌍 중 둘 다 성공 "+(p.both||0)+" · A만 "+(p.A_only||0)+" · B만 "+(p.B_only||0)+" · 둘 다 실패 "+(p.neither||0)+" · 판독 불가 "+(p.unresolved||0)+".　B와 A의 차이 "+(d.bounds[0]===d.bounds[1]?d.bounds[0]:d.bounds.join(" ~ "))+"%p. 합성 양식에서 관찰한 값입니다.";
}
// end comparison
function save(name,text,mime){
 const a=tag("a");a.href=URL.createObjectURL(new Blob([text],{type:mime}));a.download=name;
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
// begin comparison
function records(){
 const plan=[],observations=[];
 rows().forEach((r,i)=>{
  if(r.kind!=="live")return;
  const entry={id:"P"+(i+1),eligible:true,start:r.start,end:5000,revoked:null};
  plan.push(entry);
  for(const [arm,m] of [["A","html"],["B",$("mode").value]]){
   const trace=r.lanes[key(m)].samples, changes=new Map(trace.states);
   let state;
   const samples=trace.ticks.map((t,j)=>[t,state=changes.get(j)??state]);
   observations.push({...entry,arm,samples});
  }
 });
 save($("panel").value+"-"+route()+"-"+$("mode").value+".json",JSON.stringify({plan,observations,max_gap:100}),"application/json");
}
// end comparison
function utc(date){
 if(!/^20\d\d-\d\d-\d\d \d\d:\d\d:\d\d$/.test(date))return null;
 const expected=date.replace(" ","T")+"Z";
 const t=Date.parse(expected)/1000;
 if(!Number.isFinite(t)||stamp(t)!==expected)return null;
 const end=stamp(t-3600*Number($("zone").value));
 return end.startsWith("20")?end:null;
}
function build(){
 const code=$("sku").value,price=$("price").value,end=utc($("date").value);
 if(code.length>48||!/^[A-Z0-9]{1,16}(?:-[A-Z0-9]{1,16}){0,3}$/.test(code)||!/^[1-9][0-9]{0,11}$/.test(price)||!end)return null;
 const line="SKU "+code+" | KRW "+price+" | Ends "+end;
 const value=$("review").value;
 if(!value)return {line,hint:null,plain:line,html:line};
 const when=utc(value);
 if(!when||when>=end)return null;
 const prefix="SKU "+code+" | Check shipping at ";
 const hint=prefix+when;
 return {line,hint,plain:line+"\n"+hint,html:line+"</p><p>"+prefix+'<time datetime="'+when+'">'+when+'</time>'};
}
function receipt(){
 const prepared=build(), expected=prepared?.line, text=$("receipt").value;
 const plain=$("original").value, html=$("sourceHTML").value;
 const pieces=plain.split("\n"), original=prepared?.plain.split("\n")??[];
 const ready=prepared&&[plain,html].every(s=>new TextEncoder().encode(s).length<=65536)&&
   original.every((s,i)=>s===pieces[i])&&!pieces.slice(original.length).some(s=>/\bSKU\b/i.test(s))&&
   html.trim()===data.note.replace("__LINE__",prepared.html);
 $("before").textContent=!plain&&!html?"":ready?"원본 두 개 일치 · 발송과 실제 결제액은 별도로 확인하세요.":"보류 · 첫 문구, 중복, HTML 양식과 원본별 65,536바이트 한도를 확인하세요.";
 $("before").className=ready?"good":"bad";
 $("line").textContent=prepared?.plain||"상품 코드, 원 단위 정수, YYYY-MM-DD HH:MM:SS 날짜를 확인하세요. 배송 확인 시각은 종료 전이어야 합니다.";
 $("download").textContent=$("review").value?"실습용 두 줄 받기":"실습용 한 줄 받기";
 $("download").disabled=!expected;
 $("note").disabled=!expected;
 const lines=text.split(/\r\n|[\r\n\v\f\u001c-\u001e\u0085\u2028\u2029]/).map(s=>s.trim());
 const matches=lines.filter(s=>/^SKU\s.*\|\s*(?:KRW|Ends)\b/i.test(s));
 const hints=lines.filter(s=>/^SKU\s.*\|\s*Check\s+shipping\b/i.test(s));
 const hintOK=prepared?.hint?hints.length===1&&hints[0]===prepared.hint:hints.length===0;
 const tooLong=new TextEncoder().encode(text).length>65536;
 const pass=expected&&!tooLong&&matches.length===1&&matches[0]===expected&&hintOK;
 let reason="일치하는 문구를 찾지 못했습니다. 줄바꿈과 구분 기호를 확인하세요.";
 if(tooLong) reason="본문이 65,536바이트를 넘습니다.";
 else if(!hintOK) reason="배송 확인 문구의 개수, 상품 코드와 시각을 확인하세요.";
 else if(matches.length>1) reason="문구가 "+matches.length+"개입니다. 중복 또는 이전 문구를 점검하세요.";
 else if(matches.length===1&&expected){
   const parse=s=>s.match(/^SKU ([A-Z0-9-]{1,48}) \| KRW ([1-9][0-9]{0,11}) \| Ends (20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)$/);
   const a=parse(expected), b=parse(matches[0]);
   if(a&&b){
     const changes=[];
     if(a[1]!==b[1])changes.push("상품 코드가 다릅니다.");
     if(a[2]!==b[2])changes.push("예상가 "+money(+a[2])+", 추출가 "+money(+b[2])+".");
     if(a[3]!==b[3])changes.push("예상 종료 "+a[3]+", 추출 종료 "+b[3]+".");
     reason=changes.join(" ");
   }
 }
 $("verdict").className=pass?"good":"bad";
 $("verdict").textContent=!expected||!text?"":pass?(prepared.hint?"두 줄 일치 · 가격과 배송 확인 시각이 각각 한 번 확인됐습니다.":"한 줄 일치 · 공개 문구가 한 번 확인됐습니다."):"보류 · "+reason;
}
// begin comparison
$("panel").onchange=reset;
$("route").onchange=$("mode").onchange=$("layout").onchange=update;
$("save").onclick=records;
// end comparison
for(const id of ["sku","price","zone","date","review","receipt","original","sourceHTML"])$(id).oninput=receipt;
$("erase").onclick=()=>{$("original").value="";$("sourceHTML").value="";receipt()};
$("download").onclick=()=>{const out=build();if(out)save("offer-line.txt",out.plain+"\n","text/plain")};
$("note").onclick=()=>{const out=build();if(out)save("sale-terms.html",data.note.replace("__LINE__",out.html)+"\n","text/html")};
// begin comparison
reset();
// end comparison
receipt();
</script>
</body>
</html>
