const $ = (id) => document.getElementById(id);
const fmt = (n) => n.toLocaleString("ko-KR"),
  pct = (a, b) => ((100 * a) / b).toFixed(2) + "%";
const score = (x) => x.correct + " / " + x.eligible;
const labels = [
  "현재 HTML · 새 카트",
  "현재 JSON · 새 카트",
  "이력 HTML · 새 카트",
  "이력 JSON · 새 카트",
  "두 파일 순서대로",
  "두 파일 동시에",
  "결합 HTML",
  "결합 JSON",
];
function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
const buttons = Array.from($("conditions").children);
function show(i) {
  buttons.forEach((button, j) =>
    button.setAttribute("aria-pressed", String(i === j)),
  );
  const a = data.scores[i],
    b = a["joined-json"],
    c = a.parallel;
  $("n").textContent = "적격 상품 " + b.eligible + "건";
  $("arms").replaceChildren(
    ...Object.values(a).map((v, j) => {
      const r = el("div", undefined, "result"),
        m = el("div", undefined, "meter"),
        bar = el("b", undefined, "bar"),
        track = el("div", undefined, "track");
      bar.style.width = pct(v.correct, v.eligible);
      track.append(bar);
      m.append(track, el("strong", score(v)));
      r.append(
        el("span", labels[j]),
        m,
        el("span", v.requests),
        el("span", (v.bytes / 1000).toFixed(1)),
      );
      return r;
    }),
  );
  $("summary").textContent =
    "지역별로 미리 검산한 네 방식은 모두 " +
    b.correct +
    "건에 성공했습니다. 두 파일을 동시에 받을 때와 JSON 한 번에 받을 때의 첫 표시 중앙값은 각각 " +
    c.first +
    "ms와 " +
    b.first +
    "ms였습니다. 요청은 " +
    c.requests +
    "회에서 " +
    b.requests +
    "회로 줄었습니다. 이때 매장이 미리 연 카트는 " +
    b.prechecked +
    "개로, 한 묶음 8개를 준비하는 데 중앙값 " +
    b.prepare +
    "ms가 들었습니다.";
}
$("old").textContent = score(data.scores[0]["current-html"]);
$("new").textContent = score(data.scores[0]["joined-html"]);
buttons.forEach((button, i) => (button.onclick = () => show(i)));
show(0);
$("pair").textContent =
  "이력과 새 카트 조합의 첫 결과는 HTML 1/44, JSON 7/44였습니다. 첫 요청 실패를 빼고 새 매장 두 곳에서 순서를 교차해 반복하자 HTML " +
  score(data.pair["history-html"]) +
  ", JSON " +
  score(data.pair["history-json"]) +
  "로 뒤집혔습니다. 같은 조건 12묶음 중 JSON 우세는 " +
  data.outcomes.win +
  "묶음입니다. 형식의 우열을 정하기 어렵습니다.";
function metrics(id, values) {
  $(id).replaceChildren(
    ...values.map(([label, num]) => {
      const r = el("div", label, "metric");
      r.append(el("strong", num));
      return r;
    }),
  );
}
const levels = data.demand.rows;
levels.forEach((v, i) => $("demand").add(new Option(v.label, i)));
$("demand").value = "3";
function costs() {
  const r = levels[Number($("demand").value)],
    x = r.possible / r.merged;
  metrics("costs", [
    ["각자 검산", fmt(r.individual)],
    ["동시 요청 합치기", fmt(r.merged)],
    ["하락 후보 전부 선검산", fmt(r.possible)],
  ]);
  $("guide").className = "tip" + (x > 1.1 ? " warn" : "");
  $("guide").textContent =
    (r.individual === r.merged
      ? "합칠 수 있는 중복이 없었습니다."
      : "동시에 합치면 개별 검산의 " +
        (r.individual / r.merged).toFixed(2) +
        "분의 1만 필요합니다.") +
    " 하락 후보를 전부 미리 확인하면 합칠 때의 " +
    x.toFixed(2) +
    "배가 듭니다. 이 중 " +
    fmt(r.possible - r.hits) +
    "건은 쓰이지 않습니다.";
  $("limited").textContent =
    "직전에도 요청이 있던 하락 후보를 점포별 누적 한도 안에서 먼저 확인하면, 나중에 들어오는 요청까지 총 " +
    fmt(r.limited) +
    "회 확인합니다. 미리 답할 수 있는 요청은 최대 " +
    pct(r.limitedWarm, r.individual) +
    "입니다. 검산 결과가 계속 유효하다고 가정했습니다.";
}
$("demand").onchange = costs;
costs();
const shift = data.demand.shift;
$("shift").textContent =
  "별도 검증한 2023년 4분기에는 상품당 비서 8개에서, 직전 수요보다 가격 하락 폭의 비율이 큰 상품에 우선순위를 두자 준비할 수 있는 요청 비율이 " +
  pct(shift.priorWarm, shift.agents) +
  "에서 " +
  pct(shift.widthWarm, shift.agents) +
  "로 올랐습니다.";
function safety() {
  const r = data.change[$("guard").value];
  metrics("safety", [
    ["오표시가 있었던 시험", r.wrong + " / 8"],
    ["첫 화면부터 오류", r.wrongFirst + " / 8"],
    ["최장 오표시 표본 간격", fmt(r.worst) + "ms"],
  ]);
  $("risk").textContent =
    "가격 인상 뒤 틀린 합계가 보인 표본은 " +
    r.frames +
    "개입니다. 가격이 그대로인 두 번은 모두 제때 보였고 동의 철회 뒤에는 보이지 않았습니다. 표시 도중 오른 금액은 변경 통지가 도착할 때까지 남을 수 있습니다.";
}
$("guard").onchange = safety;
safety();
if (bundle)
  $("kit").onclick = () => {
    const bytes = Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0));
    const link = el("a");
    link.href = URL.createObjectURL(
      new Blob([bytes], { type: "application/zip" }),
    );
    link.download = "OfferWatch-Crossing.zip";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  };
function resetAudit() {
  $("confirm").checked = false;
  $("audit").textContent = "자료와 공통 조건을 확인한 뒤 계산하세요.";
}
function calculate() {
  try {
    const a = QuoteOverlap.audit($("log").value, $("confirm").checked);
    $("audit").textContent =
      "총 " +
      fmt(a.requests) +
      "건 중 " +
      fmt(a.shared) +
      "건이 겹쳐 " +
      fmt(a.calls) +
      "번의 검산이 필요합니다. 가장 큰 묶음은 " +
      fmt(a.largest) +
      "건이며 개별 처리한 비공개 조건은 " +
      fmt(a.private) +
      "건입니다.";
  } catch {
    $("audit").textContent = $("confirm").checked
      ? "열 이름과 순서, 구역 코드, 시간, 판 번호, 공개 범위를 확인하세요."
      : "한 매장의 공통 조건인지 먼저 확인하세요.";
  }
}
$("log").oninput = resetAudit;
$("confirm").onchange = () => {
  $("audit").textContent = "자료와 공통 조건을 확인한 뒤 계산하세요.";
};
$("runAudit").onclick = calculate;
$("clear").onclick = () => {
  $("log").value = "";
  resetAudit();
};
$("sample").onclick = () => {
  $("log").value = QuoteOverlap.sample;
  $("confirm").checked = true;
  calculate();
};
$("sample").click();
window.addEventListener("pagehide", () => {
  $("log").value = "";
  resetAudit();
});
