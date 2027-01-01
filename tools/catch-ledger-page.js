"use strict";
const E = OfferLedger,
  id = (k) => document.getElementById(k);
let current = "example",
  data = null,
  lines = [],
  historyEdits = [],
  serial = 0,
  verdict = null;
const fmt = (x) => x.toLocaleString("ko-KR", { maximumFractionDigits: 3 });
const diff = (x) =>
  (x > 1e-8 ? "+" : "") +
  (Math.abs(x) < 1e-8 ? "0" : Math.abs(x) < 0.001 ? x.toPrecision(2) : fmt(x));
const interval = (p, q, show = fmt) =>
  show(p) + (Math.abs(p - q) > 1e-8 ? " ~ " + show(q) : "");
const tag = (name, content) => {
  const d = document.createElement(name);
  if (content !== undefined) d.textContent = content;
  return d;
};
const title = {
  run: "새 기획",
  total: "배송비 포함 합계 인하",
  unknown: "기획 여부 전체 미확인",
  disputed: "번호와 시작일 불일치만 미확인",
  id: "번호 교체를 모두 새 기획으로 가정",
  joint: "번호와 시작일이 함께 바뀐 경우",
  drop: "표시 금액 인하",
};
function save(name, body, type = "text/plain;charset=utf-8") {
  const link = tag("a");
  link.download = name;
  const url = URL.createObjectURL(new Blob([body], { type }));
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
function plot(k, name, { min, max }, scale) {
  const title = tag("div");
  title.className = "bar";
  title.append(tag("span", name), tag("span", interval(min, max) + "건"));
  const track = tag("div");
  track.className = "track";
  const done = tag("i"),
    gap = tag("em");
  done.style.width = (min * 100) / scale + "%";
  gap.style.width = (Math.max(0, max - min) * 100) / scale + "%";
  track.append(done, gap);
  id(k).replaceChildren(title, track);
}
function load(source, content) {
  const isPanel = source === "public";
  const parsed = isPanel ? null : E.parse(content);
  current = source;
  data = parsed;
  lines = isPanel
    ? []
    : content
        .replace(/^\uFEFF/, "")
        .replace(/\r\n/g, "\n")
        .replace(/\n$/, "")
        .split("\n");
  historyEdits = [];
  id("result").hidden = false;
  id("alert").hidden = true;
  id("example").setAttribute("aria-pressed", String(current === "example"));
  id("publicPanel").setAttribute("aria-pressed", String(isPanel));
  id("subset").hidden = !isPanel;
  id("label").replaceChildren(
    ...(isPanel
      ? ["unknown", "disputed", "id", "joint", "drop"]
      : ["run", "total"]
    ).map((k) => new Option(title[k], k)),
  );
  id("source").textContent = isPanel
    ? "공개 판촉 이력"
    : source === "example"
      ? "예시 매장 · 이전에 확인한 11개 상품"
      : "내 매장 · 로컬 파일";
  id("base").value = "words";
  id("limit").value = "1";
  id("multiple").value = "1";
  id("scope").value = "all";
  render();
}
function edit(row, value) {
  const i = row.line - 1;
  historyEdits.push([i, lines[i]]);
  const parts = lines[i].split(",");
  parts[11] = value;
  lines[i] = parts.join(",");
  data = E.parse(lines.join("\n"));
  render();
}
function render() {
  if (id("result").hidden) return;
  const isPanel = current === "public",
    scope = id("scope").value,
    base = id("base").value,
    test = base === "terms" ? "blend" : "full",
    label = id("label").value,
    target = +id("multiple").value;
  const batches = isPanel
    ? E.groups(
        Object.entries(inputData.cells)
          .filter(([key]) => scope === "all" || key.split("_").includes(scope))
          .flatMap(([, v]) => v),
      )
    : data;
  verdict = E.audit(batches, {
    base,
    test,
    label,
    budget: +id("limit").value,
    target,
  });
  const { out: v, review } = verdict;
  const lo = v.arms[base],
    hi = v.arms[test],
    scale = Math.max(1, lo.max, hi.max);
  const count = fmt(v.checks);
  id("count").textContent =
    fmt(v.items) +
    "건 · " +
    fmt(v.batches) +
    "묶음 · 방식별 검산 " +
    count +
    "회";
  id("tip").textContent = isPanel
    ? label === "unknown"
      ? "기획표가 공개되지 않아 모든 행을 미확인으로 둡니다."
      : label === "disputed"
        ? "번호와 시작일이 모두 바뀌면 새 기획, 어느 쪽도 바뀌지 않으면 기존 기획이라고 가정합니다."
        : "관측 단서를 그대로 정답으로 둔 가정입니다. 판매자 기획의 실제 의도는 알 수 없습니다."
    : label === "run"
      ? "실제 기획표에서 새로 시작한 행사만 찾습니다. 같은 기획의 번호 정정은 제외합니다."
      : "수량과 배송 조건이 같을 때 이전보다 실제 결제액이 낮은 상품만 찾습니다.";
  id("headline").textContent =
    target === 1
      ? "번호를 더했을 때 기대 적중 순증"
      : "번호 추가 후 기대 적중 − 기존 방식의 " + target + "배";
  id("gain").textContent = interval(v.min, v.max, diff) + "건";
  let detail;
  if (target === 1) {
    detail =
      v.min > 1e-8
        ? "번호를 추가하면 이 조건에서 더 많은 기회를 확인합니다."
        : v.max < -1e-8
          ? "이 조건에서는 번호를 우선하면 오히려 확인 기회를 잃습니다."
          : v.uncertain < 1e-8
            ? "번호를 더해도 기대 적중 건수가 같습니다."
            : v.max < 1e-8
              ? "번호를 추가해도 현재 조건에서 순증은 없습니다."
              : v.min >= -1e-8
                ? "기대 적중이 줄지 않습니다. 얼마나 늘지는 추가 확인이 필요합니다."
                : "현재 자료로는 번호를 추가했을 때 이득과 손실이 모두 가능합니다.";
  } else if (!lo.max)
    detail = "기존 방식의 기대 적중이 0건이라 배수를 계산할 수 없습니다.";
  else if (v.max < -1e-8 || v.baseLimit === 0 || lo.min > v.baseLimit + 1e-7)
    detail = "이 자료와 검산 조건에서는 " + target + "배에 도달할 수 없습니다.";
  else if (v.min >= 0 && lo.min > 0)
    detail = "이 조건의 기대 적중은 기존 방식의 " + target + "배 이상입니다.";
  else detail = "현재 자료로는 " + target + "배 개선을 확정할 수 없습니다.";
  id("insight").textContent = detail;
  id("limitNote").textContent =
    target === 1
      ? "같은 관심 목록에 동일한 검산 횟수를 사용합니다. 소수는 동률에서 추첨한 기댓값입니다."
      : v.baseLimit > 0
        ? "목표에 도달하려면 기존 방식의 기대 적중이 " +
          diff(v.baseLimit).replace("+", "") +
          "건 이하여야 합니다. 반올림한 필요조건입니다."
        : "유효한 양수 기준값에서 목표 배수를 뒷받침할 조합이 없습니다.";
  plot("baseline", "기존 비서", lo, scale);
  plot("extra", "행사 번호 추가", hi, scale);
  id("legend").textContent =
    "빗금은 미확인 기록에 따라 달라지는 구간입니다. 두 막대는 같은 축을 사용합니다. 확인한 적격 " +
    fmt(v.yes) +
    "건, 제외 " +
    fmt(v.no) +
    "건입니다.";
  for (const k of ["half", "ninety", "needed"])
    id(k).textContent = fmt(v[k]) + "건";
  id("todo").textContent = "미확인 " + fmt(v.unknown) + "건";
  id("work").textContent =
    (v.needed
      ? "판정 한 건이 비교 범위를 얼마나 좁히는지 계산했습니다. "
      : "남은 미확인 기록이 기대 적중 차이에 미치는 영향은 없습니다. ") +
    (isPanel
      ? "공개 자료에는 개별 매장이나 상품을 복원할 정보가 없습니다."
      : v.needed && label === "run"
        ? "아래에서 새 기획 여부를 선택하면 즉시 다시 계산합니다."
        : v.needed
          ? "원본 CSV에 검산한 총액을 입력하고 다시 여세요."
          : "");
  id("queue").replaceChildren();
  for (const r of review.slice(0, 4)) {
    const item = tag("div");
    item.className = "task";
    const cell = tag("div");
    cell.append(
      tag("strong", r.sku),
      tag("small", r.batch + " · " + r.line + "행"),
    );
    const box = tag("div");
    if (label === "run")
      for (const [value, caption] of [
        [1, "새 기획"],
        [0, "기존 행사"],
      ]) {
        const btn = tag("button", caption);
        btn.setAttribute("aria-label", r.line + "행 " + caption);
        btn.onclick = () => edit(r, value);
        box.append(btn);
      }
    item.append(
      cell,
      tag(
        "p",
        "선택 확률 " + fmt(r.prior * 100) + "% → " + fmt(r.after * 100) + "%",
      ),
      box,
    );
    id("queue").append(item);
  }
  id("review").hidden = isPanel;
  id("review").disabled = !review.length;
  id("save").hidden = isPanel;
  id("save").disabled = !historyEdits.length;
  id("undo").hidden = isPanel;
  id("undo").disabled = !historyEdits.length;
}
function reset(source, raw) {
  serial++;
  id("file").value = "";
  load(source, raw);
}
id("example").onclick = () => reset("example", inputData.sample);
id("publicPanel").onclick = () => reset("public");
id("file").onchange = async (event) => {
  const item = event.target.files[0];
  if (!item) return;
  const ticket = ++serial;
  id("result").hidden = true;
  id("source").textContent = "파일 확인 중";
  id("count").textContent = "";
  id("tip").textContent = "";
  try {
    if (item.size > E.cap) throw Error();
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(
      await item.arrayBuffer(),
    );
    if (ticket !== serial) return;
    load("private", raw);
  } catch (err) {
    if (ticket !== serial) return;
    verdict = null;
    data = null;
    lines = [];
    historyEdits = [];
    id("queue").replaceChildren();
    id("result").hidden = true;
    id("source").textContent = "자료 확인 필요";
    id("alert").hidden = false;
    id("alert").textContent =
      (/^잘못된 자료 · \d+행$/.test(err.message) ? err.message + ". " : "") +
      "UTF-8로 저장한 예시와 열, 날짜, 금액, 중복 상품을 대조하세요. 매장 예시로 돌아갈 수 있습니다.";
  } finally {
    if (ticket === serial) event.target.value = "";
  }
};
for (const k of ["label", "limit", "base", "multiple", "scope"])
  id(k).onchange = render;
id("undo").onclick = () => {
  const [i, prior] = historyEdits.pop();
  lines[i] = prior;
  data = E.parse(lines.join("\n"));
  render();
};
id("report").onclick = () =>
  save(
    "offerwatch-summary.json",
    JSON.stringify(
      { source: current, scope: id("scope").value, ...verdict.out },
      null,
      2,
    ),
    "application/json",
  );
id("review").onclick = () =>
  save("check-first.csv", E.worklist(verdict.review));
id("save").onclick = () => save("verified.csv", lines.join("\n") + "\n");
id("csv").onclick = () => save("example.csv", inputData.sample);
id("kit").onclick = () =>
  save(
    "OfferWatch-CampaignReview.zip",
    Uint8Array.from(atob(bundle), (c) => c.charCodeAt(0)),
    "application/zip",
  );
load("example", inputData.sample);
