"use strict";
const el = (id) => document.getElementById(id);
const db = JSON.parse(el("records").textContent);
const modes = {
  once: "처음 카트만",
  cart: "카트 두 번 추가",
  site: "두 구역 모두 중단",
  zone: "내 구역 신호만",
  read: "최신 가격표 대조",
  mixed: "가격표와 카트 병행",
};
const scenes = {
  steady: "가격이 그대로 유지됨",
  fee: "대기 중 첫째 구역 인상",
  edge: "표시 직전 둘째 구역 인상",
  unit: "두 구역 상품가 인상",
  lost: "첫째 구역 변경 신호 유실",
  silent: "매장 기록에서 인상 누락",
  held: "마지막 재고 보류",
  restored: "화면이 뜨기 전에 원래 금액으로 복귀",
  visible: "표시 중 첫째 구역 인상",
  dropped: "표시 중 신호 유실",
  slow: "표시 중 신호 지연",
  final: "마지막 카트 확인 뒤 인상",
};
let selected = "mixed";
for (const [key, name] of Object.entries(scenes))
  el("scene").add(new Option(name, key));
el("scene").value = "edge";
const text = (id, v) => {
  el(id).textContent = v;
};
const ms = (t) => (t > 0 ? "+" : "") + t.toLocaleString("ko-KR") + "ms";
const label = (r) =>
  r.hit
    ? "정확히 표시"
    : r.wrong
      ? r.ack
        ? "오표시 후 확인"
        : "오표시 후 회수"
      : r.blocked
        ? "표시 전 차단"
        : "정상 알림 누락";
function create(root, tag, s, cls) {
  const node = document.createElement(tag);
  node.textContent = s;
  node.className = cls || "";
  root.append(node);
  return node;
}
function plot(r) {
  const root = el("timeline");
  root.replaceChildren();
  const reference = db.rows.find(
    (v) => v.scene === r.scene && v.zone === r.zone && v.mode === "once",
  );
  if (r.mode !== "once") {
    const strip = create(root, "div", "", "track strip");
    for (const [key, ts] of reference.samples)
      if (key === "expected")
        for (const t of ts) {
          const point = create(
            strip,
            "i",
            "",
            reference.first_change != null && t >= reference.first_change
              ? "bad"
              : "",
          );
          point.style.left = (t + 750) / 26 + "%";
        }
    create(strip, "small", "처음 카트만", "tag");
  }
  const track = create(root, "div", "", "track primary");
  create(track, "small", "선택 방식", "tag");
  const mark = (type, t) => {
    const v = create(track, "span", "", type);
    v.style.left = (t + 750) / 26 + "%";
  };
  for (const [key, times] of r.samples)
    if (key === "expected")
      for (const t of times)
        mark(
          "point" +
            (r.first_change != null && t >= r.first_change ? " bad" : ""),
          t,
        );
  mark("line", 0);
  if (r.first_change != null) mark("line bad", r.first_change);
  const axis = create(root, "div", "", "axis");
  for (const v of ["−750ms", "0ms", "＋1,850ms"]) create(axis, "span", v);
  root.setAttribute(
    "aria-label",
    label(r) +
      " · " +
      (r.first === null ? "관측된 카드 없음" : "첫 화면 " + ms(r.first)) +
      " · 닫기 요청 " +
      ms(r.close),
  );
}
function render() {
  const scene = el("scene").value,
    zone = el("zone").value;
  const rows = db.rows.filter((r) => r.scene === scene && r.zone === zone);
  const r = rows.find((x) => x.mode === selected);
  Object.assign(el("detail").dataset, {
    mode: selected,
    scene,
    zone,
    wrong: String(r.wrong),
  });
  text("method", modes[selected]);
  text("verdict", label(r));
  const note = r.wrong
    ? "변경 " +
      r.last +
      "ms 뒤에도 이전 금액이 보였고, " +
      r.blank +
      "ms 뒤에 빈 화면을 확인했습니다."
    : r.blocked
      ? "표시 대기 중에 카드를 지웠습니다. 대기열을 풀어도 이전 가격은 보이지 않았습니다."
      : r.hit
        ? "배송 포함 100,000원이 유효했습니다. 대기 해제 " +
          r.first +
          "ms 뒤에 카드가 처음 보였고, 1초 이상 유지됐습니다."
        : "이 구역에서는 100,000원이 여전히 유효했지만 확인 기록이 남지 않았습니다.";
  text("story", note);
  text(
    "change",
    r.first_change == null
      ? scene === "restored" && zone === "63122"
        ? "인상 후 복귀"
        : "유효 유지"
      : ms(r.first_change),
  );
  text("close", ms(r.close));
  text("receipt", r.ack ? "남음" : "없음");
  plot(r);
  el("lines").replaceChildren();
  el("totals").replaceChildren();
  for (const [m, name] of Object.entries(modes)) {
    const v = rows.find((x) => x.mode === m),
      b = create(el("lines"), "button", name);
    b.dataset.mode = m;
    b.setAttribute("aria-pressed", String(m === selected));
    create(b, "span", label(v), v.wrong || (v.expected && !v.hit) ? "bad" : "");
    b.onclick = () => {
      selected = m;
      render();
      el("lines")
        .querySelector('[aria-pressed="true"]')
        .focus({ preventScroll: true });
    };
    const stats = db.totals[m],
      tr = create(el("totals"), "tr", "", selected === m ? "focus" : "");
    for (const n of [
      name,
      stats.hit + "/12",
      stats.blocked + "/8",
      stats.wrong_ack + "건",
    ])
      create(tr, "td", n);
  }
}
el("download").onclick = () => {
  const data = Uint8Array.from(atob(el("binary").textContent.trim()), (v) =>
    v.charCodeAt(0),
  );
  const url = URL.createObjectURL(
    new Blob([data], { type: "application/zip" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "OfferWatch-Sentry.zip";
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
};
el("scene").onchange = el("zone").onchange = render;
text("sha", db.sha);
render();
