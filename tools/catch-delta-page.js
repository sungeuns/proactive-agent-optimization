const id = (key) => document.getElementById(key),
  fmt = (n) => n.toLocaleString("ko-KR");
function choices() {
  const n = +id("size").value,
    before = +id("changed").value;
  const count = id("changed");
  count.replaceChildren();
  for (const k of [1, 10, 100, 1000])
    if (k <= n) count.add(new Option(fmt(k) + "개", String(k)));
  count.value = String(Math.min(n, before || 1));
  render();
}
function render() {
  const n = +id("size").value,
    k = +id("changed").value,
    shared = id("shared").checked,
    mode = id("kind").value;
  const trial = lab.scale.find(
    (v) => v.n === n && v.changes === k && v.shared === shared,
  );
  const key = mode === "gzip" ? "gzip" : "wire";
  const baseline = mode === "direct" ? trial.direct_full : trial.full,
    current = mode === "direct" ? trial.direct : trial.adaptive;
  const extra = id("join").checked ? trial.join[key] : 0;
  const thresholds = [10, 100].map((target) => {
    const gap = baseline[key] - target * current[key];
    return gap > 0
      ? target +
          "배는 " +
          fmt(Math.ceil(((target - 1) * trial.join[key]) / gap)) +
          "회부터"
      : target + "배는 도달 불가";
  });
  id("threshold").textContent =
    "첫 등록 후 매번 같은 양을 갱신한다고 가정한 누적 전송량 비교입니다. " +
    thresholds.join(", ") +
    ".";
  const a = baseline[key] + extra,
    b = current[key] + extra,
    max = Math.max(a, b);
  id("ratio").textContent =
    a === b
      ? "같은 크기"
      : b > a
        ? "전체판이 더 작음"
        : (a / b).toFixed(2) + "배 차이";
  id("full").textContent = fmt(a) + " B";
  id("current").textContent = fmt(b) + " B";
  id("fullBar").style.width = (100 * a) / max + "%";
  id("currentBar").style.width = (100 * b) / max + "%";
  id("unit").textContent =
    key === "wire" ? "로컬 MCP 요청과 응답 합계" : "gzip으로 압축한 상품 본문";
  id("choice").textContent =
    current.kind === "delta"
      ? "비서가 본 판 이후의 변경분"
      : "증분 요청 뒤 전체판으로 복구";
  let how =
    current.kind === "delta"
      ? "변경분으로 전체 상품 목록을 정확히 복원했습니다."
      : "압축한 변경분이 작지 않아 전체판을 받았습니다.";
  if (a < b)
    how += " 기준판을 지정하는 데 " + fmt(b - a) + " B가 더 들었습니다.";
  how += extra
    ? " 양쪽에 첫 등록 " + fmt(extra) + " B를 더했습니다."
    : " 첫 등록 비용은 제외했습니다.";
  how +=
    key === "wire"
      ? " 연결 초기화가 포함됩니다."
      : " 통신 요청과 초기화 비용은 포함하지 않습니다.";
  id("details").textContent = how;
}
const notes = {
  offline:
    "관심 상품이 새 행사에 들어간 뒤 다른 상품이 바뀌었습니다. 마지막 변경에는 관심 상품이 보이지 않습니다.",
  final: "가장 최근 변경에 관심 상품이 포함된 경우입니다.",
  evicted:
    "비서가 보관한 기준판이 매장에 남아 있지 않습니다. 최신 전체판으로 복구합니다.",
  torn: "손상된 변경을 반영하지 않고 정상 전체판을 다시 요청합니다.",
  scheduled: "예고한 행사 시간이 지난 뒤 현재 유효 여부를 검산합니다.",
  late: "표시하는 데 필요한 3.5초가 남지 않아 모든 방식이 보류했습니다. 이 경우도 누락에 포함합니다.",
  expired:
    "연결이 끊긴 사이에 행사가 시작되고 끝났습니다. 과거 할인을 다시 알리지 않습니다.",
  removed:
    "목록에서 삭제한 상품은 이전 가격이 남아 있어도 표시하지 않아야 합니다.",
  resumed: "사용자가 이미 확인한 행사가 잠시 멈췄다가 다시 이어졌습니다.",
  cancel:
    "사용자가 관심을 철회했습니다. 앞서 시작한 검산을 사용하지 않아야 합니다.",
  inflight: "장바구니를 확인하는 중 상품이 사라져 예전 응답을 쓸 수 없습니다.",
  fee: "상품 금액과 배송비를 합하면 10만 원 한도를 넘습니다.",
};
function screenResults() {
  const name = id("case").value;
  id("context").textContent = notes[name];
  const wanted = lab.targets.includes(name);
  for (const [key, label] of [
    ["last", "last"],
    ["full", "all"],
    ["adaptive", "delta"],
  ]) {
    const row = lab.screens[name][key],
      out = id(label);
    out.className =
      "outcome " +
      (row.hit ? "good" : wanted || row.incorrect ? "bad" : "quiet");
    out.textContent = row.hit
      ? (row.ms / 1000).toFixed(3) + "초 표시"
      : row.shown
        ? "부적절한 표시"
        : wanted
          ? "누락"
          : "정상 보류";
  }
  id("grade").textContent = wanted
    ? "새 행사가 유효했습니다. 기한 안에 표시해야 합니다."
    : "이 경우에는 카드를 표시하지 않아야 합니다.";
}
for (const key of ["changed", "kind", "shared", "join"])
  id(key).onchange = render;
id("size").onchange = choices;
id("case").onchange = screenResults;
for (const [key, type] of Object.entries({
  zip: "application/zip",
  guide: "text/markdown",
})) {
  const bytes = Uint8Array.from(atob(files[key]), (s) => s.charCodeAt(0));
  id(key).href = URL.createObjectURL(new Blob([bytes], { type }));
}
choices();
screenResults();
