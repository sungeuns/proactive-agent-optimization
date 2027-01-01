"use strict";
(() => {
  const $ = (id) => document.getElementById(id),
    fmt = (n) => n.toLocaleString("ko-KR");
  const data = JSON.parse($("measurements").textContent);
  const labels = {
    single: "한 개씩",
    five: "다섯 개씩",
    all: "25개 한 번에",
    lead: "처음 5개 후 20개",
    changed: "배송비 변경",
  };
  const node = (kind, text = "", cls = "") => {
    const element = document.createElement(kind);
    element.textContent = text;
    element.className = cls;
    return element;
  };
  const tracks = Object.entries(labels).map(([key, label]) => {
    const row = node("div", "", "stripe");
    row.dataset.id = key;
    const title = node("div");
    const stat = node("small");
    title.append(node("h3", label), stat);
    const marks = node("div", "", "marks");
    marks.setAttribute("aria-hidden", "true");
    const points = data.skus.map(() => node("i"));
    marks.append(...points);
    const count = node("b"),
      result = node("div", "", "result");
    result.append(count, node("small", " / 25"));
    row.append(title, marks, result);
    $("tracks").append(row);
    return { key, points, count, stat };
  });
  const cells = data.skus.map((name) => {
    const block = node("div", "", "cell"),
      val = node("strong"),
      stamp = node("span");
    block.append(node("span", name), val, stamp);
    $("cells").append(block);
    return { block, val, stamp };
  });
  const show = (el, text) => {
    if (el.textContent !== text) el.textContent = text;
  };
  const cuts = Array.from($("cuts").querySelectorAll("button"));
  function paint(ms) {
    const trial = data.stores[Number($("shop").value)];
    const current = $("pick").value;
    $("time").value = ms;
    $("clock").textContent = fmt(ms) + " ms";
    $("time").setAttribute("aria-valuetext", fmt(ms) + "밀리초");
    for (const b of cuts) b.setAttribute("aria-pressed", String(Number(b.dataset.at) === ms));
    const totals = {};
    for (const { key, points, count, stat } of tracks) {
      const { cells: stamps, calls } = trial[key];
      const times = stamps.filter(Boolean).map((x) => x[2]);
      const seen = times.filter((t) => t < ms).length;
      totals[key] = seen;
      show(
        stat,
        times.length
          ? calls + "회 요청 · 첫 " + Math.min(...times) + " ms"
          : "금액 불일치 · 2회 요청",
      );
      show(count, String(seen));
      points.forEach((p, i) => p.classList.toggle("filled", Boolean(stamps[i] && stamps[i][2] < ms)));
    }
    const option = trial[current],
      stale = current === "changed";
    show(
      $("note"),
      stale
        ? "배송비가 오른 뒤에도 5개는 예산 안에 들었지만 공지한 금액과 달라 표시하지 않았습니다."
        : "처음 5개를 먼저 요청하면 " +
            totals.lead +
            "개, 한 개씩 요청하면 " +
            totals.single +
            "개, 모두 한 번에 요청하면 " +
            totals.all +
            "개가 이 시각 전에 보였습니다.",
    );
    const end = Math.max(...option.cells.map((x) => (x ? x[2] : 0)));
    show(
      $("cost"),
      "단품 확인 요청 " +
        option.calls +
        "회 · 공지 포함 " +
        fmt(option.bytes) +
        " B" +
        (end ? " · 25개 모두 표시 " + fmt(end) + " ms" : " · 이전 금액 표시 없음"),
    );
    cells.forEach(({ block, val, stamp }, i) => {
      const line = option.cells[i],
        ok = Boolean(line && line[2] < ms);
      block.classList.toggle("ok", ok);
      show(val, ok ? line[0] : stale ? "표시 보류" : "—");
      show(stamp, ok ? fmt(line[2]) + " ms" : stale ? "금액 불일치" : "표시 전");
    });
  }
  let frame = null,
    paused = false;
  function halt(suspend = false) {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    paused = suspend && Number($("time").value) < 6000;
    $("play").textContent = paused ? "▶ 계속" : "▶ 재생";
  }
  $("play").addEventListener("click", () => {
    if (frame !== null) return halt(true);
    const start = performance.now() - (paused ? Number($("time").value) : 0);
    $("play").textContent = "Ⅱ 멈춤";
    function advance(t) {
      const elapsed = Math.min(6000, Math.max(0, Math.floor(t - start)));
      paint(elapsed);
      if (elapsed >= 6000) halt();
      else frame = requestAnimationFrame(advance);
    }
    advance(performance.now());
  });
  for (const b of cuts)
    b.addEventListener("click", () => {
      halt();
      paint(Number(b.dataset.at));
    });
  $("time").addEventListener("input", () => {
    halt(true);
    paint(Number($("time").value));
  });
  for (const id of ["shop", "pick"])
    $(id).addEventListener("change", () => paint(Number($("time").value)));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && frame !== null) halt(true);
  });
  paint(1000);
})();
