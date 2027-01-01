"use strict";
(() => {
  const $=id=>document.getElementById(id), op=window.OfferOpening;
  let ko=(new URLSearchParams(location.search).get("lang") || document.documentElement.dataset.default)==="ko";
  const t=(en,kr)=>ko?kr:en;
  const controls=["lag","wait","display"];
  const start=8*3600+58*60;
  const seconds=n=>n+t(" s","초");
  const clock=v=>op.iso(v).slice(11,19);
  const set=(key,msg)=>{$(key).textContent=msg;};
  const original=[...document.querySelectorAll("[data-ko]")].map(x=>[x,x.textContent]);

  function inspect(){
    let dates=null;
    try {
      const at=OfferReader.instant($("at").value);
      dates=OfferWindow.extract($("raw").value,$("sku").value,$("currency").value,at);
    } catch { /* Unknown timing is intentionally withheld. */ }
    const stamp=x=>new Date(x*1000).toISOString().replace(".000Z","Z");
    set("dates",dates ? t("Future interval in UTC · ","UTC 기준 행사 구간 · ")+
      stamp(dates.start)+" → "+stamp(dates.end)+t(" · end excluded"," · 종료 시각 제외") :
      t("No confirmed future interval. Check the exact SKU, currency, observation, validFrom and validThrough with offsets.",
      "확인된 미래 일정이 없습니다. 옵션 코드와 통화, 관측 시각, 시간대를 포함한 validFrom과 validThrough를 확인하세요."));
  }

  function timeline(h,a,b) {
    const target=$("timeline");
    target.replaceChildren();
    const x=s=>50+3.7*s;
    const add=(tag,attrs,content)=>{
      const elem=document.createElementNS("http://www.w3.org/2000/svg",tag);
      for(const [k,v] of Object.entries(attrs)) elem.setAttribute(k,String(v));
      if(content) elem.textContent=content;
      target.append(elem);
    };
    const active=Array.from({length:120},(_,i)=>i).filter(i=>h.checkout(start+i)===700000);
    if(active.length) add("rect",{x:x(active[0]),y:24,width:3.7*active.length,height:98,rx:6,fill:"#226864"});
    for (const i of [0,30,60,90,120]) {
      add("line",{x1:x(i),x2:x(i),y1:20,y2:128,stroke:"#b2c1dc","stroke-opacity":.45,"stroke-dasharray":"3 5"});
      add("text",{x:x(i),y:149,fill:"#dce6f7","text-anchor":"middle"},i%60 ? "+30s" : clock(start+i).slice(0,5));
    }
    [a,b].forEach((row,i)=>{
      const y=52+i*46;
      add("text",{x:13,y:y+5,fill:"#fff","font-size":19},i?"B":"A");
      add("line",{x1:38,x2:510,y1:y,y2:y,stroke:"#9eb1cd","stroke-width":1.5});
      for (const at of row.reads) if (at>=start && at<=start+120)
        add("circle",{cx:x(at-start),cy:y,r:7,fill:"#ffcf60",stroke:"#122340","stroke-width":2});
      if(row.display!==null) {
        const p=x(row.display-start);
        add("path",{d:"M"+p+" "+(y-7)+"l7 7 -7 7 -7 -7z",fill:row.invalid?"#ff9a79":"white",stroke:"#122340","stroke-width":1.5});
      }
    });
  }

  function draw(){
    const [lag,offset,delay]=controls.map(id=>Number($(id).value));
    controls.forEach(id=>set(id+"-value",seconds($(id).value)));
    const spec={start,duration:120,lag,caseName:$("scenario").value,layout:1};
    const mode=$("reader").value;
    const place=$("move").value==="far"?op.protectedTimes:op.appointments;
    const verify=$("verify").value;
    const run=(h,hint)=>{
      const times=place(hint,offset);
      if (verify==="off") return op.simulate(h,times,delay);
      return op.simulate(h,op.reserve(times,hint,offset),delay,
        verify==="same" ? at=>h.current(at).total : h.confirm);
    };
    const h=op.history(spec), {a,b}=op.pages(spec);
    const left=op.decode(a,mode), right=op.decode(b,mode);
    const A=run(h,left), B=run(h,right);
    for(const [k,v] of [["a",A],["b",B]]) {
      const seen=v.reads.filter(at=>at>=start && at<=start+120);
      let message=seen.length ? t("Read ","조회 ")+seen.map(clock).join(", ") :
        t("No check in view","이 구간에 조회 없음");
      if(v.display!==null) message+=" · "+t("Display ","표시 ")+clock(v.display);
      message+=" · "+t(v.reads.length+" reads","총 "+v.reads.length+"회");
      set(k+"-text",message);
      $(k+"-score").className=v.hit?"hit":v.invalid?"invalid":"";
      set(k+"-score",v.hit?t("Correct","정확"):v.invalid?t("Incorrect","오알림"):
        v.withheld?t("Blocked","표시 보류"):
        spec.caseName==="revoked"?t("Revoked","취소됨"):
        h.eligible?t("Missed","놓침"):t("Quiet","조용함"));
    }
    timeline(h,A,B);
    let note;
    if (A.invalid||B.invalid) note=t("The displayed price was unavailable at checkout. A schedule alone cannot verify the price.",
      "알림이 뜰 때 결제 가능한 가격이 달랐습니다. 일정만으로는 결제액을 검증할 수 없습니다.");
    else if(A.withheld||B.withheld) note=t("The second quote disagreed. The agent used one of four calls to check the price and withheld the alert.",
      "두 번째 확인에서 가격이 달라 표시를 보류했습니다. 네 번 중 한 번을 최종 확인에 사용했습니다.");
    else if(spec.caseName==="revoked" && (A.hit||B.hit)) note=t("The alert appeared before permission ended. An earlier revocation would stop it.",
      "취소되기 전에 알림이 표시됐습니다. 표시 시각 이전에 취소하면 알림을 중단합니다.");
    else if(spec.caseName==="revoked" || spec.caseName==="interest") note=t("Permission is missing or ended before display. A date cannot authorize an alert.",
      "알림 권한이 없거나 표시 전에 종료됐습니다. 판매자 일정이 알림 권한을 부여하지는 않습니다.");
    else if(!h.eligible) note=t("No qualifying sale occurred. Both agents should stay quiet.","조건에 맞는 할인이 없었습니다. 양쪽 모두 알리지 않아야 합니다.");
    else if(Boolean(left)===Boolean(right)) note=t("This reader gets the same timing signal from both pages. The extra markup changes nothing.",
      "두 페이지에서 얻은 일정 정보가 같습니다. 이 판독기에서는 추가 마크업이 결과를 바꾸지 않습니다.");
    else if(B.hit) note=t("The extra interval moved one check into the sale. Try a 30-second activation lag.",
      "추가한 일정 덕분에 행사 중에 조회했습니다. 가격 반영 지연을 30초로 바꿔 보세요.");
    else if (offset<lag) note=t("The scheduled read came before the price changed. Move the check later while leaving time to display.",
      "가격이 바뀌기 전에 조회했습니다. 알림을 표시할 시간을 남기고 조회를 늦춰 보세요.");
    else note=t("The offer ends before the alert can appear, or exactly as it appears. Try a shorter wait.",
      "표시 시각이 종료 시각과 같거나 더 늦습니다. 조회 대기 시간을 줄여 보세요.");
    set("explain",note);
    let before=0, after=0;
    // Both reader decisions depend only on the template. Shift the same
    // interpreted interval to each minute without reparsing the page.
    for(let n=0;n<360;n++){
      const at=21600+n*60, history=op.history({...spec,start:at});
      const hint={start:at,end:at+120};
      before+=Number(run(history,left&&hint).hit);
      after+=Number(run(history,right&&hint).hit);
    }
    set("sweep",before+" → "+after);
    set("compact",t("Hits ","유효 알림 ")+before+" → "+after);
  }

  function localize(){
    document.documentElement.lang=t("en","ko");
    document.title=t("OfferWatch · Sale timing","OfferWatch · 행사 시각 실험");
    for(const [el,en] of original) el.textContent=t(en,el.dataset.ko);
    $("lang").lang=t("ko","en");
    set("lang",t("한국어","English"));
    $("timeline").setAttribute("aria-label",t("Checks and displays from 08:58 to 09:00","08시 58분부터 09시까지 조회와 표시 시각"));
    draw();
    if($("dates").textContent) inspect();
  }
  $("lang").onclick=()=>{ko=!ko;localize();};
  for(const id of [...controls,"scenario","reader","move","verify"]) $(id).oninput=draw;
  $("reset").onclick=()=>{
    for(const el of document.querySelectorAll(".settings select")) el.selectedIndex=0;
    for(const id of controls) $(id).value=$(id).defaultValue;
    draw();
  };
  $("raw").value=JSON.stringify(op.period(start,start+120),null,2);
  for(const id of ["sku","currency","at","raw"]) $(id).oninput=()=>set("dates","");
  $("check").onclick=inspect;
  localize();
})();
