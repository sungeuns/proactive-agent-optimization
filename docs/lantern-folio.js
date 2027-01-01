"use strict";
const methods = [
  "일반 HTML 목록",
  "기본 할인 API",
  "20개 겹쳐 읽기",
  "같은 판본 유지",
  "100개 번호 구간",
  "관심 번호만 지정",
];
const notes = {
  shown:
    "6가지 방법 모두 7초짜리 할인을 확인했습니다. 같은 판본과 번호 지정 방식은 22건 전부 표시했습니다. 두 번호 방식은 관심 상품이 첫 100개 번호 안에 모인 조건입니다.",
  boards:
    "등록과 상품 조회는 제외합니다. 목록만 26차례 읽었고 두 쪽을 사용하는 방식은 요청이 52회입니다.",
  all: "공통 등록 26회를 제외하고 목록과 상품 조회, 카트 한 건당 세 단계를 더했습니다. 적은 요청이 할인 누락의 결과일 수도 있습니다.",
  body: "공개 응답 본문만 합쳤습니다. 상품 확인이 많아지면 비용도 늘어납니다. 카트와 전송 헤더는 제외했습니다.",
  target:
    "요청 경로와 질의 문자열의 합계입니다. 목록 본문이 작아도 URL에 여러 번호를 쓰면 부담이 커집니다.",
};
function amount(row, metric) {
  return metric === "all"
    ? row.products + row.boards + row.db * 3
    : row[metric];
}
function position(a, b) {
  return {
    normal: a <= 100 || b > 100,
    overlap: a <= 100 || b > 80,
    drop: b - a,
  };
}
function groups(n, w) {
  let none = 1;
  for (let i = 0; i < w; i++) none *= (n - 100 - i) / (n - i);
  return (n / 100) * (1 - none);
}
function setup({ pairs, scores, movement, keys }) {
  const $ = (id) => document.getElementById(id);
  const el = (tag, txt, cls) => {
    const o = document.createElement(tag);
    if (cls) o.className = cls;
    if (txt !== undefined) o.textContent = txt;
    return o;
  };
  const id = (t) => "LOC" + String(t + 1).padStart(2, "0");
  for (let i = 4; i < pairs.length; i++)
    $("case").append(new Option(id(i), String(i)));
  $("case").append(new Option("직접 설정", "-1"));
  function inspect(index) {
    const a = Number($("before").value),
      b = Number($("after").value);
    $("pos1").textContent = a + "번째";
    $("pos2").textContent = b + "번째";
    for (const [name, n] of [
      ["first", a],
      ["second", b],
    ]) {
      $(name).querySelector("i").style.left = ((n - 0.5) / 180) * 100 + "%";
    }
    const x = position(a, b);
    $("status").textContent = x.normal
      ? "일반 조회로도 관심 상품을 찾습니다. " +
        (a <= 100 && b > 100
          ? "두 번 보이므로 중복을 제거합니다."
          : a <= 100
            ? "첫 쪽에 포함됩니다."
            : "둘째 쪽에 포함됩니다.")
      : "일반 조회에서 빠집니다. " +
        (x.overlap
          ? "둘째 조회를 81번째부터 시작하면 찾습니다."
          : "20개를 겹쳐 읽어도 놓칩니다. 같은 판본을 유지하면 찾습니다.");
    if (index < 4) {
      $("receipt").textContent =
        "위치로 계산한 가상 사례입니다. 아래 실험 수치는 바뀌지 않습니다.";
      return;
    }
    const m = movement[index],
      s = id(index),
      trace = scores.frozen.traces[s];
    $("receipt").textContent =
      s +
      " 실측 · 두 판 각 180건 · 합친 목록의 중복 " +
      m.repeat +
      "건 · 수정 시각 " +
      (m.same ? "같음" : "다름") +
      " · 두 판에 계속 있던 상품 " +
      m.stable +
      "개 중 " +
      m.missing +
      "개 누락. 같은 판본을 유지했을 때 " +
      (trace.first / 1000).toFixed(3) +
      "초 후 관심 상품이 표시됐습니다.";
  }
  function preset(i) {
    $("case").value = String(i);
    if (i >= 4) {
      $("before").value = String(pairs[i][0] + 1);
      $("after").value = String(pairs[i][1] + 1);
    }
    inspect(i);
  }
  for (const n of ["before", "after"]) $(n).oninput = () => preset(-1);
  $("case").onchange = () => preset(Number($("case").value));
  $("home").onclick = () => preset(14);
  $("jump").onclick = () => preset(25);
  $("steady").onclick = () => preset(6);
  function draw() {
    const key = $("metric").value,
      values = keys.map((k) => amount(scores[k], key)),
      top = Math.max(...values);
    $("stats").replaceChildren();
    values.forEach((v, i) => {
      const bar = el(
        "div",
        undefined,
        "bar" + (i < 2 ? " base" : i === 2 ? " issue" : ""),
      );
      const track = el("div", undefined, "track"),
        fill = el("div");
      fill.style.width = (v / top) * 100 + "%";
      track.append(fill);
      bar.append(
        el("span", methods[i]),
        track,
        el(
          "strong",
          v.toLocaleString("ko-KR") +
            (key === "shown"
              ? " / 22"
              : ["body", "target"].includes(key)
                ? " B"
                : "회"),
        ),
      );
      $("stats").append(bar);
    });
    $("note").textContent = notes[key];
  }
  function example() {
    const [n, s, w] = $("model").value.split(",").map(Number);
    $("estimate").textContent =
      "한 차례 확인하는 데 전체 할인 목록은 " +
      Math.ceil(s / 100).toLocaleString("ko-KR") +
      "회, 고정 구간은 평균 " +
      groups(n, w).toFixed(2) +
      "회, 관심 상품만 지정하면 " +
      Math.ceil(w / 100) +
      "회 요청합니다.";
  }
  $("metric").onchange = draw;
  $("model").onchange = example;
  preset(14);
  draw();
  example();
}
if (typeof module !== "undefined")
  module.exports = { position, amount, groups };
if (typeof window !== "undefined") setup(window.folioRecords);
