"use strict";
const id = (k) => document.getElementById(k);
const terms = {
  silent: "3번 · 09–18시",
  number: "4번 · 09–18시",
  resume: "3번 · 09–18시",
  start: "3번 · 10–18시",
  end: "3번 · 09–19시",
};
const rules = {
  id: "번호만 기억",
  resume: "번호와 기간, 재개 여부",
  calendar: "확인한 기획표 연결",
  bad_plan: "기획표 연결 오류",
};
function choose(fresh) {
  const scenario = id("case").value;
  id("current").textContent = terms[scenario];
  id("new").setAttribute("aria-pressed", String(fresh));
  id("old").setAttribute("aria-pressed", String(!fresh));
  id("target").textContent = fresh
    ? "새 카드를 한 번 보여줘야 합니다"
    : "이미 본 행사라 건너뛰어야 합니다";
  id("decisions").replaceChildren();
  for (const [rule, title] of Object.entries(rules)) {
    const item = data.cases.find(
      (row) => row.case === scenario && row.new === fresh && row.rule === rule,
    );
    const shown = item.status === "local_card",
      right = shown === fresh;
    const line = document.createElement("div");
    line.className = "line";
    const result = document.createElement("span");
    result.className = "result " + (right ? "good" : "bad");
    result.textContent = shown
      ? fresh
        ? "정상 카드"
        : "중복 카드"
      : fresh
        ? "누락"
        : "건너뜀";
    line.append(title, result);
    id("decisions").append(line);
  }
  id("note").textContent = {
    silent:
      "상품 응답은 두 경우가 똑같습니다. 매장이 새 기획을 시작했는지는 바깥 기록이 있어야 압니다.",
    number: "혜택을 복제해 기존 행사를 옮긴 경우에도 번호가 달라집니다.",
    resume: "중지 뒤에 원래 할인을 다시 켰는지 새로 열었는지 확인합니다.",
    start: "시작일을 정정해도 날짜가 달라집니다.",
    end: "종료일을 연장해도 날짜가 달라집니다.",
  }[scenario];
}
function volume() {
  const row = data.batches.filter((v) => v.items === 100)[
    Number(id("exceptions").value)
  ];
  const missed = row.cards - row.native_number_hits;
  id("fraction").textContent = row.exceptions + "건 / 100건";
  id("exceptions").setAttribute("aria-valuetext", row.exceptions + "건");
  id("answers").textContent = row.decisions + "회";
  id("misses").textContent = missed.toLocaleString("ko-KR") + "건";
  const ratio =
    row.decisions === 0
      ? "별도의 회차 입력이 없습니다."
      : row.decisions === 100
        ? "모든 행사에서 결정을 요청합니다."
        : "직접 결정할 횟수가 기존의 " + row.decisions + "%입니다.";
  id("scale").textContent =
    ratio +
    " 예외에 정확히 답하면 10,000건을 찾습니다. 번호와 시작일로만 구분하면 " +
    row.number_start_hits.toLocaleString("ko-KR") +
    "건을 찾습니다.";
}
function need(ok) {
  if (!ok) throw Error("형식이나 지점, 기간과 번호를 확인하세요.");
}
function epoch(text) {
  need(
    /^20\d\d-\d\d-\d\dT\d\d:[0-5]\d:[0-5]\d(?:Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))$/.test(
      text,
    ) &&
      !text.endsWith("-00:00") &&
      Number(text.slice(11, 13)) < 24,
  );
  const day = text.slice(0, 10);
  const n = Date.parse(text);
  need(
    Number.isFinite(n) &&
      new Date(day + "T00:00:00Z").toISOString().startsWith(day + "T"),
  );
  return n;
}
function audit(text) {
  const rows = text
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "")
    .split("\n");
  need(
    rows.shift() === "store,shop_no,benefit_no,valid_from,valid_until,run" &&
      rows.length &&
      rows.length <= 1000,
  );
  const byId = new Map(),
    byRun = new Map();
  let shop;
  const code = (s) => /^[A-Za-z0-9_.-]{1,64}$/.test(s),
    num = (s) => /^[1-9]\d{0,15}$/.test(s) && Number.isSafeInteger(Number(s));
  for (const line of rows) {
    const fields = line.split(",");
    need(fields.length === 6);
    const [store, branch, k, b, e, r] = fields;
    need(code(store) && num(branch) && num(k) && code(r));
    const scope = store + "," + branch;
    shop ??= scope;
    need(scope === shop);
    const start = epoch(b),
      end = epoch(e);
    need(start < end);
    if (!byId.has(k)) byId.set(k, { windows: [], refs: new Set() });
    byId.get(k).windows.push([start, end]);
    byId.get(k).refs.add(r);
    if (!byRun.has(r)) byRun.set(r, new Set());
    byRun.get(r).add(k);
  }
  for (const { windows } of byId.values()) {
    windows.sort((a, b) => a[0] - b[0]);
    for (let i = 1; i < windows.length; i++)
      if (windows[i][0] < windows[i - 1][1])
        throw Error("같은 혜택 번호의 적용 시간이 겹칩니다.");
  }
  return {
    rows: rows.length,
    numbers: byId.size,
    runs: byRun.size,
    reused_numbers: [...byId.values()].filter((x) => x.refs.size > 1).length,
    runs_with_multiple_numbers: [...byRun.values()].filter((x) => x.size > 1)
      .length,
  };
}
function readPlan() {
  const out = id("audit");
  out.className = "";
  try {
    const r = audit(id("csv").value);
    out.textContent =
      r.rows +
      "행 · 행사 " +
      r.runs +
      "개 · 재사용한 혜택 번호 " +
      r.reused_numbers +
      "개 · 번호가 여러 개인 행사 " +
      r.runs_with_multiple_numbers +
      "개";
  } catch (e) {
    out.className = "error";
    out.textContent = "판정 보류 — " + e.message;
  }
}
function reset() {
  id("csv").value = atob(files.csvfile);
  readPlan();
}
for (const [k, mime] of Object.entries({
  zip: "application/zip",
  guide: "text/markdown",
  csvfile: "text/csv",
})) {
  const bytes = Uint8Array.from(atob(files[k]), (c) => c.charCodeAt(0));
  id(k).href = URL.createObjectURL(new Blob([bytes], { type: mime }));
}
id("case").onchange = () =>
  choose(id("new").getAttribute("aria-pressed") === "true");
id("old").onclick = () => choose(false);
id("new").onclick = () => choose(true);
id("exceptions").oninput = volume;
id("reset").onclick = reset;
id("csv").oninput = readPlan;
choose(true);
volume();
reset();
