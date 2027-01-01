<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'sha256-__SCRIPT__'; style-src 'sha256-__STYLE__'; base-uri 'none'; form-action 'none'">
<title>할인 시작 시각 대조 · OfferWatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f6f7f3;color:#153343;font:16px/1.55 system-ui,"Noto Sans CJK KR",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1100px;margin:auto;padding:0 clamp(14px,4vw,44px) 32px}
header,.bar,.choices{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}
header{justify-content:space-between;padding:18px 0;border-bottom:1px solid #c7d3ce;color:#455e69;font-size:.9rem}
header b{font-size:1.18rem;color:#153343;letter-spacing:-.04em}
header strong,h1 span,.eyebrow{color:#006855}
h1,h2,p{margin:0}
h1,h2{line-height:1.35;letter-spacing:-.04em}
h1{font-size:clamp(1.85rem,4.3vw,2.8rem);margin:.6em 0 .2em;text-wrap:balance}
h2{font-size:1.3rem}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:18px;margin:20px 0}
section{min-width:0;border-radius:16px;padding:clamp(14px,2.6vw,26px);background:white;border:1px solid #cbd9d3}
.eyebrow{font-size:.82rem;font-weight:740;margin-bottom:5px;letter-spacing:.02em}
.note,footer{font-size:.91rem;color:#455e69}
.note{margin-top:8px}
label,legend{font-size:.94rem;font-weight:650}
label{display:block;margin-top:14px}
input,textarea,button{font:inherit;color:inherit;border:1px solid #93abaf;background:white;border-radius:9px}
input[type=text],textarea{display:block;width:100%;padding:10px;margin-top:4px;font:1rem/1.5 ui-monospace,Consolas,monospace}
input[aria-invalid=true]{background:#fff3ea;border-color:#ad4215}
button{font-size:.92rem;font-weight:650;min-height:44px;max-width:100%;padding:8px 15px;cursor:pointer}
button:enabled:hover{background:#e8f6ee;border-color:#006855}
:focus-visible{outline:3px solid #c3590a;outline-offset:3px}
.bar{margin-top:14px}
.bar button{border-radius:20px}
#sample{color:#006855}
.check,.choices label{display:flex;align-items:flex-start;gap:9px;cursor:pointer}
input[type=checkbox],input[type=radio]{width:18px;height:18px;margin:3px 0;flex-shrink:0;accent-color:#006855}
#error{font-weight:650;margin-top:8px;color:#943b10}
#error:empty{display:none}
#result{background:#143747;color:white;border-color:#143747}
#result .eyebrow,#status{color:#9df4d6}
#result .note{color:#d0e3ea}
#status{font-size:.93rem;margin-top:9px}
#preview{background:#204958;border-radius:10px;padding:12px 14px;line-height:1.65;margin-top:12px}
fieldset{margin:15px 0 10px;padding:0;min-width:0;border:0}
legend{padding:0}
.choices{gap:0 18px}
.choices label{font-weight:500;min-height:40px;align-items:center;margin-top:0}
input[type=radio]{accent-color:#9df4d6}
#output{background:#f5f8f7;color:#17374a;height:10rem;resize:vertical;font-size:.88rem;white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0 12px}
#selectAll{width:100%;border:0;background:#9df4d6;color:#123d38}
#selectAll:enabled:hover{background:#c3ffed}
#selectAll:disabled{cursor:default;background:#385869;color:#d1dfe5}
footer{max-width:85ch}
@media(max-width:820px){.grid{grid-template-columns:1fr;gap:12px}}
@media(max-width:450px){input[type=text]{font-size:.89rem;padding:11px 6px}header{font-size:.8rem}.choices{gap:0 12px}}
</style>
</head>
<body>
<main>
<header><b>Offer<strong>Watch</strong></b><span>판매자 도구 · 오프라인</span></header>
<h1>두 기록, <span>같은 할인 시작 시각일까요?</span></h1>
<p>공개가 승인된 상품 하나를 대조하세요. 에이전트가 다시 확인할 시각만 안내하고 가격과 종료 시각은 담지 않습니다.</p>
<noscript>오프라인 대조를 실행하려면 자바스크립트를 허용하세요.</noscript>
<div class="grid">
<section aria-labelledby="entry">
<p class="eyebrow">01　원본 대조</p>
<h2 id="entry">공개한 상품과 시작 시각</h2>
<div class="bar">
<button id="sample" type="button">가상 예시 넣기</button>
<button id="clear" type="button">모두 비우기</button>
</div>
<p class="note" id="clock"></p>
<label>공개 상품 코드 (SKU)
<input id="sku" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="OW-M1" aria-describedby="skuHelp error"></label>
<p class="note" id="skuHelp">영문자나 숫자로 시작하는 1~50자입니다. 마침표, 밑줄, 하이픈을 쓸 수 있습니다.</p>
<label>판매자 피드에 실린 시작 시각
<input id="feed" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="2032-01-02T10:02:21+09:00" aria-describedby="timeHelp error"></label>
<label>매장에 저장된 시작 시각
<input id="saved" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="2032-01-02T01:02:21Z" aria-describedby="timeHelp error"></label>
<p id="timeHelp" class="note">두 원본을 따로 확인하세요. 2000~2099년의 ISO 시각에 Z 또는 시차를 적고 초는 생략할 수 있습니다. 두 값이 같은 순간을 가리켜야 합니다.</p>
<p role="alert" id="error"></p>
<label class="check"><input type="checkbox" id="approved" autocomplete="off"><span id="approvalText">같은 매장의 같은 옵션을 대조했고, 이 상품 코드와 시작 시각은 이미 공개가 승인된 정보입니다.</span></label>
</section>
<section id="result" aria-labelledby="heading" data-state="empty">
<p class="eyebrow">02　공개 문구</p>
<h2 id="heading">미리 보기</h2>
<p id="status" role="status"></p>
<p id="preview" hidden></p>
<fieldset><legend>표시 기준</legend>
<div class="choices">
<label><input type="radio" name="zone" value="ko" checked>한국 시각</label>
<label><input type="radio" name="zone" value="utc">UTC</label>
</div></fieldset>
<fieldset><legend>출력 형식</legend>
<div class="choices">
<label><input type="radio" name="format" value="plain" checked>일반 HTML</label>
<label><input type="radio" name="format" value="time">HTML time</label>
<label><input type="radio" name="format" value="markup">HTML + JSON-LD</label>
<label><input type="radio" name="format" value="json">JSON</label>
</div></fieldset>
<label for="output">코드</label>
<textarea id="output" spellcheck="false" readonly autocomplete="off"></textarea>
<button id="selectAll" type="button" disabled>코드 전체 선택</button>
<p class="note" id="tip"></p>
</section>
</div>
<footer>입력은 이 페이지에서만 처리합니다. 상품 주소, 옵션 연결, 행사의 실제 적용 여부는 직접 확인하세요. 이 도구는 공지를 게시하거나 알림을 보내지 않습니다. 상품 일정을 공개해도 구매자의 알림 동의가 생기지 않습니다.</footer>
</main>
<script>
"use strict";
const example = __PUBLIC_EXAMPLE__;
const $ = id => document.getElementById(id);
const inputs = ["sku","feed","saved"];
const manualApproval = $("approvalText").textContent;
let demo = false;
let expiry = 0;
let timer;
function instant(text) {
  const match = /^(20\d\d)-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d)(?:\.0{1,9})?)?(Z|[+-]\d\d:?\d\d)$/.exec(text);
  if (!match) return null;
  const [,year,month,day,hour,min,sec="00",zone] = match;
  const wall = Date.UTC(+year,+month-1,+day,+hour,+min,+sec);
  const expected = year+"-"+month+"-"+day+"T"+hour+":"+min+":"+sec;
  if (new Date(wall).toISOString().slice(0,19)!==expected) return null;
  const offset = zone.replace(":","");
  if (offset==="Z") return wall;
  const mm=Number(offset.slice(-2)), minutes=Number(offset.slice(1,3))*60+mm;
  if (offset==="-0000" || mm>=60 || minutes>840) return null;
  return wall-(offset[0]==="-"?-1:1)*minutes*60000;
}
const utc = time => new Date(time).toISOString().slice(0,19)+"Z";
function message(time,korean) {
  const stamp=utc(time+(korean?9*3600000:0));
  if (!korean) return stamp.slice(0,19).replace("T"," ")+" UTC";
  return stamp.slice(0,4)+"년 "+stamp.slice(5,7)+"월 "+stamp.slice(8,10)+"일 "+
    stamp.slice(11,13)+"시 "+stamp.slice(14,16)+"분 "+stamp.slice(17,19)+"초 (한국 시각)";
}
function render(sku,time,style,korean) {
  const validFrom = utc(time), hint={sku,validFrom};
  if (style==="json") return JSON.stringify(hint);
  const copy=message(time,korean);
  const visible=style==="time"?'<time datetime="'+validFrom+'">'+copy+'</time>':copy;
  const body="<p>"+sku+" 할인 시작 예정 · "+visible+"</p>";
  if (style!=="markup") return body;
  const schema={"@context":"https://schema.org","@type":"Offer",...hint};
  return body+'<script type="application/ld+json">'+JSON.stringify(schema)+'<\/script>';
}
function resetOutput() {
  clearTimeout(timer);
  expiry=0;
  $("selectAll").disabled=true;
  $("output").value="";
  $("preview").hidden=true;
  $("preview").textContent="";
  $("error").textContent="";
  $("result").dataset.state="empty";
  $("status").textContent="세 값을 입력하고 공개 범위를 확인하세요.";
  for (const id of inputs) $(id).removeAttribute("aria-invalid");
}
function fail(reason,...ids) {
  $("approved").checked=false;
  $("result").dataset.state="invalid";
  $("status").textContent="입력한 내용을 다시 확인하세요.";
  $("error").textContent=reason;
  for (const id of ids) $(id).setAttribute("aria-invalid","true");
}
function update() {
  resetOutput();
  const chosen = name => document.querySelector("input[name="+name+"]:checked").value;
  const style=chosen("format"), korean=chosen("zone")==="ko";
  $("tip").textContent={
    plain:"사람이 읽을 문장만 표시합니다.",
    time:"같은 문장에 기계가 읽을 UTC 시각을 넣습니다.",
    markup:"보이는 문장은 유지하고 같은 정보를 JSON-LD로 덧붙입니다. 검색 노출을 보장하지 않습니다.",
    json:"에이전트용 데이터에 UTC 시각을 씁니다. 표시 기준을 바꿔도 JSON은 같습니다."
  }[style];
  $("clock").textContent=demo?
    "가상 실습 · 기준 "+example.at+" · 입력을 바꾸면 실제 시계로 돌아갑니다.":
    "기기 시계 기준으로 지금부터 31일 안에 시작할 행사만 다룹니다.";
  $("approvalText").textContent=demo?"공개가 승인된 가상 예시로만 연습합니다.":manualApproval;
  const sku=$("sku").value;
  if (inputs.some(id=>!$(id).value)) {
    if ($("approved").checked) fail("상품 코드와 두 시각이 모두 필요합니다.",...inputs.filter(id=>!$(id).value));
    return;
  }
  if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/.test(sku)) return fail("상품 코드를 확인하세요.","sku");
  const feed=instant($("feed").value), saved=instant($("saved").value);
  if (feed===null || saved===null) return fail("날짜, 시각, 시차를 확인하세요. 초 미만의 차이는 지원하지 않습니다.",
    ...["feed","saved"].filter(id=>instant($(id).value)===null));
  if (feed!==saved) return fail("두 기록의 시작 시각이 다릅니다. 원본을 대조하세요.","feed","saved");
  const now=demo?instant(example.at):Date.now();
  if (feed<=now || feed>now+31*86400000 || !utc(feed).startsWith("20"))
    return fail("지금보다 늦고 31일 이내인 2000~2099년 UTC 시각만 쓸 수 있습니다.","feed","saved");
  if (!$("approved").checked) {
    $("result").dataset.state="pending";
    $("status").textContent="시각이 일치합니다. 공개 승인 여부를 확인하세요.";
    return;
  }
  $("result").dataset.state="ready";
  $("status").textContent=(demo?"가상 실습 · ":"")+"시각 일치 · "+utc(feed);
  $("preview").textContent=sku+" 할인 시작 예정 · "+message(feed,korean);
  $("preview").hidden=style==="json";
  $("output").value=render(sku,feed,style,korean);
  $("selectAll").disabled=false;
  if (!demo) {
    expiry=feed;
    scheduleExpiry();
  }
}
function scheduleExpiry() {
  const left=expiry-Date.now();
  if (left<=0 || left>31*86400000) {update();return;}
  timer=setTimeout(scheduleExpiry,Math.min(60000,left+1));
}
function loadSample(useDemo) {
  demo=useDemo;
  for (const id of inputs) $(id).value=demo?example[id]:"";
  $("approved").checked=false;
  document.querySelector('[value="plain"]').checked=true;
  document.querySelector('[value="ko"]').checked=true;
  update();
}
for (const id of inputs) $(id).addEventListener("input",()=>{
  demo=false;
  $("approved").checked=false;
  update();
});
for (const control of document.querySelectorAll("input[type=radio],input[type=checkbox]"))
  control.addEventListener("change",update);
$("sample").onclick=()=>loadSample(true);
$("clear").onclick=()=>{loadSample(false);$("sku").focus();};
$("selectAll").onclick=()=>{
  if (expiry && Date.now()>=expiry) update();
  if ($("selectAll").disabled) return;
  $("output").focus();
  $("output").select();
};
window.addEventListener("pagehide",()=>loadSample(false));
document.addEventListener("visibilitychange",()=>{if (!document.hidden && expiry) update();});
loadSample(false);
</script>
</body>
</html>
