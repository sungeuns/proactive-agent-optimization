"use strict";
const el = (id) => document.getElementById(id),
  data = JSON.parse(el("lab").textContent);
const fmt = (n) => n.toLocaleString("ko-KR");
const methods = {
  cached: "이전 조건으로 먼저 선별",
  retry: "선별한 뒤 최신판 재계산",
  head: "번호 확인 후 선별",
  origin: "원본을 직접 읽고 선별",
};
const text = (id, content) => {
  el(id).textContent = content;
};
function node(tag, value) {
  const n = document.createElement(tag);
  n.textContent = value;
  return n;
}
function render() {
  const intent = el("intent").value,
    s = el("scene").value;
  const pick = (k) => data.cases[s][k][intent];
  const old = pick("cached"),
    current = pick("head"),
    direct = pick("origin"),
    n = old.hits + old.miss;
  text("metric", n + "건 중 " + old.hits + "건 → " + current.hits + "건");
  text(
    "take",
    s === "shared"
      ? "번호와 가격표가 함께 늦어 번호 확인으로는 놓친 할인을 복구하지 못했습니다. 원본을 직접 읽으면 " +
          direct.hits +
          "건을 찾습니다."
      : s === "offline"
        ? "두 번에 한 번만 접속해 최신판을 확인해도 " +
          current.miss +
          "건을 놓쳤습니다."
        : s === "current"
          ? "이미 최신 가격표를 받았다면 네 방식의 결과가 같습니다."
          : "번호를 먼저 확인했을 때와 원본을 직접 읽었을 때 제때 찾은 건수가 같습니다.",
  );
  el("bars").replaceChildren();
  el("counts").replaceChildren();
  for (const [key, label] of Object.entries(methods)) {
    const p = pick(key),
      row = node("div", ""),
      rail = node("div", ""),
      fill = node("i", "");
    rail.className = "rail";
    fill.style.width = (100 * p.hits) / n + "%";
    rail.append(fill);
    row.append(node("span", label), rail, node("strong", p.hits + "/" + n));
    el("bars").append(row);
    const tr = node("tr", "");
    for (const x of [label, p.miss, p.extra, p.offer, p.head, p.cart])
      tr.append(node("td", x));
    el("counts").append(tr);
  }
  steps(intent === "campaign" ? 6 : 8);
}
function steps(i) {
  const chosen = el("intent").value;
  const on = (mode, n) => data.cards.positions[mode + "-" + chosen].includes(n);
  const tag = (m) => (on(m, i) ? "표시" : "표시 안 함");
  const price = (index) =>
    data.prices[index - 1] === null
      ? "행사 중단"
      : fmt(data.prices[index - 1]) + "원";
  const buttons = Array.from(el("steps").children);
  for (let n = 1; n <= 13; n++) {
    const button = buttons[n - 1];
    button.classList.toggle("active", on("head", n));
    button.setAttribute("aria-pressed", String(n === i));
    button.setAttribute(
      "aria-label",
      n +
        "번째 변경, " +
        price(n) +
        ", 번호 확인 후 " +
        (on("head", n) ? "표시" : "표시 안 함"),
    );
  }
  const desc = {
    1: "처음으로 한도 안에 들어왔습니다.",
    4: "쿠폰을 중단한 동안에는 알리지 않았습니다.",
    6: "이전과 같은 가격과 코드로 새 행사가 열렸습니다.",
    7: "배송비 포함 금액이 10만 원을 넘었습니다.",
    8: "마지막으로 알린 99,000원보다 3,000원 낮아졌습니다.",
    9: "직전 표시 금액보다 500원만 낮아졌습니다.",
    10: "직전 인하 알림보다 1,000원 저렴해졌습니다.",
    11: "한 번 더 1,000원 저렴해졌습니다.",
    13: "새 행사가 시작됐지만 최종 금액은 그대로입니다.",
  };
  const note =
    chosen === "saving" || [1, 4, 6, 7, 13].includes(i) ? desc[i] : null;
  el("inspect").replaceChildren(
    node("strong", i + "번째 변경 · " + price(i)),
    node(
      "p",
      note ||
        (chosen === "saving"
          ? "마지막으로 알린 금액보다 더 저렴해지지 않았습니다."
          : "같은 행사의 조건을 바꿔도 새 행사로 세지 않습니다."),
    ),
    node(
      "p",
      "이전 조건 우선 " +
        tag("cached") +
        " · 번호 우선 " +
        tag("head") +
        " · 직접 조회 " +
        tag("origin"),
    ),
  );
  const c = data.cards;
  text(
    "timing",
    "매장 편집 시작부터 첫 표시까지 " +
      c.first_ms.join("~") +
      "ms, 정확한 금액을 연속으로 확인한 시간은 " +
      fmt(c.min_ms) +
      "~" +
      fmt(c.max_ms) +
      "ms였습니다.",
  );
}
function costs() {
  const p = data.traffic[el("polls").value];
  text(
    "cost",
    "원본 직접 " +
      fmt(p.full_bytes) +
      " B · 번호 우선 " +
      fmt(p.refresh_bytes) +
      " B",
  );
  text(
    "trade",
    "번호부터 읽으면 JSON 본문은 " +
      fmt(Math.abs(p.refresh_bytes - p.full_bytes)) +
      "바이트 " +
      (p.refresh_bytes < p.full_bytes ? "줄고" : "늘고") +
      " 요청은 " +
      p.full_reads +
      "회에서 " +
      p.refresh_reads +
      "회로 늘었습니다. 통신 헤더와 연결 비용은 제외했습니다.",
  );
}
for (let i = 1; i <= 13; i++) {
  const button = node("button", i);
  button.type = "button";
  button.addEventListener("click", () => steps(i));
  el("steps").append(button);
}
const { once, positive, all } = data.race;
text(
  "race",
  "장바구니 확인 직전에 행사가 바뀌도록 만든 시험입니다. 적격 " +
    all.eligible +
    "건 중 최초 검산만 하면 " +
    once.hits +
    "건, 검산한 상품을 한 번 더 확인하면 " +
    positive.hits +
    "건, 처음에 제외한 상품까지 확인하면 " +
    all.hits +
    "건을 찾았습니다. 두 번 연속 변경되면 재시도를 멈추고 표시를 보류합니다.",
);
for (const key of ["scene", "intent"])
  el(key).addEventListener("change", render);
el("polls").addEventListener("change", costs);
for (const [id, source, file, type] of [
  ["zip", "bundle", "OfferWatch-FreshCheck.zip", "application/zip"],
  ["guide", "manual", "START.ko.md", "text/markdown"],
]) {
  el(id).addEventListener("click", () => {
    const bytes = Uint8Array.from(atob(el(source).textContent), (c) =>
      c.charCodeAt(0),
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([bytes], { type }));
    a.download = file;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  });
}
render();
costs();
