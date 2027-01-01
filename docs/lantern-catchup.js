"use strict";
(() => {
  const names = {
    html: "전체 HTML",
    full: "전체 JSON",
    last: "최신 한 판",
    three: "최근 세 판",
    resume: "세 판 + 검증·복구",
    direct: "관심 번호 조회",
  };
  const why = {
    all: "최근 세 판만 읽을 때보다 12건을 더 찾았습니다. 두 건은 놓쳤습니다.",
    clean:
      "최근 세 판에 할인 시작이 없으면 변경만 읽는 두 방식은 할인을 놓칩니다.",
    stale: "오래된 공지를 거절하고 전체 목록을 읽어 두 건을 찾았습니다.",
    missing: "변경 행은 빠졌지만 개수와 지문이 남아 있어 누락을 발견했습니다.",
    restart:
      "저장 직전 두 번, 직후 두 번 프로그램을 종료했습니다. 재시작 뒤 네 건 모두 표시했습니다.",
    shared:
      "상품이 변경 공지와 검증 자료 양쪽에서 빠졌습니다. 두 자료가 일치해 전체를 다시 읽지 않았습니다.",
  };
  const routes = {
    gap: "보존 범위 초과",
    changes: "변경 반영",
    stale: "오래된 공지",
    mismatch: "원본과 불일치",
  };
  const groups = (events, id) =>
    events.filter(
      (e, i) =>
        i >= 4 &&
        (id === "all" ||
          id === e.fault ||
          (id === "restart" && ["before", "after"].includes(e.fault))),
    );
  function count(list, k, key, scores) {
    return list.reduce(
      (s, e) =>
        s +
        (key === "calls"
          ? e.calls[k]
          : key === "checks"
            ? (scores[k].traces[e.sku]?.checks.length ?? 0)
            : (scores[k].traces[e.sku]?.shown ?? 0)),
      0,
    );
  }
  const cost = (row, extra) => row.compressed + row.calls * extra;
  if (typeof module !== "undefined") {
    module.exports = { groups, count, cost };
    return;
  }
  const original = window.catchupRecords;
  const { keys, healthy } = original;
  let { scores, events, actual } = original;
  const $ = (id) => document.getElementById(id);
  function el(tag, cls, value) {
    const v = document.createElement(tag);
    v.className = cls;
    v.textContent = value ?? "";
    return v;
  }
  const fmt = (n) => n.toLocaleString("ko-KR");
  let group = "all";
  function explain(id) {
    if ($("run").value === "guard") {
      if (id === "all")
        return (
          "판매자가 별도 API로 개수와 검증값을 확인했습니다. 복구 방식의 마감 전 표시는 1차 " +
          original.scores.resume.shown +
          "건에서 2차 " +
          scores.resume.shown +
          "건으로 바뀌었습니다."
        );
      if (id === "shared")
        return "변경 행이 빠져도 별도 API로 검증값을 바로잡아 누락을 감지했습니다. 최신 두 쪽을 다시 읽었습니다.";
    }
    return why[id];
  }
  function chart() {
    const list = groups(events, group),
      m = $("metric").value;
    const values = keys.map((k) => count(list, k, m, scores));
    const max = Math.max(1, m === "shown" ? list.length : Math.max(...values));
    $("display").textContent =
      m === "shown"
        ? "마감 전 알림"
        : m === "calls"
          ? "복귀 직후 목록 요청"
          : "후보 상품 재확인";
    $("status").textContent = explain(group);
    $("chart").replaceChildren();
    keys.forEach((k, i) => {
      const row = el(
        "div",
        "bar " +
          (k === "resume"
            ? ""
            : k === "last" || k === "three"
              ? "issue"
              : "base"),
      );
      const track = el("div", "track"),
        fill = el("div", "");
      fill.style.width = (100 * values[i]) / max + "%";
      track.append(fill);
      row.append(
        el("span", "", names[k]),
        track,
        el(
          "strong",
          "",
          values[i] + (m === "shown" ? " / " + list.length + "건" : "회"),
        ),
      );
      $("chart").append(row);
    });
  }
  function detail() {
    const e = events.find((x) => x.sku === $("case").value);
    const code = e.returns[0];
    $("scenario").textContent =
      "기기에 " +
      e.start +
      "판이 저장돼 있었습니다. " +
      (e.start + 1) +
      "판에서 할인이 시작됐고 " +
      e.end +
      "판에 돌아왔습니다.";
    $("rail").replaceChildren(
      ...Array.from({ length: 8 }, (_, i) =>
        el(
          "span",
          i >= e.gap ? "" : e.gap - i <= 3 ? "seen" : "lost",
          i >= e.gap ? "·" : e.start + i + 1 + "판",
        ),
      ),
    );
    $("detail").replaceChildren();
    for (const k of ["three", "resume", "full"]) {
      const trace = scores[k].traces[e.sku];
      const card = el("div", "card");
      card.append(
        el("b", "", names[k]),
        el(
          "span",
          "",
          trace?.shown
            ? (trace.first / 1000).toFixed(3) + "초에 표시"
            : "표시 없음",
        ),
        el(
          "small",
          "",
          (k === "resume" ? routes[e.route] + " · " : "") +
            "목록 " +
            e.calls[k] +
            "회",
        ),
      );
      $("detail").append(card);
    }
    $("receipt").textContent =
      e.sku +
      " · " +
      (code === 91
        ? "저장 직전 종료 후 같은 입력으로 다시 저장했습니다."
        : code === 92
          ? "저장 직후 종료해 남겨 둔 확인 요청으로 재개했습니다."
          : e.fault === "shared"
            ? explain("shared")
            : e.route === "changes"
              ? "저장된 목록에 변경만 적용했습니다."
              : "최신 전체 두 쪽을 다시 읽었습니다.");
  }
  function select(id) {
    group = id;
    document
      .querySelectorAll("nav button")
      .forEach((b) => b.setAttribute("aria-pressed", String(b.id === id)));
    const list = groups(events, id);
    $("case").replaceChildren(
      ...list.map((e) => new Option(e.sku + " · " + e.gap + "회 갱신", e.sku)),
    );
    if (id === "all" || id === "clean") $("case").value = "LOC08";
    chart();
    detail();
  }
  function estimate() {
    const extra = Number($("extra").value),
      row = healthy[$("keep").value],
      total = cost(row, extra),
      full = cost(healthy.full, extra);
    $("estimate").textContent =
      "전체를 다시 받은 횟수는 " +
      (row.calls - 26) / 2 +
      "회입니다. 목록 요청 " +
      row.calls +
      "회에 " +
      fmt(total) +
      "바이트로, 매번 전체를 읽은 " +
      fmt(full) +
      "바이트의 " +
      ((100 * total) / full).toFixed(1) +
      "%입니다.";
    $("actual").textContent =
      [
        ["전체 HTML", "html"],
        ["전체 JSON", "full"],
        ["세 판 + 검증·복구", "resume"],
        ["관심 번호 조회", "direct"],
      ]
        .map(([n, k]) => n + " " + fmt(cost(actual[k], extra)) + "바이트")
        .join(" · ") +
      ". 복구에는 첫 저장 " +
      fmt(cost(actual.bootstrap, extra)) +
      "바이트가 추가됩니다.";
  }
  for (const b of document.querySelectorAll("nav button"))
    b.onclick = () => select(b.id);
  $("run").onchange = () => {
    const last = $("case").value;
    ({ scores, events, actual } =
      $("run").value === "guard" ? original.follow : original);
    select(group);
    $("case").value = last;
    detail();
    estimate();
  };
  $("case").onchange = detail;
  $("metric").onchange = chart;
  for (const k of Object.keys(healthy))
    if (k !== "full") $("keep").add(new Option(k + "판", k));
  $("keep").value = "3";
  $("keep").onchange = estimate;
  $("extra").onchange = estimate;
  select("all");
  estimate();
})();
