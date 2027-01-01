"use strict";
const policies = {
  cache: "기본 캐시",
  open: "시작 한 번",
  twice: "행사 중 두 번",
  timer: "3초마다",
  edges: "시작과 종료",
};
function need(ok) {
  if (!ok) throw Error("invalid");
}
function field(raw) {
  need(/^(0|[1-9][0-9]{0,15})$/.test(raw) && Number.isSafeInteger(+raw));
  return +raw;
}
function plan(text, delay, reading, display) {
  need(
    typeof text === "string" &&
      Array.from(text).length <= 128000 &&
      [delay, reading, display].every(Number.isSafeInteger) &&
      delay >= 0 &&
      reading > 0 &&
      display > 0,
  );
  const rows = text
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "")
    .split("\n");
  need(
    rows.shift() === "start_ms,end_ms" &&
      rows.length > 0 &&
      rows.length <= 1000,
  );
  const spans = [];
  let previous = -1;
  for (const row of rows) {
    const r = row.split(",");
    need(r.length === 2);
    const [start, end] = r.map(field),
      prev = spans.at(-1);
    need(start < end && Number.isSafeInteger(end + delay) && start >= previous);
    previous = start;
    if (prev && start <= prev.end) prev.end = Math.max(prev.end, end);
    else spans.push({ start, end });
  }
  return spans.map(({ start, end }, i) => ({
    start,
    end,
    observe: start + delay + reading + display < end ? start + delay : null,
    restore:
      i === spans.length - 1 || end + delay + reading < spans[i + 1].start
        ? end + delay
        : null,
  }));
}
function kind(x) {
  return x.duplicate ? "dup" : x.success ? "ok" : x.db ? "late" : "blank";
}
function setup(data) {
  const el = (k) => document.getElementById(k);
  const node = (type, t = "") => {
    const n = document.createElement(type);
    n.textContent = t;
    return n;
  };
  const reason = {
    cache: "등록 때 저장한 정상가를 다시 읽었습니다.",
    open: "중간에 정상가로 돌아간 사실을 확인하지 못했습니다.",
    twice: "두 번 모두 할인가를 읽으면 다른 행사라는 근거가 부족합니다.",
    timer:
      "확인 시점에 따라 할인 종료 전 표시 시간이 짧거나 정상가 복원을 놓칠 수 있습니다.",
    edges: "종료 후 정상가를 다시 읽어 다음 할인을 구별했습니다.",
  };
  let chosen = ["timer", 2];
  const state = {
    dup: "한 행사에서 중복",
    ok: "제때 표시",
    late: "표시 시간 부족",
    blank: "알림 없음",
  };
  function show() {
    const d = data[el("runId").value],
      fmt = el("fmt").value + "_";
    const keys = Object.keys(policies);
    function select(k, i) {
      chosen = [k, i];
      const row = d.scores[fmt + k][i],
        key = kind(row);
      document
        .querySelectorAll(".dot")
        .forEach((b) => b.setAttribute("aria-pressed", String(b.id === k + i)));
      el("reason").textContent =
        policies[k] + " · " + (i + 1) + "번째 행사 · " + state[key];
      el("detailText").textContent =
        "확인 " +
        row.attempts +
        "회, 매장 원본 요청 " +
        row.origin +
        "회, 알림함 기록 " +
        row.db +
        "건, 가장 긴 연속 표시 " +
        row.visible_ms +
        "ms. " +
        (key === "dup"
          ? "등록과 첫 할인을 같은 초에 저장하는 별도 시험에서 중복을 재현했습니다."
          : key === "ok" && k !== "edges"
            ? "종료 전 표시 시간을 충족했습니다."
            : reason[k]);
    }
    for (const [i, k] of ["twice", "timer", "edges"].entries())
      el(["a", "b", "c"][i]).textContent = d.totals[fmt + k].success + " / 12";
    el("chart").replaceChildren(
      ...keys.map((k) => {
        const row = node("div"),
          track = node("div"),
          total = d.totals[fmt + k];
        row.className = "row";
        track.className = "track";
        d.scores[fmt + k].forEach((r, i) => {
          const b = node("button", i + 1);
          b.className = "dot " + kind(r);
          b.id = k + i;
          b.setAttribute(
            "aria-label",
            policies[k] + " " + (i + 1) + "번째 행사 " + state[kind(r)],
          );
          b.onclick = () => select(k, i);
          track.append(b);
        });
        const metric = node(
          "span",
          "확인 " + total.attempts + " · 표시 " + total.success,
        );
        metric.className = "metric";
        row.append(node("strong", policies[k]), track, metric);
        return row;
      }),
    );
    select(...chosen);
  }
  const clear = () => {
    el("answer").hidden = true;
    el("error").hidden = true;
    el("tasks").replaceChildren();
  };
  function run() {
    clear();
    try {
      const tasks = plan(
        el("csv").value,
        ...["delay", "reading", "display"].map((k) => field(el(k).value)),
      );
      const short = tasks.filter((x) => x.observe === null).length,
        gaps = tasks.filter((x) => x.restore === null).length;
      el("estimate").textContent =
        "연속 행사 " +
        tasks.length +
        "건 · 표시 여유 부족 " +
        short +
        "건 · 정상가 확인 여유 부족 " +
        gaps +
        "건";
      el("tasks").replaceChildren(
        ...tasks.map((x) =>
          node(
            "li",
            x.start +
              "~" +
              x.end +
              "ms　" +
              (x.observe === null
                ? "표시 시간 부족"
                : "할인 확인 " + x.observe + "ms") +
              "　" +
              (x.restore === null
                ? "다음 행사까지 간격 부족"
                : "정상가 확인 " + x.restore + "ms"),
          ),
        ),
      );
      el("answer").hidden = false;
    } catch {
      el("error").hidden = false;
      el("error").textContent =
        "첫 줄과 두 열의 정수 형식, 시간 순서를 확인하세요. 확인 시간과 표시 시간은 양의 정수입니다.";
    }
  }
  function sample() {
    el("csv").value = data.sample;
    el("delay").value = 100;
    el("reading").value = 200;
    el("display").value = 500;
    run();
  }
  el("runId").onchange = el("fmt").onchange = show;
  document
    .querySelectorAll(".editor textarea,.editor input")
    .forEach((n) => (n.oninput = clear));
  function compare() {
    const { timer, shifts } = data.phase[el("cost").value],
      phase = +el("phase").value,
      bound = +el("bound").value,
      [, , , shown] = timer.ranges_exclusive.find(
        ([a, b]) => a <= phase && phase < b,
      ),
      readings = shifts.filter((x) => x.error === bound);
    el("phaseTime").textContent = phase + "ms";
    el("periodic").textContent = "정기 확인 · 12건 중 " + shown + "건";
    el("periodicMean").textContent =
      "첫 시각 3,000가지의 평균은 " +
      timer.mean.toFixed(2) +
      "건입니다. 12건을 모두 잡는 시작 시각은 " +
      timer.perfect +
      "가지입니다.";
    el("shiftMean").textContent =
      "공지를 따라 시작과 종료를 각각 확인할 때 예상 성공은 " +
      readings
        .map(
          (x) =>
            x.delay + "ms 뒤에 읽으면 " + x.independent_mean.toFixed(2) + "건",
        )
        .join(", ") +
      "입니다.";
  }
  el("cost").onchange = el("bound").onchange = el("phase").oninput = compare;
  compare();
  el("run").onclick = run;
  el("sample").onclick = sample;
  el("clear").onclick = () => {
    clear();
    el("csv").value = "";
    el("csv").focus();
  };
  show();
  sample();
}
if (typeof module === "object") module.exports = { policies, plan, kind };
else setup(window.bridgeRecords);
