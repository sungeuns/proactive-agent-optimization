"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  let format = 0,
    forecast = null;
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const labels = {
    shown: "유효 표시",
    blank: "표시 없음",
    gap: "관측 공백",
    short: "1초 미만",
    stopped: "철회 보류",
    rejected: "검산 거절",
    blocked: "유효 시간 부족",
    clock: "시각 미확인",
    late: "늦은 표시",
    duplicate: "중복",
    unsafe: "승인 불일치",
    wrong: "금액 불일치",
    early: "승인 전",
    cart: "승인 미확인",
  };
  const reasons = {
    off: "철회",
    reject: "거절",
    late: "회신 지연",
    occupied: "앞선 표시와 충돌",
    none: "미조회",
  };
  function info() {
    const mode = $("mode").value,
      terms = ["terms", "factor"].includes(mode),
      split = !["terms", "time"].includes(mode);
    const names = terms
      ? ["마감 미표기", "마감 명시"]
      : ["기존 첫 확인", "빠른 첫 확인"];
    const arms = data[mode].result.arms.slice(format, format + 2);
    const lanes = [format, format + 1];
    if (mode === "swap") lanes.reverse();
    return { mode, terms, split, names, arms, lanes };
  }
  function chart() {
    const { mode, names, lanes } = info();
    const groups = lanes.map((i) =>
      data[mode].groups.find(
        (g) => g.case === $("cases").value && g.lane === i,
      ),
    );
    const first = groups[0];
    $("scenario").textContent = first.case.startsWith("slow")
      ? "각 검산 응답에 700ms를 더한 회차입니다."
      : "일반 응답 회차입니다.";
    $("timeline").replaceChildren();
    groups.forEach((g, j) => {
      const section = el("div", null, "chart");
      section.append(
        el("h3", names[j]),
        el("small", "게시 수신 " + g.event + "ms · 첫 대기 " + g.delay + "ms"),
      );
      const axis = el("div", null, "axis");
      for (let i = 0; i <= 7; i++) axis.append(el("span", i + "초"));
      section.append(axis);
      for (const x of g.units) {
        const unit = el("div", null, "unit");
        const top = el("div", null, "row");
        const words = labels[x.reason] || x.reason;
        top.append(
          el("b", x.sku + " · " + x.due / 1000 + "초 마감"),
          el(
            "small",
            reasons[x.status] ? reasons[x.status] + " · " + words : words,
          ),
        );
        const lane = el("div", null, "lane");
        const segment = (start, end, cls) => {
          if (start === null || end === null) return;
          const e = el("span", null, cls);
          e.style.left = Math.min(start, 7000) / 70 + "%";
          if (cls !== "end")
            e.style.width = Math.max(0, Math.min(end, 7000) - start) / 70 + "%";
          lane.append(e);
        };
        segment(x.ask, x.reply, "ask");
        segment(x.first, x.last, "display");
        segment(x.due, x.due, "end");
        const detail =
          x.ask === null
            ? "조회 기록 없음"
            : "검산 " +
              x.ask +
              "–" +
              x.reply +
              "ms" +
              (x.first === null
                ? ""
                : " · 첫 표시 " + x.first + "ms · 연속 " + x.span + "ms");
        unit.append(top, lane, el("small", detail));
        section.append(unit);
      }
      if (g.unreadable)
        section.append(
          el(
            "p",
            "읽을 수 없는 표본 " +
              g.unreadable +
              "개가 있어 전체 판정을 보류했습니다.",
            "mini",
          ),
        );
      $("timeline").append(section);
    });
  }
  function render() {
    const { mode, terms, split, names, arms } = info();
    $("html").setAttribute("aria-pressed", String(format === 0));
    $("json").setAttribute("aria-pressed", String(format === 2));
    $("method").textContent =
      (terms
        ? "첫 대기는 같습니다. " +
          (format === 0 ? "HTML의 time 요소" : "오퍼의 validThrough") +
          "에 종료 시각을 명시한 효과를 비교합니다."
        : "모두 마감을 알고 있습니다. 게시 수신 후 840ms 대기와 회차별 40~160ms 대기를 비교합니다.") +
      (split
        ? " 앞선 표시 중에도 검산할 수 있습니다."
        : " 앞선 표시의 1,400ms 여유가 끝난 뒤에 검산합니다.");
    $("summary").replaceChildren();
    arms.forEach((a, j) => {
      const r = a.primary,
        card = el("article");
      const value = el("strong", r.shown + " / " + r.eligible);
      value.append(el("small", "  유효 표시"));
      const bar = el("div", null, "bar");
      for (const k of ["shown", "miss", "unknown"]) {
        const e = el("span", null, k);
        e.style.width = (r[k] * 100) / r.eligible + "%";
        bar.append(e);
      }
      card.append(
        el("h3", names[j]),
        value,
        bar,
        el(
          "p",
          "확정 누락 " +
            r.miss +
            "건 · 미확인 " +
            r.unknown +
            "건 · 검산 " +
            r.checks +
            "회",
        ),
        el(
          "small",
          "일반 " + a.normal.shown + "/18 · 지연 " + a.slow.shown + "/18",
        ),
      );
      $("summary").append(card);
    });
    const c = data[mode].result.compare[format === 0 ? "html" : "json"];
    $("delta").textContent =
      "유효 표시 차이  +" +
      c.gainLow +
      (c.gainLow === c.gainHigh ? "" : "~" + c.gainHigh) +
      "건  ·  " +
      (c.tenfold
        ? "미확인을 불리하게 세어도 이 표본에서 누락률이 10분의 1 이하입니다."
        : "이 표본으로 누락률 10분의 1 이하를 확인할 수 없습니다.");
    chart();
  }
  const names = data.time.groups.filter((g) => g.lane === 0).map((g) => g.case);
  names.forEach((s, j) => {
    const digits = s.slice(-3).split("").join("·");
    $("cases").append(
      new Option(
        j +
          1 +
          "회 · " +
          (s.startsWith("slow") ? "지연" : "일반") +
          " · " +
          digits +
          "초",
        s,
      ),
    );
  });
  $("cases").value = "slow375";
  $("html").onclick = () => {
    format = 0;
    render();
  };
  $("json").onclick = () => {
    format = 2;
    render();
  };
  $("mode").onchange = render;
  $("cases").onchange = chart;
  function estimate() {
    const wait = Number($("wait").value);
    $("ms").textContent = wait + "ms";
    forecast = null;
    $("save").disabled = true;
    $("pred").replaceChildren();
    $("err").textContent = "";
    try {
      const report = PhaseEstimate.compare($("csv").value, wait);
      for (const [k, title] of [
        ["fixed", "대기 840ms · 표시 중 검산"],
        ["serial", "선택한 대기 · 화면 대기"],
        ["orderOnly", "선택한 대기 · 마감 미표기"],
        ["early", "선택한 대기 · 마감 명시"],
      ]) {
        const q = report[k],
          card = el("article");
        const value = el("strong", q.possible + " / " + q.eligible);
        value.append(el("small", "  시간상 가능"));
        card.append(
          el("h3", title),
          value,
          el(
            "small",
            "검산 " +
              q.checks +
              "회 · 늦음 " +
              q.late +
              " · 충돌 " +
              q.occupied +
              " · 미조회 " +
              q.skipped,
          ),
        );
        $("pred").append(card);
      }
      forecast = report;
      $("save").disabled = false;
    } catch {
      $("err").textContent =
        "첫 줄의 열 이름과 각 행의 정수 6개를 확인하세요. 값은 1~3,600,000ms입니다.";
    }
  }
  function restore() {
    $("csv").value = sample;
    $("wait").value = 100;
    estimate();
  }
  $("jump").onclick = () => {
    $("planner").scrollIntoView();
    $("wait").focus({ preventScroll: true });
  };
  $("wait").oninput = $("csv").oninput = estimate;
  $("reset").onclick = restore;
  function download(content, type, name) {
    const link = el("a", null);
    link.href = URL.createObjectURL(new Blob([content], { type }));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }
  $("save").onclick = () => {
    if (forecast)
      download(
        JSON.stringify(forecast, null, 2),
        "phase-model.json",
        "application/json",
      );
  };
  if ($("kit"))
    $("kit").onclick = () =>
      download(
        Uint8Array.from(atob(bundle), (c) => c.charCodeAt(0)),
        "application/zip",
        "OfferWatch-FirstCheck.zip",
      );
  render();
  restore();
})();
