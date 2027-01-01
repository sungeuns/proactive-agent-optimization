"use strict";
const $ = (id) => document.getElementById(id),
  data = JSON.parse($("payload").textContent);
const labels = {
  tail: [
    "3.1초 뒤 늦게 연장",
    "3초 넘게 새 가격을 기다렸습니다. 마지막 조회를 너무 일찍 마친 비서는 소식을 놓쳤습니다.",
  ],
  short: [
    "바로 연장 · 1.5초 뒤 종료",
    "마감 직후에 본 비서만 1초 이상 표시할 수 있었습니다.",
  ],
  middle: [
    "1.5초 뒤 연장",
    "두 번째 조회 시각이 너무 빠르거나 늦으면 기회를 놓칩니다.",
  ],
  long: [
    "바로 연장 · 5초 유지",
    "첫 마감 시점부터 모든 시간표에 여유가 있었습니다.",
  ],
  missing: ["새 가격표 없음", "과거 가격만으로 새 알림을 만들 수 없습니다."],
  higher: [
    "배송비 1원 인상",
    "배송비 포함 100,001원입니다. 다시 읽어도 예산 밖입니다.",
  ],
  revoked: [
    "사용자가 구독 철회",
    "새 가격표가 도착하기 전에 사용자가 알림 동의를 철회했습니다.",
  ],
};
const names = {
  front: "0초 · 0.8초",
  mid: "0초 · 1.65초",
  back: "0초 · 3.3초",
  two: "1.65초 · 3.3초",
  poll: "0.1초마다",
  listen: "변경 구독",
};
const profiles = {
  html: "현재가 HTML",
  offers: "현재가 JSON-LD",
  last: "바로 전 가격 한 건",
  text: "HTML에 이력 추가",
  marked: "JSON-LD에 이력 추가",
  carry: "첫 마감 전에만 이력",
  once: "이력 + 직후 한 번",
  wait: "이력 + 0.8초에 한 번",
  scout: "중간에 한 번 더 방문",
  stop: "이력 후 재조회 없음",
};
const count = (n) => n.toLocaleString("ko-KR");
function add(parent, tag, txt = "", cls = "") {
  const child = document.createElement(tag);
  child.textContent = txt;
  child.className = cls;
  parent.append(child);
  return child;
}
function table(id, values) {
  const el = add($(id), "tr");
  values.forEach((v, i) => add(el, "td", v, i === 1 ? "best" : ""));
}
function ratio(x) {
  return x.hit + "/" + x.expected;
}
for (const [key, [text]] of Object.entries(labels))
  add($("scene"), "option", text).value = key;
for (let i = 0; i <= 5; i++)
  add($("scale"), "span", i + "초").style.left = i * 20 + "%";
for (const [key, name] of Object.entries(names)) {
  const v = data.totals[key];
  table("summary", [name, ratio(v), v.reads + "회"]);
}
for (const [key, name] of Object.entries(profiles)) {
  const v = data.store[key];
  table("prices", [name, ratio(v), v.reads, v.cart]);
}
$("plain").textContent = ratio(data.store.html);
$("history").textContent = ratio(data.store.text);
function render() {
  const scene = $("scene").value,
    rep = +$("rep").value;
  const trial = data.clock.find((x) => x.rep === rep && x.scene === scene);
  const ok = trial.rows.reduce((n, x) => n + x.hit, 0);
  $("score").textContent = trial.rows[0].expected
    ? ok + " / 6 성공"
    : "6가지 모두 미표시";
  $("headline").textContent =
    trial.until == null
      ? "표시하면 안 되는 경우"
      : "표시 기회 " +
        (trial.begin / 1000).toFixed(2) +
        "~" +
        (trial.until / 1000).toFixed(2) +
        "초";
  $("remark").textContent = labels[scene][1];
  $("lanes").replaceChildren();
  for (const [key, name] of Object.entries(names)) {
    const v = trial.rows.find((x) => x.mode === key);
    const row = add($("lanes"), "div", "", "chart");
    row.dataset.mode = key;
    add(row, "span", name);
    const chart = add(row, "div", "", "track");
    const bar = (type, begin, end) => {
      const mark = add(chart, type);
      mark.style.left = begin / 50 + "%";
      if (end != null) mark.style.width = (end - begin) / 50 + "%";
    };
    if (v.expected) bar("i", trial.begin, trial.until);
    for (const stamp of v.reads) bar("b", stamp);
    if (v.hit) bar("em", v.first, v.last);
    chart.setAttribute("role", "img");
    chart.setAttribute(
      "aria-label",
      "조회 시각 " +
        (v.reads.length ? v.reads.join(", ") + "ms" : "없음") +
        (v.hit
          ? ". 정상 화면 " + v.first + "~" + v.last + "ms"
          : ". 표시 없음"),
    );
    add(row, "span", v.reads.length + "회");
    add(
      row,
      "span",
      v.hit ? "성공" : v.expected ? "놓침" : "없음",
      v.hit ? "pass" : v.expected ? "miss" : "",
    );
  }
}
$("rep").onchange = $("scene").onchange = render;
for (const b of document.querySelectorAll("nav button"))
  b.onclick = () => {
    for (const item of document.querySelectorAll("nav button")) {
      item.setAttribute("aria-pressed", String(b === item));
      $(item.dataset.section).hidden = b !== item;
    }
  };
function check(ok, msg) {
  if (!ok) throw Error(msg);
}
function inspect() {
  const txt = $("csv").value.trimEnd().replaceAll("\r\n", "\n"),
    lines = txt.split("\n");
  const num = (s, start = 0, limit = 1e10) => {
    check(
      /^(0|[1-9][0-9]{0,15})$/.test(s) &&
        Number.isSafeInteger(+s) &&
        +s >= start &&
        +s < limit,
      "숫자와 단위를 확인하세요.",
    );
    return +s;
  };
  const budget = num($("budget").value, 1, 1e11);
  check(
    lines.length === 5 && lines[0] === data.csv.split("\n")[0],
    "머리글과 네 줄의 가격 기록이 필요합니다.",
  );
  let scope;
  const rows = lines.slice(1).map((line) => {
    const a = line.split(",");
    check(
      a.length === 9 &&
        a
          .slice(0, 2)
          .every((v) => /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(v)) &&
        /^[0-9]{5}$/.test(a[2]),
      "판매자·상품·배송 구역을 확인하세요.",
    );
    const id = a.slice(0, 3).join(",");
    if (scope === undefined) scope = id;
    check(id === scope, "모든 행의 판매자·상품·배송 구역이 같아야 합니다.");
    const rev = num(a[3], 1, 2 ** 53),
      t = num(a[4], 1, 4102444800000),
      sum = num(a[5], 1) + num(a[6]),
      ok = num(a[7], 0, 2),
      end = num(a[8], t + 1, 4102444800000);
    return { rev, t, sum, ok, end };
  });
  for (let i = 1; i < 4; i++)
    check(
      rows[i].rev === rows[i - 1].rev + 1 && rows[i].t > rows[i - 1].t,
      "판 번호가 연속이고 관측 시각이 증가해야 합니다.",
    );
  const [a, b, c, d] = rows,
    above = (r) => r.ok && r.sum > budget;
  if (!c.ok || c.sum > budget)
    return "첫 마감 직전 가격이 한도를 넘거나 구매 불가입니다. 이번 재확인 실습의 대상이 아닙니다.";
  if (!d.ok) return "보류 · 새 판에서 한 개를 구매할 수 없습니다.";
  if (d.sum > budget)
    return (
      "보류 · 새 합계 " +
      count(d.sum) +
      "원은 한도를 " +
      count(d.sum - budget) +
      "원 초과합니다."
    );
  const start = Math.max(c.end, d.t),
    remaining = Math.min(d.end, d.t + 30001, c.end + 5000) - start;
  if (remaining <= 1000)
    return "보류 · 새 판을 사용할 수 있는 시간이 1초 이하입니다. 이 실습은 첫 마감 뒤 5초까지만 확인합니다.";
  if (!above(a) && !above(b))
    return "보류 · 등록 후 구매 가능한 금액이 한도를 넘었던 기록이 없습니다.";
  return (
    "카트 확인 후보 · " +
    (above(a) ? "등록 때" : "중간에") +
    " " +
    count((above(a) ? a : b).sum) +
    "원이었고 새 합계는 " +
    count(d.sum) +
    "원입니다. " +
    (above(a)
      ? "등록 정보와 새 판으로 판정할 수 있습니다."
      : "중간 기록이 필요합니다.") +
    " 장부 동의와 실제 카트를 확인한 뒤 표시할 수 있습니다."
  );
}
function analyze() {
  try {
    $("review").textContent = inspect();
  } catch (e) {
    $("review").textContent = "입력 오류 · " + e.message;
  }
}
$("inspect").onclick = analyze;
$("reset").onclick = () => {
  $("csv").value = data.csv;
  $("budget").value = "100000";
  analyze();
};
for (const key of ["csv", "budget"])
  $(key).oninput = () => {
    $("review").textContent = "기록 확인을 누르면 바뀐 조건으로 계산합니다.";
  };
$("download").onclick = () => {
  const bytes = Uint8Array.from(atob($("bundle").textContent.trim()), (s) =>
      s.charCodeAt(0),
    ),
    url = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
  const link = add(document.body, "a");
  link.href = url;
  link.download = "OfferWatch-Reopen.zip";
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
};
$("sha").textContent = data.sha;
$("reset").click();
render();
