<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<!-- Two style attributes emitted internally by Chromium's XML parsererror element. -->
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; style-src-attr 'unsafe-hashes' 'sha256-ICa0DhwZQJsOd/Rn0N8H6FdQ71GfNL+op2zhAQ+Y4mM=' 'sha256-ZD0chCyBaNHl+4UwQHJIHGoYhKwMeyCXGgJTKW5/67E='; base-uri 'none'; form-action 'none'">
<title>새 할인 공지 점검 · OfferWatch</title>
<style>
*{box-sizing:border-box}
:root{--ink:#143146;--green:#006353;--line:#cbd9d4;--muted:#465e6c}
body{margin:0;background:#f5f6f0;color:var(--ink);font:16px/1.62 system-ui,"Noto Sans CJK KR",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:960px;margin:auto;padding:0 clamp(12px,4vw,42px) 42px}
header,.pair,.actions{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:9px 16px}
header{padding:15px 0;border-bottom:1px solid var(--line);font-size:.9rem;color:var(--green)}
header b{font-size:1.15rem;color:var(--ink)}
h1,h2,h3,p{margin:0}
h1,h2,h3{line-height:1.3;letter-spacing:-.045em;text-wrap:balance}
h1{font-size:clamp(1.94rem,4.9vw,3rem);margin:28px 0 10px}
h2{font-size:1.42rem;margin-bottom:10px}
p,small{color:var(--muted)}
small,footer{font-size:.86rem}
section{margin:20px 0;background:#fff;border:1px solid var(--line);border-radius:16px;padding:clamp(12px,3vw,25px)}
.pair{margin:14px 0;align-items:stretch}
.pair>*{min-width:0;flex:1 1 248px}
label{display:block;font-size:.95rem;font-weight:670}
select,button,textarea{font:inherit;color:var(--ink);border:1px solid #78939a;border-radius:8px;background:#fff;padding:7px 10px;max-width:100%;min-height:44px}
select,textarea{display:block;width:100%;margin-top:5px}
textarea{resize:vertical;height:144px;font:13px/1.55 ui-monospace,monospace;white-space:pre-wrap;word-break:break-all}
button{cursor:pointer;color:var(--green);font-weight:640;font-size:.92rem}
button:hover{background:#e7f5ef}
button.primary{background:#006353;color:white;border-color:var(--green)}
:focus-visible{outline:3px solid #b84b10;outline-offset:2px}
.tile{padding:12px 17px;border-radius:10px;background:#e7f5ef;color:var(--green);font-weight:650}
.tile+.tile{background:#f0f3ff;color:#374f98}
.tile strong{font-size:1.8rem;line-height:1.4;display:block}
.tile small{font-weight:400}
.note{padding:10px 12px;border-left:3px solid #61948e;background:#f4f9f8;font-size:.95rem;margin-top:12px;color:var(--ink)}
.actions{justify-content:flex-start;margin:14px 0}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:.94rem;table-layout:fixed}
th,td{text-align:right;padding:8px 4px;border-bottom:1px solid var(--line)}
th{color:var(--muted)}
th:first-child,td:first-child{text-align:left;width:36%}
.focus{background:#e7f5ef;color:#035745}
details{margin-top:14px}
summary{cursor:pointer;font-weight:670;color:var(--green)}
details p,details label{margin-top:10px}
code{font-size:.88rem;white-space:normal;overflow-wrap:anywhere}
@media(max-width:520px){table{font-size:.79rem}th,td{padding:7px 1px}h2{font-size:1.26rem}}
</style>
</head>
<body>
<main>
<header><b>OfferWatch</b><span>판매자 실험실 &nbsp; / &nbsp; RSS · Atom</span></header>
<h1>가격을 바꿨는데도<br>왜 새 할인으로 보이지 않을까?</h1>
<p>어떤 구독기는 글 주소를 보고, 어떤 구독기는 식별자를 봅니다. 같은 상품이 다시 할인될 때 매장의 변경 공지가 어떻게 읽히는지 확인해 보세요.</p>
<noscript>이 도구는 네트워크 없이 파일 안에서 실행됩니다. 점검하려면 JavaScript를 켜 주세요.</noscript>
<section>
<h2>변경 전후의 피드 비교</h2>
<p>예시는 상품가가 그대로인 상태에서 무료 배송 기준만 바뀐 경우입니다. 매장 예시를 고르거나 같은 종류의 공개 XML 두 개를 아래 칸에 넣으세요.</p>
<div class="pair">
<label>비교할 예시<select id="example">
<option value="product">RSS · 주소와 식별자 유지</option>
<option value="guid">RSS · 식별자만 변경</option>
<option value="event">RSS · 공지별 주소와 식별자</option>
<option value="atom">Atom · 공지별 주소와 식별자</option>
<option value="history">매장 예시 파일 · 여러 공지 포함</option>
</select></label>
</div>
<div class="pair">
<label>변경 전<textarea id="oldXml" spellcheck="false" autocomplete="off"></textarea></label>
<label>변경 후<textarea id="newXml" spellcheck="false" autocomplete="off"></textarea></label>
</div>
<div class="actions"><button id="reset" type="button">예시 다시 넣기</button><button id="clear" type="button">비우기</button></div>
<div aria-live="polite">
<div class="pair">
<div class="tile">새 글 주소<strong id="newLinks"></strong><small>Blogwatcher 0.0.4가 본 항목 주소</small></div>
<div class="tile">새 글 식별자<strong id="newIds"></strong><small>RSS guid 또는 Atom id</small></div>
</div>
<p id="verdict" class="note"></p>
</div>
<details><summary>지원 조건과 읽는 방법</summary>
<p>각 문서에 제목과 HTTPS 글 주소, 명시적인 식별자가 있는 항목이 1~500개 필요합니다. 한 문서에서 식별자가 중복되거나 글 주소를 정할 수 없으면 계산을 보류합니다. 한 문서의 글 주소가 중복되면 고유 주소만 셉니다. XML 문서는 50만 자 이내여야 합니다.</p>
<p>두 문서의 문자열을 비교합니다. 기기가 과거에 본 모든 주소, 사용자 설정, 실제 도착 여부는 알 수 없습니다. 같은 공지를 고칠 때 식별자를 유지하고, 별개의 판매 조건 변경이라면 구별되는 공지를 만드세요. 다시 읽을 때마다 주소를 바꾸면 불필요한 확인이 늘어납니다.</p>
</details>
</section>
<section>
<h2>개인 에이전트의 화면까지 확인한 결과</h2>
<p>총액 10만 원 이하일 때 한 번 알리도록 허용했습니다. 새 신호가 오면 별도 장바구니로 실결제액을 확인합니다. 정확한 9만 원 알림 한 번이 행사 종료 전 격리된 가상 화면에 나타났는지 관측했습니다.</p>
<div class="pair">
<label>실험 선택<select id="study"><option value="main">처음 · 주소와 식별자 비교</option><option value="repair">후속 · 피드 지정과 게시 전 검증</option></select></label>
<label>세부 조건<select id="scenario"></select></label>
</div>
<p class="note" id="note"></p>
<table id="scores"><thead><tr><th>감시 방식</th><th>표시 성공</th><th>신호</th><th>카트</th><th>HTTP</th></tr></thead><tbody></tbody></table>
<small>표시 성공은 유효한 행사만, 나머지 세 열은 대조군까지 포함합니다. 신호는 읽기 도구가 찾은 새 항목, 본문 변경 또는 예약 시점입니다. HTTP는 등록 뒤 공개 조회만 셉니다. 개인 장바구니는 최대 두 번이며, 후속 실험에서 매장 측 검증용 조회가 별도로 들었습니다.</small>
<details open><summary>선택한 조건에서의 표시 결과</summary>
<table id="detail"><thead><tr><th>감시 방식</th><th>결과</th><th>첫 표시까지</th><th>카트</th></tr></thead><tbody></tbody></table>
<small>매장에서 할인 적용을 마친 후 처음 정확한 픽셀을 관측할 때까지의 시간입니다. 감시 주기보다 짧은 할인은 관측 사이에 지나갈 수도 있습니다. 휴대전화와 실사용자의 수신 여부는 확인하지 않았습니다.</small>
</details>
</section>
<section>
<h2>가상 매장에서 시작하기</h2>
<p>한 상품을 다섯 번 확인한 예시입니다. 같은 조건의 반복을 제외해 네 공지가 들어 있습니다. 저장된 HTML, RSS, Atom에서 각 공지의 주소를 확인하세요. 주소는 시험용 도메인을 가리킵니다.</p>
<div class="actions"><button type="button" id="zip" class="primary">매장 예시 ZIP 저장</button><button type="button" id="json">입력 예시 JSON 저장</button></div>
<p>새 구독을 만들면 지난 공지도 들어올 수 있습니다. 등록 때 현재 결제액을 확인하고, 이후에는 사용자가 허용한 상품의 최신 상태를 확인한 뒤 알리세요. 매장 홈페이지를 자동 탐색할 때는 실제로 어떤 피드를 고르는지도 확인하세요.</p>
<details><summary>프로젝트에서 같은 파일 만들기</summary>
<p>가상 상품 하나와 한국 배송 지역, 비과세, 1만 원 정액 쿠폰을 반드시 쓰는 경우만 지원합니다. 입력의 test_total에는 시험용 비회원 장바구니로 확인한 값을 넣습니다.</p>
<p><code>python3 -B -m tools.update_pack examples/updates.json demo.zip</code></p>
<p>다음 기록을 추가할 때는 이전 입력을 <code>--previous</code>로 지정해 기존 이력을 바꾸지 않았는지 확인합니다. 실제 사이트에 파일을 게시하는 기능은 없습니다.</p></details>
</section>
<footer>공개 시험 자료만 사용하세요. 이 파일은 외부로 연결하거나 입력을 전송하지 않습니다.</footer>
</main>
<script>
"use strict";
const data=__DATA__;
const el=id=>document.getElementById(id);
const set=(id,t)=>{el(id).textContent=t;};
const atom="http://www.w3.org/2005/Atom";
function ensure(ok){if(!ok)throw new Error("unsupported");}
function parseFeed(input){
  ensure(input.length>0&&input.length<=500000&&!/<!(?:DOCTYPE|ENTITY)|<\?xml-stylesheet/i.test(input));
  const doc=new DOMParser().parseFromString(input,"application/xml");
  const root=doc.documentElement;
  ensure(root&&doc.getElementsByTagName("parsererror").length===0);
  const isAtom=root.localName==="feed"&&root.namespaceURI===atom;
  ensure(isAtom||(root.nodeName==="rss"&&!root.namespaceURI&&root.getAttribute("version")==="2.0"));
  const ns=isAtom?atom:null;
  function children(node,name){return [...node.children].filter(c=>c.localName===name&&c.namespaceURI===ns);}
  function one(nodes){ensure(nodes.length===1);return nodes[0];}
  function text(node,name){
    const c=one(children(node,name));
    ensure(!c.children.length&&c.textContent.trim());
    return c.textContent.trim();
  }
  const items=isAtom?children(root,"entry"):children(one(children(root,"channel")),"item");
  ensure(items.length>0&&items.length<=500);
  const links=new Set(),ids=new Set();
  for(const row of items){
    text(row,"title");
    const id=text(row,isAtom?"id":"guid");
    const href=isAtom?one(children(row,"link").filter(x=>(x.getAttribute("rel")||"alternate")==="alternate")).getAttribute("href"):text(row,"link");
    ensure(href&&href.startsWith("https://")&&!/[\s\\]/.test(href));
    const url=new URL(href);
    ensure(url.protocol==="https:"&&url.hostname&&!url.username&&!url.password&&!ids.has(id));
    ids.add(id);links.add(href);
  }
  return {isAtom,links,ids};
}
function compare(){
  try{
    const old=parseFeed(el("oldXml").value),current=parseFeed(el("newXml").value);
    ensure(old.isAtom===current.isAtom);
    const diff=k=>[...current[k]].filter(v=>!old[k].has(v)).length;
    const links=diff("links"),ids=diff("ids");
    set("newLinks",links);set("newIds",ids);
    set("verdict",!links&&!ids?"두 기준 모두 새 항목이 없습니다. 가격이나 배송비가 바뀌어도 기존 글로 처리될 수 있습니다.":!links?"식별자는 새로 생겼지만 주소로 중복을 거르는 구독기가 놓칠 수 있습니다.":!ids?"주소는 바뀌었지만 식별자를 기준으로 읽는 구독기가 놓칠 수 있습니다.":"두 기준에서 모두 새 항목이 있습니다. 두 목록의 개수가 같아도 같은 글을 가리키는지는 확인해야 합니다.");
  }catch{
    set("newLinks","—");set("newIds","—");set("verdict","비교를 보류했습니다. 같은 형식의 RSS 2.0 또는 Atom 문서 두 개를 넣고 지원 조건을 확인하세요.");
  }
}
function sample(clear=false){
  const values=clear?["",""]:data.samples[el("example").value];
  ["oldXml","newXml"].forEach((k,i)=>{el(k).value=values[i];});
  compare();
}
function row(body,values,focus){
  const tr=body.insertRow();
  if(focus)tr.className="focus";
  for(const v of values)tr.insertCell().textContent=v;
}
function detail(){
  const target=el("detail").tBodies[0];target.replaceChildren();
  for(const lane of data[el("study").value]){
    const r=lane.readings[Number(el("scenario").value)];
    row(target,[lane.name,r.uncertain?"판정 보류":r.ok?"제때 표시":r.quiet?"정상 침묵":"놓침",r.ok?r.by+"ms":"—",r.carts],r.ok);
  }
}
function scores(){
  const kind=el("study").value,lanes=data[kind],list=lanes[0].readings;
  const select=el("scenario");select.replaceChildren();
  list.forEach((t,i)=>select.add(new Option(t.label,String(i))));
  const body=el("scores").tBodies[0];body.replaceChildren();
  const valid=list.filter(r=>r.valid).length;
  const best=Math.max(...lanes.map(l=>l.readings.filter(r=>r.ok).length));
  for(const lane of lanes){
    const sum=k=>lane.readings.reduce((s,r)=>s+Number(r[k]),0);
    row(body,[lane.name,sum("ok"),sum("new"),sum("carts"),sum("http")],sum("ok")===best);
  }
  const text=kind==="main"?"첫 일곱 방식은 같은 Blogwatcher를 사용했습니다. 본문 전체 비교는 별도 대조군입니다.":"실제 할인 시작을 세 시점으로 나눴습니다. 검증한 항목은 매장이 시험 장바구니를 추가로 확인한 결과입니다.";
  set("note","전체 "+list.length+"건 중 유효한 행사는 "+valid+"건입니다. "+text);
  detail();
}
function save(name,type,raw){
  const a=document.createElement("a");a.download=name;
  a.href=URL.createObjectURL(new Blob([raw],{type}));a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
for(const id of ["oldXml","newXml"])el(id).addEventListener("input",compare);
el("example").addEventListener("input",()=>sample());
el("clear").onclick=()=>sample(true);
el("reset").onclick=()=>sample();
el("study").addEventListener("input",scores);
el("scenario").addEventListener("input",detail);
el("zip").onclick=()=>save("OfferWatch-Feed.zip","application/zip",Uint8Array.from(atob(data.zip),c=>c.charCodeAt(0)));
el("json").onclick=()=>save("updates.json","application/json",data.example);
sample();scores();
</script>
</body>
</html>
