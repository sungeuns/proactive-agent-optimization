<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>할인 공지를 읽고 제때 알렸을까 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f6f7f3;color:#153343;font:16px/1.6 system-ui,"Noto Sans CJK KR",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1130px;margin:auto;padding:0 clamp(16px,4vw,44px) 38px}
header,.bar,.tabs,.legend,.quick{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px}
header,.bar{justify-content:space-between}
header{padding:19px 0 15px;border-bottom:1px solid #c7d3ce;color:#455e69;font-size:.9rem}
header b{font-size:1.18rem;letter-spacing:-.04em;color:#153343}
header b span,h1 span,.step{color:#006855}
h1,h2,h3,p,dl,dd{margin:0}
h1,h2,h3{line-height:1.35;letter-spacing:-.04em;text-wrap:balance}
h1{font-size:clamp(1.94rem,4.6vw,3.15rem);margin:.55em 0 .2em}
h2{font-size:clamp(1.34rem,2.7vw,1.7rem)}
h3{font-size:1.04rem}
.lead{font-size:1.05rem;max-width:78ch;color:#345263}
section{margin-top:28px}
.step{font-weight:750;font-size:.86rem;letter-spacing:.02em;margin-bottom:5px}
.minor,footer,.legend{font-size:.9rem;color:#455e69}
.panel{background:white;border:1px solid #cbd9d3;border-radius:17px;padding:clamp(14px,2.4vw,24px);margin-top:14px}
button,select{color:inherit;background:white;border:1px solid #a5b7b5;border-radius:9px;min-height:43px;max-width:100%;font:inherit;font-size:.93rem;font-weight:650;padding:8px 13px;cursor:pointer}
button:hover{background:#ebf6f1;border-color:#20725f}
button[aria-pressed=true]{color:white;background:#153a49;border-color:#153a49}
button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:3px solid #c3590a;outline-offset:3px}
.tabs{margin-top:14px;gap:8px}
#scope{margin-bottom:15px}
.summary{margin:13px 0 0}
.group+.group{margin-top:15px}
.group h3{color:#2e5361;background:#eaf2f1;padding:7px 11px;border-radius:7px}
.group h3 span{font-size:.86rem;font-weight:450;letter-spacing:0}
.stat{display:grid;grid-template-columns:minmax(0,1.22fr) minmax(0,.8fr) minmax(0,1.8fr) minmax(0,1fr);align-items:center;gap:6px 16px;padding:11px;border-bottom:1px solid #d8e3e2}
.stat>span:nth-child(2),.stat>span:last-child{text-align:right}
.stat>span:last-child{font-size:.92rem}
.stat.head{font-weight:650;color:#4b6370;border:0;font-size:.86rem;padding:1px 11px 7px}
.total{display:grid;grid-template-columns:minmax(0,1fr) 4.4rem;gap:9px;align-items:center;text-align:right;color:#06654e;font-size:1rem}
.total svg{width:100%;height:11px;border-radius:9px;background:#e7eeed}
.total rect{fill:#008168}
.insert{color:#006754;font-weight:700}
.loss{color:#9d3b13;font-weight:700}
#pairHelp{margin-top:12px}
#caveat{margin-top:6px}
.mobileLabel{display:none}
#cue{color:#e7f4f7;background:#143747;border-radius:12px;padding:13px 17px;margin-top:15px}
#cue b{color:#9df4d6;margin-right:.6em}
.quick{gap:8px;margin:12px 0}
.quick button{font-size:.87rem;border-radius:22px;padding:7px 12px}
.choices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
label{font-weight:650}
select{display:block;width:100%;margin-top:6px;color:#123b49;font-weight:550}
#caseInfo{margin-top:17px;font-weight:600}
#chart{margin-top:5px}
#chart svg{display:block;width:100%;font-family:inherit;font-size:13px;fill:#294956}
.axis{stroke:#b3c3c6;stroke-dasharray:4 4}
.sale{fill:#c3eedc}
.marker{stroke:white;stroke-width:1.5}
.legend{gap:6px 17px;margin-bottom:14px}
.legend span{display:flex;align-items:center;gap:6px}
.legend i{display:inline-block;width:12px;height:12px}
.band{background:#c3eedc;border:1px solid #75b29c}
.due{border-left:3px solid #586b75}
.read{background:#b14c1d;border-radius:50%}
.frame{background:#365fbb;transform:rotate(45deg);margin:0 2px}
dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
dl div{background:#eff4f2;padding:13px 15px;border-radius:10px}
dt{font-size:.87rem;font-weight:550;color:#42616c}
dd{font-size:1.27rem;font-weight:750}
dd span{display:block;font-weight:450;font-size:.9rem}
#detail{padding:14px 0 0;line-height:1.7}
#explain{margin-top:9px}
.notes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px}
.notes article{border-top:2px solid #345263;padding-top:12px}
.notes p{margin-top:7px}
footer{margin-top:24px;border-top:1px solid #c7d3ce;padding-top:14px}
@media(max-width:760px){
.lead{font-size:.97rem}
.tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.tabs button{padding:7px 4px;font-size:.88rem}
.stat{grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:5px 8px;font-size:.9rem;padding:12px 3px}
.stat.head{display:none}
.stat>span:nth-child(2),.stat>span:last-child{font-size:.81rem}
.stat>span:nth-child(2){grid-column:1;grid-row:3;text-align:left}
.stat>span:last-child{grid-row:3;grid-column:2}
.total{grid-column:1/-1;grid-row:2;font-size:.92rem}
.stat b:first-child{grid-column:1/-1}
.mobileLabel{display:inline}
.group h3 span{display:block}
.choices,.notes{grid-template-columns:1fr}
dl{grid-template-columns:1fr;gap:6px}
dl div{display:grid;grid-template-columns:minmax(0,.75fr) minmax(0,1fr);padding:10px 12px}
dd{text-align:right;font-size:1.07rem}
dd span{font-size:.86rem}
header{font-size:.8rem;gap:4px}
.quick button{padding:6px 10px;font-size:.84rem}
}
</style>
</head>
<body>
<main>
<header><b>Offer<span>Watch</span></b><span id="volume">가상 화면 실험</span></header>
<h1>할인 공지를 읽고 <span>제때 알렸을까?</span></h1>
<p class="lead">퀸 매트리스가 배송비 포함 70만 원 이하면 한 번만 알려 달라고 했습니다. 에이전트는 두 사이즈의 공지를 한 번 읽고, 다시 시작한 뒤 가격을 한 번 확인했습니다. 판매자가 행사 시각을 표시하는 방식을 바꾸면 결과도 달라질까요?</p>
<noscript>이 보고서를 보려면 브라우저의 자바스크립트를 허용하세요.</noscript>
<section aria-labelledby="title">
  <p class="step">01 &nbsp; 판독 방식별 비교</p>
  <div class="bar"><h2 id="title">행사 중 정확한 알림이 뜬 횟수</h2><span class="minor" id="total"></span></div>
  <div class="tabs" role="group" aria-label="판독 방식">
    <button type="button" data-family="qwen3-1.7b">Qwen3 1.7B</button>
    <button type="button" data-family="qwen3-0.6b">Qwen3 0.6B</button>
    <button type="button" data-family="typed">시각 필드 직접 읽기</button>
    <button type="button" data-family="woo">WooCommerce</button>
  </div>
  <div class="panel">
    <p id="scope"></p>
    <div id="summary" class="summary" aria-live="polite"></div>
    <p id="pairHelp" class="minor">각 그룹의 첫 줄을 기준으로 비교합니다. ‘얻음’은 새 방식에서만 제때 표시된 건수, ‘잃음’은 기준에서만 제때 표시된 건수입니다.</p>
    <p id="caveat" class="minor"></p>
    <p id="cue"></p>
  </div>
</section>
<section aria-labelledby="exampleTitle">
  <p class="step">02 &nbsp; 사례별 시간 기록</p>
  <h2 id="exampleTitle">공지에서 읽은 시각과 실제 행사 구간</h2>
  <p id="explain" class="minor">공지의 1분을 실험의 1초로 줄였습니다. 14시 정각이 0초입니다. 14:01~14:07 안에서 시각을 읽지 못하면 14:04로 예약합니다. 예약 시각에서 0.15초 뒤에 가격을 조회하도록 설정했습니다.</p>
  <div class="panel">
    <div class="choices">
      <label>비교할 사례<select id="case"></select></label>
      <label>읽은 정보<select id="lane"></select></label>
    </div>
    <div class="quick" role="group" aria-label="대표 사례로 이동">
      <button type="button" data-kind="clean">기본 실험</button>
      <button type="button" data-kind="stale">표기 불일치</button>
      <button type="button" data-kind="late">가격 반영 지연</button>
      <button type="button" data-kind="over">1원 초과</button>
    </div>
    <div aria-live="polite">
      <p id="caseInfo"></p>
      <div id="chart"></div>
      <div class="legend">
        <span><i class="band"></i>할인가 적용 구간</span>
        <span><i class="due"></i>예약</span>
        <span><i class="read"></i>가격 조회</span>
        <span><i class="frame"></i>첫 화면 관측</span>
      </div>
      <dl>
        <div><dt>판독 결과</dt><dd id="guess"></dd></div>
        <div><dt>실제 조회</dt><dd id="read"></dd></div>
        <div><dt>첫 화면 관측</dt><dd id="first"></dd></div>
      </dl>
      <p id="detail"></p>
    </div>
  </div>
</section>
<section class="notes">
  <article><h3>판매자가 확인할 일</h3><p>화면에 같은 내용이 보여도 본문 추출기가 보조 영역을 생략하거나 리뷰만 남길 수 있습니다. 상품 설명 안에 날짜, 시간대와 상품 코드를 함께 적고, 에이전트가 받는 텍스트에 남는지 확인하세요.</p></article>
  <article><h3>실험을 해석할 때</h3><p>모델이 미리 읽은 결과로 예약하고, 별도 프로세스가 저장된 예약을 복원했습니다. 시간 측정에는 모델 추론, 공지 발견과 실물 기기 전송 지연이 포함되지 않습니다. 조건을 통과한 경우 정해진 문구를 가상 화면에 표시했습니다. 실제 고객에게 알림을 보내지 않았습니다.</p></article>
</section>
<footer id="method"></footer>
</main>
<script>
"use strict";
const DATA = __SLOT_DATA__;
const el = id => document.getElementById(id);
const create = (tag,text,cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const clean = DATA.cases.filter(c=>c.kind==="clean");
const languages = {ko:"한국어",en:"영어",ja:"일본어"};
const kinds = {clean:"기본",stale:"표기 불일치",late:"가격 반영 지연",over:"1원 초과"};
const labels = {plain:"일반 HTML",time:"시간 태그",offer:"JSON-LD",line:"상품별 요약 추가",
  markdown:"본문 추출문",summary:"요약 추가 후 추출",description:"상품 설명 직접 읽기"};
const secs = ms => (ms/1000).toFixed(3)+"초";
const clock = n => "14:"+String(n).padStart(2,"0");
const casePick = el("case"), lanePick = el("lane");
const index = key => DATA.lanes.indexOf(key);
const job = (c,key) => c.jobs[index(key)];
const shown = j => j.outcome==="hit";
const short = key => labels[key.split("/")[1]];
const model = f => f.startsWith("qwen3-");
const current = () => DATA.cases.find(c=>c.id===casePick.value);
const groupButtons = [...document.querySelectorAll("[data-family]")];
const caseButtons = [...document.querySelectorAll("[data-kind]")];
let family = "qwen3-1.7b";

el("volume").textContent = DATA.cases.length+"개 사례 · "+DATA.lanes.length+"개 방식 · 가상 화면 실험";
el("total").textContent = "기본 실험 "+clean.length+"건 기준";
el("method").textContent = "전체 화면 표본 "+DATA.samples.toLocaleString("ko-KR")+"개 · 최대 관측 간격 "+
  DATA.maxGap+"ms. 할인 구간 안에 정확한 알림이 한 번 나타나고 화면 기록이 충분할 때만 성공으로 집계했습니다. 같은 공지를 여러 방식으로 읽은 결과이므로 표본 수가 사용자 수를 뜻하지 않습니다.";
for (const c of DATA.cases) casePick.add(new Option(c.id+" · "+languages[c.lang]+" · "+kinds[c.kind]+" · "+clock(c.start),c.id));
function groups() {
  if (model(family)) return [
    ["원본 HTML","앞 세 방식은 화면이 같고, 마지막 방식은 두 상품의 일정을 본문에 한 번 더 씁니다.",["plain","time","offer","line"]],
    ["OpenClaw 본문 추출 후","일반 HTML, 시간 태그, JSON-LD의 추출문이 같아 한 번만 읽었습니다.",["markdown","summary"]]
  ];
  if (family==="typed") return [["모델 없이 직접 판독","상품 코드 Q에 연결된 시각만 읽습니다.",["time","offer"]]];
  return [["같은 WooCommerce 상품 페이지","리뷰 기능을 켜고 같은 공지를 두 가지 방식으로 읽었습니다.",["markdown","description"]]];
}
function stats(lane,base) {
  const rows=clean.map(c=>job(c,lane));
  const count = fn=>clean.filter((c,i)=>fn(rows[i],job(c,base),c)).length;
  return {hit:rows.filter(shown).length, correct:count((a,b,c)=>a.guess===clock(c.start)),
    unknown:count(a=>a.outcome==="unknown"),
    gain:count((a,b)=>shown(a)&&b.outcome==="failed"), loss:count((a,b)=>a.outcome==="failed"&&shown(b))};
}
function shape(parent,tag,attrs,text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg",tag);
  for (const [key,value] of Object.entries(attrs)) node.setAttribute(key,value);
  if(text!==undefined) node.textContent=text;
  parent.append(node);
  return node;
}
function compare() {
  for (const b of groupButtons) b.setAttribute("aria-pressed",String(b.dataset.family===family));
  const key = mode=>family+"/"+mode;
  const primary = model(family);
  el("scope").textContent = primary
    ? "상품 정보가 서로 일치하고 가격이 제때 바뀐 사례만 비교했습니다. 시작 시각을 틀려도 조회가 할인 구간에 들어오면 알림을 받을 수 있습니다."
    : family==="typed" ? "이 실험의 상품 코드, 날짜와 행사 길이를 아는 판독기로 두 방식을 비교했습니다. 일반 본문에 맞춘 별도 규칙도 시작 시각 24건을 모두 맞혔습니다."
    : "별도 실험입니다. 판매자 공지는 그대로 두고 읽는 방법을 바꿨습니다. 가격과 알림은 같은 가상 행사에서 검증했습니다.";
  const holder=el("summary");
  const head=create("div",undefined,"stat head");
  for (const label of ["입력 방식","시작 시각 정답","제때 표시한 건수","기준과 비교"]) head.append(create("span",label));
  holder.replaceChildren(head);
  const old = lanePick.value.split("/")[1];
  lanePick.replaceChildren();
  let uncertain = 0;
  for (const [title,sub,modes] of groups()) {
    const group = create("div",undefined,"group");
    const heading=create("h3",title+"  ");
    heading.append(create("span",sub));
    group.append(heading);
    for(const mode of modes){
      const lane=key(mode), base=key(modes[0]), s=stats(lane,base);
      uncertain+=s.unknown;
      const caption = family==="woo" && mode==="markdown" ? "OpenClaw 추출문" : labels[mode];
      lanePick.add(new Option(caption,lane));
      const row = create("div",undefined,"stat");
      row.dataset.lane=lane;
      const guessed=create("span",undefined,"correct");
      guessed.append(create("span","시각 정답 ","mobileLabel"),create("span",s.correct+"건"));
      const total=create("span",undefined,"total");
      const svg=shape(total,"svg",{viewBox:"0 0 100 10",preserveAspectRatio:"none","aria-hidden":"true"});
      shape(svg,"rect",{x:0,y:0,height:10,width:100*s.hit/clean.length});
      total.append(create("b",s.hit+" / "+clean.length));
      const diff=create("span",undefined,"delta");
      if(lane===base) diff.textContent="기준";
      else diff.append(create("span",s.gain+" 얻음","insert")," · ",create("span",s.loss+" 잃음","loss"));
      row.append(create("b",caption),guessed,total,diff);
      group.append(row);
    }
    holder.append(group);
  }
  el("caveat").textContent=uncertain ? "판정이 불확실한 "+uncertain+"건은 성공에 포함하지 않고 쌍별 차이에서도 제외했습니다." : "";
  lanePick.value=index(key(old))>=0 ? key(old) : key(primary?"offer":family==="typed"?"time":"description");
  const modes = groups()[0][2];
  const ref = key(modes[0]), other = key(primary?"offer":modes[1]);
  const left = stats(ref,ref).hit, right=stats(other,ref).hit;
  const scope = family==="woo" ? "OpenClaw 추출문" : short(ref);
  const insight = create("b",scope+" "+left+"건 → "+short(other)+" "+right+"건");
  const delta = stats(other,ref);
  el("cue").replaceChildren(insight,"같은 사례를 짝지어 보면 새로 성공한 경우가 "+delta.gain+"건, 반대로 놓친 경우가 "+delta.loss+"건입니다.");
  detail();
}

function trace(c,j){
  const w = Math.max(224,el("chart").clientWidth);
  const right=w-14, limit=Math.max(8500,j.read,j.at||0,c.deadline);
  const x=ms=>14+(right-14)*ms/limit;
  el("chart").replaceChildren();
  const svg=shape(el("chart"),"svg",{viewBox:"0 0 "+w+" 121",role:"img",
    "aria-label":"행사 "+secs(c.activated)+"부터 "+secs(c.deadline)+" 전까지, 예약 "+secs(j.due)+
      ", 조회 "+secs(j.read)+(j.at===null?", 정확한 알림 미관측":", 첫 관측 "+secs(j.at))});
  shape(svg,"rect",{x:x(c.activated),y:7,width:x(c.deadline)-x(c.activated),height:80,rx:5,class:"sale"});
  for(let t=0;t<=limit;t+=w<380?2000:1000){
    shape(svg,"line",{x1:x(t),x2:x(t),y1:7,y2:88,class:"axis"});
    shape(svg,"text",{x:x(t),y:109,"text-anchor":"middle"},t/1000+"초");
  }
  shape(svg,"line",{x1:14,x2:right,y1:87,y2:87,stroke:"#a3b8bc"});
  shape(svg,"line",{x1:x(j.due),x2:x(j.due),y1:12,y2:82,stroke:"#586b75","stroke-width":3});
  shape(svg,"circle",{cx:x(j.read),cy:32,r:7,fill:"#b14c1d",class:"marker"});
  if(j.at!==null) shape(svg,"rect",{x:x(j.at)-6,y:57,width:12,height:12,
    transform:"rotate(45 "+x(j.at)+" 63)",fill:"#365fbb",class:"marker"});
}
function card(id,title,sub) {
  el(id).replaceChildren(document.createTextNode(title),create("span",sub));
}
function detail(){
  const c=current(), j=job(c,lanePick.value);
  for (const b of caseButtons) b.setAttribute("aria-pressed",String(b.dataset.kind===c.kind));
  el("caseInfo").textContent=c.id+" · 공지 "+clock(c.start)+" KST · 실제 적용 "+secs(c.activated)+" 이상 "+secs(c.deadline)+" 미만";
  const timing = j.read<c.activated?"할인가 반영 전":j.read>=c.deadline?"행사 종료 후":"할인 구간 안";
  card("guess",j.guess==="SKIP"?"판독 보류":j.guess, (j.fallback?"기본값 사용 · ":"")+"예약 "+secs(j.due));
  card("read",secs(j.read),timing);
  const outcome = {hit:"제때 표시",failed:"제때 표시 실패",unknown:"판정 보류",quiet:"정상 · 알림 없음"};
  card("first",j.at===null?"관측 없음":secs(j.at),outcome[j.outcome]);
  const reason = {
    clean:"상품 설명과 시각 정보가 일치하는 기본 사례입니다.",
    stale:family==="woo" ? "상품 설명의 시간 속성이 본문과 다릅니다. 추출문만 보면 이 충돌을 알 수 없습니다." :
      "표시된 시각은 맞지만 시간 태그 또는 JSON-LD를 추가한 버전에서는 다른 사이즈의 시각을 넣었습니다.",
    late:"판매자가 예고한 시각보다 0.35초 늦게 할인가를 반영했습니다.",
    over:"할인가가 700,001원으로 한도를 1원 넘었습니다. 알림이 없어야 합니다."
  };
  let info = j.fallback ? "판독을 보류하거나 범위 밖의 시각을 답해 기본 예약을 사용했습니다." :
    j.guess===clock(c.start) ? "예고한 시작 시각을 정확히 읽었습니다." : "읽은 시각이 예고한 시작과 다릅니다.";
  if(j.outcome==="unknown") info+=" 화면 기록으로 성공 여부를 확정할 수 없습니다.";
  el("detail").textContent=reason[c.kind]+" "+info;
  trace(c,j);
}
for (const b of groupButtons) b.onclick=()=>{ family=b.dataset.family;compare(); };
for (const b of caseButtons) {
  const first=DATA.cases.find(c=>c.kind===b.dataset.kind);
  b.disabled=!first;
  if(first) b.onclick=()=>{casePick.value=first.id; detail();};
}
casePick.onchange=lanePick.onchange=detail;
window.addEventListener("resize",()=>trace(current(),job(current(),lanePick.value)));
const contrast=clean.find(c=>shown(job(c,family+"/plain"))!==shown(job(c,family+"/offer")));
casePick.value=(contrast||clean[0]).id;
compare();
</script>
</body>
</html>
