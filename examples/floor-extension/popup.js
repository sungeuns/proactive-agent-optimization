"use strict";
const $=k=>document.getElementById(k);
const steps={read:"문서 조회",check:"견적 조회",skip:"한도 초과로 생략",hold:"보류",expired:"시한 지남",wait:"다음 기회 대기",
  declined:"조건 미달",sent:"알림 요청 완료",sending:"알림 요청 중",error:"확인 실패",late:"남은 시간 부족"};
const states={armed:"승인됨",sent:"모의 알림 요청 완료",stopped:"철회됨",error:"확인 실패",sending:"처리 중",done:"종료"};
async function send(action){
  const reply=await chrome.runtime.sendMessage({action,mode:$("mode").value,scenario:$("scenario").value});
  if(!reply?.ok){$("summary").textContent="작업을 확인할 수 없습니다. 알림 권한을 확인하세요.";return}
  const s=reply.watch;
  const busy=s?.status==="armed"||s?.status==="sending";
  $("start").disabled=busy;$("stop").disabled=!s||s.status==="stopped";
  if(s&&busy){$("mode").value=s.mode;$("scenario").value=s.scenario}
  $("mode").disabled=busy;$("scenario").disabled=busy;
  $("summary").dataset.status=s?.status||"new";
  $("summary").textContent=!s?"승인 전입니다.":states[s.status]+"\n"+s.events.map((e,i)=>
    (i+1)+"차 · "+(e?steps[e.action]:busy?"예약 "+new Date(s.at[i]).toLocaleTimeString("ko-KR"):"미실행")).join("\n");
}
$("start").onclick=()=>send("start");$("stop").onclick=()=>send("stop");
send("status");setInterval(()=>send("status"),1000);
