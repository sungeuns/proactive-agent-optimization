(() => {
  "use strict";
  const evidence = __FLARE_DATA__;
  const el = (id) => document.getElementById(id);
  const n = (num) => num.toLocaleString("ko-KR");
  function actual() {
    const key = el("scenario").value,
      path = el("path").value;
    const which = el("scenario").selectedOptions[0].textContent;
    el("context-case").textContent = which + " · 대조 실험";
    for (const fmt of ["html", "json"]) {
      const r = evidence.study[key][fmt + "_" + path];
      el(fmt + "-result").textContent = r.display
        ? r.display + "차에 표시"
        : key === "unchanged"
          ? "변경 없음"
          : key === "revoked"
            ? "동의 철회"
            : "기회 놓침";
      el(fmt + "-cost").textContent =
        "공지 " +
        r.pages +
        "회 · " +
        (r.display ? "표시 " + r.ms + "ms" : "카트 조회 없음");
    }
    const h = evidence.totals["html_" + path],
      j = evidence.totals["json_" + path];
    el("counts-actual").textContent =
      "열 가지 상황 중 유효한 기회는 8건입니다. HTML " +
      h.displays +
      "건, JSON " +
      j.displays +
      "건을 제때 표시했습니다. 전체 매장 요청은 각각 " +
      h.http +
      "회와 " +
      j.http +
      "회였습니다.";
  }
  function history() {
    const block = evidence.history[el("cohort").value],
      limit = el("deadline").value;
    const total = block.coverage.opportunity;
    el("population").textContent =
      "가상 관심 " +
      n(block.coverage.watches) +
      "건 중 첫 인하 구간 " +
      n(total) +
      "건";
    const [p, d] = ["period", "delivery"].map((id) => {
      const row = block[el(id).value];
      el(id + "-hits").textContent = n(row[limit]) + "건";
      el(id + "-bar").style.width = (100 * row[limit]) / total + "%";
      el(id + "-work").textContent =
        "놓침 " + n(total - row[limit]) + "건 · 작업 " + n(row.cost) + "회";
      return row;
    });
    const delta = d[limit] - p[limit];
    const result =
      delta === 0
        ? "포착 건수가 같습니다."
        : "변경 신호 방식이 " +
          n(Math.abs(delta)) +
          "건 " +
          (delta > 0 ? "더" : "덜") +
          " 포착했습니다.";
    el("difference").textContent =
      result +
      " 정기 조회의 작업 수를 변경 신호 방식의 작업 수로 나누면 " +
      (p.cost / d.cost).toFixed(2) +
      "배입니다.";
  }
  for (const id of ["path", "scenario"])
    el(id).addEventListener("change", actual);
  el("reset").addEventListener("click", actual);
  for (const id of ["period", "delivery", "cohort", "deadline"])
    el(id).addEventListener("change", history);
  function pricing() {
    const d = evidence.batch,
      a = evidence.history.all;
    const both = d.both,
      p = d.aligned_hit - both,
      h = a.copies.first - both;
    const missed = a.coverage.opportunity - both - p - h;
    el("overlap").textContent =
      "두 방식 모두 포착한 경우는 " +
      n(both) +
      "건입니다. 정기 조회만 " +
      n(p) +
      "건, 신호만 " +
      n(h) +
      "건을 잡았습니다. 둘 다 놓친 경우는 " +
      n(missed) +
      "건입니다.";
    const w = el("weight").valueAsNumber;
    const fixed = d.initial + d.reads + d.sent,
      total = d.initial + d.aligned,
      slope = d.initial + d.drop;
    const ratio = total / (fixed + slope * w);
    el("mult").textContent = w.toFixed(2);
    el("weight").setAttribute(
      "aria-valuetext",
      "조회 " + w.toFixed(2) + "회분",
    );
    el("weighted").textContent =
      "정기 조회 비용 ÷ 신호 방식 비용 = " +
      ratio.toFixed(2) +
      "배 · " +
      (ratio >= 10 ? "10배 이상" : "10배 미만");
    el("boundary").textContent =
      "구독이나 해지 한 번이 조회 약 " +
      ((total / 10 - fixed) / slope).toFixed(2) +
      "회분을 넘으면 10배에 못 미칩니다. 둘 다 무료일 때의 최대치는 " +
      (total / fixed).toFixed(2) +
      "배입니다.";
  }
  el("weight").addEventListener("input", pricing);
  pricing();
  actual();
  history();
})();
