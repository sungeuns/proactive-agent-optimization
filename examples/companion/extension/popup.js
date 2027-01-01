"use strict";
const labels={
  new:"승인 전",armed:"기기에 맡겼습니다.",checking:"개인 견적 확인 중",
  sending:"화면에 요청 중",sent:"알림 서버가 접수했습니다. 실제 표시는 확인되지 않았습니다.",
  stopped:"철회됨",expired:"시간이 부족해 종료했습니다.",declined:"구매 조건이 맞지 않습니다.",
  uncertain:"결과 미확인 · 다시 보내지 않습니다."
};
const start=document.querySelector("#start"),stop=document.querySelector("#stop");
const summary=document.querySelector("#summary");
async function ask(action){
  start.disabled=stop.disabled=true;
  try{
    const result=await chrome.runtime.sendNativeMessage("org.offerwatch.once",{action});
    if(!result.ok||!Object.hasOwn(labels,result.status))throw Error();
    summary.textContent=labels[result.status];
    summary.dataset.status=result.status;
    start.disabled=result.status!=="new";
    stop.disabled=!["armed","checking","sending","sent"].includes(result.status);
  }catch{
    summary.dataset.status="unknown";
    summary.textContent="연결을 확인할 수 없습니다. 창을 다시 열어 상태를 확인하세요.";
  }
}
start.onclick=()=>ask("arm");
stop.onclick=()=>ask("stop");
ask("status");
