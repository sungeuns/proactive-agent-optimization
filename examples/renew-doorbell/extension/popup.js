"use strict";
const el = (id) => document.getElementById(id);
const text = {
  ready: "대기 중",
  scheduled: "시작 예정",
  pending: "한 번 검산 중",
  requested: "알림 표시를 요청했습니다.",
  late: "표시할 시간이 부족합니다.",
  cart: "장바구니 품절로 보류했습니다.",
  quiet: "재할인 근거가 없어 알리지 않았습니다.",
  error: "처리가 중단됐습니다. 알림이 남았는지 확인하세요.",
};
async function send(op) {
  try {
    const r = await chrome.runtime.sendMessage({
      op,
      kind: el("kind").value,
      scene: el("scene").value,
      html: el("format").value === "html",
    });
    const message =
      r.reason === "cancel"
        ? "실습을 중지했습니다."
        : r.reason === "error"
          ? text.error
          : r.done && r.status === "requested"
            ? "표시와 종료를 요청했습니다."
            : text[r.status] || text.error;
    el("status").textContent = message;
    el("status").dataset.state = r.reason || r.status;
    el("start").disabled =
      !r.done && ["scheduled", "pending", "requested"].includes(r.status);
  } catch {
    el("status").textContent = text.error;
  }
}
el("start").onclick = () => send("start");
el("cancel").onclick = () => send("cancel");
chrome.storage.onChanged.addListener((_, area) => {
  if (area === "session") send("read");
});
send("read");
