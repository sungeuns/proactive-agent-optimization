"use strict";
const el = (id) => document.getElementById(id);
const why = {
  verify: "배송비 검산 후보",
  absent: "할인 목록에 없음",
  waiting: "이력 갱신 대기",
  unknown: "정상가 기록 없음",
  early: "등록 뒤 근거 없음",
  duplicate: "알린 뒤 새 근거 없음",
  price: "정상가 이상",
  budget: "단가만으로 예산 초과",
  limit: "검산 수 제한",
};
let amended = false,
  example = true,
  activeDownload = null;
const versions = new Map();
function number(key) {
  const s = el(key).value;
  if (!/^[1-9][0-9]{0,12}$/.test(s)) throw Error();
  return Number(s);
}
function resetOutput() {
  activeDownload = null;
  el("items").replaceChildren();
  for (const id of ["headline", "explain", "notice", "size"])
    el(id).textContent = "";
  el("big").textContent = "보류";
  el("download").disabled = true;
}
function draw() {
  resetOutput();
  el("label").textContent = example
    ? "예시 가격표 · 모의 확인"
    : "직접 입력 · 모의 확인";
  for (const k of ["wait", "amend"])
    el(k).setAttribute("aria-pressed", String((k === "amend") === amended));
  let stage = 0;
  try {
    const wait = el("delay").value.trim();
    const { page, patch } = offerWatchInbox.publish(
      el("shop").value,
      number("end"),
      wait ? wait.split(",").map((k) => k.trim()) : [],
    );
    const packet = JSON.stringify([page, patch]) + "\n";
    el("size").textContent =
      "공개 가격표 " +
      JSON.stringify(page).length +
      " B · 보정분 " +
      (patch ? JSON.stringify(patch).length : 0) +
      " B";
    activeDownload = packet;
    el("download").disabled = false;
    if (!el("allow").checked) {
      el("headline").textContent = "개인 조건 대조를 껐습니다.";
      el("explain").textContent = "판매자용 파일만 만들 수 있습니다.";
      return;
    }
    stage = 1;
    const at = number("at"),
      limit = number("limit");
    const score = offerWatchInbox.review(
      page,
      amended ? patch : null,
      el("private").value,
      at,
      limit,
      true,
    );
    const rows = score.decisions;
    el("headline").textContent =
      "관심 상품 " + rows.length + "개 중 배송비를 검산할 후보";
    el("big").textContent = score.check.length + "개";
    const n = (key) => rows.filter((r) => r[1] === key).length;
    const parts = [
      "알린 뒤 새 근거 없음 " + n("duplicate") + "개",
      "이력 대기 " + n("waiting") + "개",
      "정상가 미확인 " + n("unknown") + "개",
    ];
    el("explain").textContent = parts.join(" · ");
    for (const [sku, reason, unit] of rows) {
      const card = document.createElement("div");
      card.className = "unit " + reason;
      for (const [tag, value] of [
        ["b", sku],
        ["span", unit === null ? "—" : unit.toLocaleString("ko-KR") + "원"],
        ["small", why[reason]],
      ]) {
        const d = document.createElement(tag);
        d.textContent = value;
        card.appendChild(d);
      }
      el("items").appendChild(card);
    }
  } catch {
    el("notice").textContent =
      stage === 0
        ? "판매자 CSV, 대기 목록과 유효 기한을 확인하세요."
        : "개인 CSV와 모의 확인 시각을 확인하세요. 최종 관측 시각부터 가격표 기한 전까지 선택할 수 있어요.";
  }
}
function invalidate(k) {
  versions.set(k, (versions.get(k) || 0) + 1);
  return versions.get(k);
}
function loadExample(clear) {
  for (const k of ["shop", "private"]) invalidate(k);
  for (const id of ["shopFile", "privateFile"]) el(id).value = "";
  example = !clear;
  amended = false;
  el("shop").value = clear ? "" : exampleShop;
  el("private").value = clear ? "" : examplePrivate;
  el("delay").value = clear ? "" : "WX-103,WX-104,WX-105,WX-107,WX-108";
  el("end").value = clear ? "" : "1767657600000";
  el("at").value = clear ? "" : "1767571205000";
  el("limit").value = "5";
  el("allow").checked = !clear;
  draw();
  if (clear) {
    el("notice").textContent = "";
    el("headline").textContent = "입력을 지웠습니다.";
  }
}
for (const [file, key] of [
  ["shopFile", "shop"],
  ["privateFile", "private"],
]) {
  el(file).addEventListener("change", async () => {
    const f = el(file).files[0];
    if (!f) return;
    const rev = invalidate(key);
    el(key).value = "";
    el(file).value = "";
    example = false;
    el("allow").checked = false;
    if (key === "shop") {
      el("delay").value = "";
      el("end").value = "";
      amended = false;
    }
    draw();
    try {
      if (f.size > 524288) throw Error();
      const s = new TextDecoder("utf-8", { fatal: true }).decode(
        await f.arrayBuffer(),
      );
      if (rev !== versions.get(key)) return;
      el(key).value = s;
      el("allow").checked = false;
      draw();
    } catch {
      if (rev === versions.get(key))
        el("notice").textContent = "512 KiB 이하 UTF-8 CSV를 열어 주세요.";
    }
  });
}
for (const key of ["shop", "private", "delay", "end", "at", "limit", "allow"]) {
  el(key).addEventListener("input", () => {
    if (key === "shop" || key === "private") invalidate(key);
    if (key !== "allow") example = false;
    draw();
  });
}
el("amend").onclick = () => {
  amended = true;
  draw();
};
el("wait").onclick = () => {
  amended = false;
  draw();
};
el("sample").onclick = () => loadExample(false);
el("clear").onclick = () => loadExample(true);
el("download").onclick = async () => {
  draw();
  if (!activeDownload) return;
  const packet = activeDownload;
  let publicText;
  try {
    const body = packet.trim();
    const bytes = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(body),
    );
    if (activeDownload !== packet) return;
    const sum = Array.from(new Uint8Array(bytes), (b) =>
      b.toString(16).padStart(2, "0"),
    ).join("");
    publicText = JSON.stringify([...JSON.parse(body), sum]) + "\n";
  } catch {
    el("notice").textContent =
      "이 브라우저에서는 파일 일치 여부를 검사할 수 없어 저장을 보류했습니다.";
    return;
  }
  const url = URL.createObjectURL(
    new Blob([publicText], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.download = "offerwatch-public.json";
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};
loadExample(false);
