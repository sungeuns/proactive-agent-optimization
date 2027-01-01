"use strict";
const el = (id) => document.getElementById(id),
  form = el("configure");
const clock = (t) =>
  new Date(t).toLocaleTimeString("ko-KR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
function choice() {
  return { limit: Number(form.elements.limit.value), style: el("style").value };
}
function preview() {
  const { style, limit } = choice();
  const rows = Array.from({ length: limit }, (_, i) => [
    "WX-" + (105 - i),
    98600 + i * 100,
  ]);
  const msg = shelfFormat(rows, style);
  el("title").textContent = msg.title;
  el("body").textContent = msg.message;
}
function render(job) {
  el("receipt").hidden = true;
  el("items").replaceChildren();
  form.hidden = !!job;
  el("reset").hidden = !job;
  el("status").textContent = "";
  if (!job) return;
  const e = job.events[0];
  el("reset").textContent = "기록 지우고 다시 시작";
  if (!e) {
    const late = Date.now() >= job.times[0] + 10000;
    el("status").textContent = late
      ? "확인 기한이 지나 알림을 보류했어요."
      : clock(job.times[0]) + "에 한 번 확인해요. 이 창을 닫아도 돼요.";
    if (!late) el("reset").textContent = "예약 취소하고 지우기";
    return;
  }
  if (e.state === "hold") {
    el("status").textContent = "조건을 확인하지 못해 알림을 보류했어요.";
    return;
  }
  if (e.state !== "registered") {
    el("status").textContent =
      "가격을 확인하고 있어요. 확인을 완료하지 못하면 알리지 않아요.";
    return;
  }
  el("stamp").textContent = clock(e.accepted);
  el("heading").textContent = "재할인 " + e.items.length + "개";
  el("notice").textContent =
    "브라우저에 등록했어요. 실제 알림에는 일부 상품만 보일 수 있어요.";
  el("receipt").hidden = false;
  for (const [id, total] of e.items) {
    const li = document.createElement("li"),
      price = document.createElement("strong");
    price.textContent = total.toLocaleString("ko-KR") + "원";
    li.append(id, price);
    el("items").append(li);
  }
}
async function change(payload) {
  const b = document.querySelectorAll("button");
  b.forEach((x) => (x.disabled = true));
  try {
    const result = await chrome.runtime.sendMessage(payload);
    if (!result?.ok) throw Error();
    render((await chrome.storage.local.get("job")).job);
  } catch {
    el("status").textContent =
      "설정을 완료하지 못했어요. 알림 권한과 브라우저 상태를 확인해 주세요.";
  } finally {
    b.forEach((x) => (x.disabled = false));
  }
}
form.onchange = preview;
form.onsubmit = (e) => {
  e.preventDefault();
  void change({ type: "start", ...choice() });
};
el("reset").onclick = () => change({ type: "stop" });
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.job) render(changes.job.newValue);
});
preview();
chrome.storage.local.get("job").then(({ job }) => render(job));
