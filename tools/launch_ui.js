"use strict";
(()=>{
 const $=id=>document.getElementById(id), clock=()=>Math.floor(Date.now()/1000);
 const WORDS={
   spelling:"공개 유예, 변형 또는 페이지 필드의 철자와 위치를 확인하세요.",format:"파일 구조나 문자 인코딩을 확인하세요.",size:"4 MiB 이하 파일을 선택하세요.",duplicate:"중복된 필드나 빈 제목을 확인하세요.",
   rows:"파일 하나에 1~2,000개 상품만 담아 주세요.",header:"id와 sale_price_effective_date 열이 필요합니다.",columns:"한 행의 열 수가 제목과 다릅니다.",
   partial:"다음 페이지가 있습니다. 전체 범위를 확인하세요.",scope:"매장 주소, 라벨과 언어를 확인하세요.",
   time:"정확한 날짜와 시간대가 필요합니다.",id:"누락·중복된 ID 또는 지원하지 않는 ID입니다.",missing:"할인 시작과 끝이 필요합니다.",
   order:"종료가 시작보다 늦어야 합니다.",range:"시작 시각이 앞으로 30일 이내여야 합니다.",embargo:"아직 공개할 수 없습니다.",
   market:"피드 라벨 또는 언어가 다릅니다.",mapping:"기본 상품 번호로 하나의 매장 상품을 찾을 수 없습니다.",
   sku:"비어 있거나 중복된 SKU, 또는 지원하지 않는 SKU입니다.",stock:"두 파일에서 모두 공개·재고가 확인되는 단순 상품만 선택하세요.",
   link:"상품의 전체 HTTPS 주소가 다르거나 중복됩니다.",gtin:"GTIN 누락, 형식 또는 값이 다릅니다.",
   saved:"매장에 저장된 UTC 시작·종료 시각과 대조하세요.",price:"정상가와 할인가를 원화 정수로 대조하세요."
 };
 let source=null,saved=null,kind=null,example=false,report=null;
 const pending={source:0,saved:0};
 function note(s,error=false){$("message").textContent=s;$("message").classList.toggle("error",error)}
 function lock(){
   $("consent").checked=false;
   for(const id of ["consent","json","html"])$(id).disabled=true;
 }
 function wipe(){
   lock();report=null;
   for(const id of ["issues","entries"]){$(id).replaceChildren();$(id).hidden=true}
   for(const id of ["all","matched","valid"])$(id).textContent="—";
   $("review").textContent="파일 두 장과 매장 정보를 준비하세요.";
 }
 function reset(){
   source=saved=kind=null;example=false;
   for(const key of Object.keys(pending)){pending[key]++;$(key).value=""}
   $("origin").value="";$("language").value="ko";$("label").value="KR";
   wipe();note("예시 또는 파일을 선택하세요.");
 }
 function append(id,text){
   const item=document.createElement("li");item.textContent=text;$(id).append(item);$(id).hidden=false;
 }
 function display(){
   wipe();
   if(source===null){note(saved===null?"예시 또는 파일을 선택하세요.":"매장 파일을 읽었습니다. Google 상품 파일도 선택하세요.");return}
   const opts={source,kind,now:clock(),saved,origin:$("origin").value,language:$("language").value,label:$("label").value};
   let problem;
   try{
     try{report=Launch.audit(opts)}
     catch(e){
       if(saved===null)throw e;
       problem=WORDS[e.message]||WORDS.format;
       report=Launch.audit({...opts,saved:null});
     }
   }catch(e){
     const s=WORDS[e.message]||WORDS.format;
     note("Google 파일 · "+s,true);$("review").textContent="먼저 Google 파일을 확인하세요.";return;
   }
   $("all").textContent=report.rows;
   $("valid").textContent=report.clock.length;
   const ready=saved!==null&&!problem;
   if(ready)$("matched").textContent=report.approved.length;
   const issues=new Map();
   for(const {number,code} of report.reasons){
     if(!issues.has(code))issues.set(code,[]);
     issues.get(code).push(number);
   }
   for(const [code,numbers] of issues){
     append("issues",numbers.length+"건 · "+(WORDS[code]||WORDS.format)+" ("+numbers.slice(0,10).join(", ")+(numbers.length>10?" 외":"")+"행)");
   }
   const text=(example?"가상 매장 · ":"")+"상품 "+report.rows+"건 중 "+report.clock.length+"건의 시간 조건이 맞습니다.";
   note(text+(problem?" 매장 대조를 보류했습니다.":""),!!problem);
   if(problem){$("review").textContent="매장 파일 · "+problem;return}
   if(!ready)return;
   $("review").textContent=(example?"예시 · ":"")+"일치 "+report.approved.length+"건 · 보류 "+report.reasons.length+"건. "+(report.approved.length?"저장할 목록을 확인하세요.":"위의 보류 사유를 확인하세요.");
   for(const {number,id,sku,start} of report.approved)append("entries",number+"행 · "+id+" / "+sku+" · "+Launch.utc(start));
   $("consent").disabled=!report.approved.length;
 }
 function sample(){
   reset();example=true;kind="json";
   const origin="https://offerwatch.invalid", now=clock(), start=Launch.utc(now+600),end=Launch.utc(now+900);
   const products=[],admin=[];
   for(let i=0;i<5;i++){
     const id=11+i,link=origin+"/item/"+id+"/";
     const x={link,availability:"IN_STOCK",price:{amountMicros:"111000000000",currencyCode:"KRW"},salePrice:{amountMicros:"97500000000",currencyCode:"KRW"},salePriceEffectiveDate:{startTime:start,endTime:end}};
     const p={id,sku:"LEAD-"+String.fromCharCode(66+i),permalink:link,type:"simple",parent_id:0,status:"publish",catalog_visibility:"visible",
        regular_price:"111000",sale_price:"97500",date_on_sale_from_gmt:start.slice(0,-1),date_on_sale_to_gmt:end.slice(0,-1),stock_status:"instock",global_unique_id:""};
     if(i===1)x.salePriceEffectiveDate.startTime=start.slice(0,-1);
     if(i===2)x.disclosureDate=start;
     if(i===3)p.sale_price="98000";
     if(i===4)p.date_on_sale_to_gmt=null;
     products.push({offerId:"gla_"+id,contentLanguage:"en",feedLabel:"KR",productAttributes:x});
     admin.push(p);
   }
   source=JSON.stringify({products});saved=JSON.stringify(admin);
   $("language").value="en";$("origin").value=origin;display();
 }
 for(const key of Object.keys(pending))$(key).addEventListener("change",async()=>{
   const file=$(key).files[0];
   if(example)reset();
   const version=++pending[key];
   if(key==="source"){source=null;kind=null}else saved=null;
   wipe();note("파일을 읽는 중입니다.");
   if(!file){display();return}
   try{
     if(file.size>Launch.limit)throw new Error("size");
     const text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
     if(version!==pending[key])return;
     if(key==="source"){
       kind=/\.csv$/i.test(file.name)?"csv":/\.(tsv|txt)$/i.test(file.name)?"tsv":"json";
       source=text;
     }else saved=text;
     display();
   }catch(e){
     if(version!==pending[key])return;
     note(WORDS[e.message]||WORDS.format,true);
     $("review").textContent="파일을 읽지 못했습니다. UTF-8 형식과 크기를 확인하세요.";
   }
 });
 for(const id of ["origin","label","language"])$(id).addEventListener("input",display);
 $("sample").onclick=sample;$("reset").onclick=reset;
 $("consent").onchange=()=>{for(const id of ["json","html"])$(id).disabled=!$("consent").checked};
 function save(name,body,type){
   const blob=new Blob([body],{type}),url=URL.createObjectURL(blob),anchor=document.createElement("a");
   anchor.href=url;anchor.download=name;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
 }
 for(const id of ["json","html"])$(id).onclick=()=>{
   if(!report||$("consent").disabled||!$("consent").checked)return;
   const now=clock();
   if(now<report.now||now-report.now>=900||report.approved.some(r=>r.start<=now)){
     display();$("review").textContent="시간이 지났습니다. 새 자료로 재검사하고 다시 확인하세요.";lock();return;
   }
   save("starts."+id,Launch.exportRows(report,true)[id],id==="json"?"application/json":"text/html");
 };
 $("zip").onclick=()=>save("OfferWatch-Launch.zip",Uint8Array.from(atob("LAUNCH_PAYLOAD"),c=>c.charCodeAt(0)),"application/zip");
 function compare(){
   const target=$("comparison");target.replaceChildren();
   if(["cap","fee","cadence"].some(id=>!$(id).checkValidity()||!$(id).value)){
     target.textContent="금액은 원 단위, 간격은 1~1,440분 사이 정수로 입력하세요.";return;
   }
   const total=97500+Number($("fee").value);
   for(const [label,t] of [["일반 가격 HTML",Number($("cadence").value)*60],["일정 HTML",601],["일정 JSON",601]]){
     const r=document.createElement("div"),title=document.createElement("b"),text=document.createElement("strong");
     title.textContent=label;
     text.textContent=!$("opt").checked?"요청 없음 · 조회와 알림 없음":Math.floor(t/60)+"분 "+t%60+"초 뒤 · "+
       (t<600?"할인 전":t>=900?"할인 종료":total.toLocaleString("ko-KR")+"원 · "+(total>Number($("cap").value)?"상한 초과":"알림 1회"));
     r.append(title,text);target.append(r);
   }
 }
 for(const id of ["cap","fee","cadence","opt"])$(id).oninput=compare;
 const measured=LAUNCH_MEASURED;
 function showTrial(){
   const [stage,caseId]=$("scenario").value.split("/");
   const rows=measured[stage][caseId],traces=$("traces");traces.replaceChildren();
   $("span").textContent={
     delay:"4초 시작 예정 → 11~19초 할인",lost:"4초 시작 예정 → 11~19초 할인 · 정정 유실",
     early:"14초 시작 예정 → 5~13초 할인",short:"4~12초 할인",wide:"4~17초 할인",
     late:"10~18초 할인",above:"4~12초 할인 · 배송 포함 100,001원",cancel:"4초 시작 예정 → 2초에 취소"
   }[caseId];
   const names={html:"일반 가격 HTML",sentence:"가격 HTML + 일정 HTML",regular:"상품 API만",same:"상품 API + 일정 HTML",grouped:"상품 API + 일정 JSON",revised_html:"정정 허용 · HTML",revised_json:"정정 허용 · JSON"};
   for(const [k,label] of Object.entries(names)){
     if(!rows[k])continue;
     const d=rows[k],r=document.createElement("div"),title=document.createElement("b"),v=document.createElement("strong");
     title.textContent=label;
     v.textContent="두 번째 조회 "+(d.second_ms/1000).toFixed(2)+"초 · "+(d.hit?"표시 "+(d.visible_ms/1000).toFixed(2)+"초":d.eligible?"놓침":"알림 보류")+" · 파일 "+d.files+"개";
     r.append(title,v);traces.append(r);
   }
 }
 $("scenario").onchange=showTrial;
 reset();compare();showTrial();
})();
