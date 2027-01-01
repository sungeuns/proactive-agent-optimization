"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const db = JSON.parse(el("records").textContent);
  const arms = {
    html: "일반 HTML",
    offers: "표준 오퍼",
    text: "보류 반영 문장",
    property: "보류 반영 속성",
    queued: "발신 전 확인",
    gate: "표시 직전 확인",
    poll: "매번 확인",
    watch: "변경 시 확인",
  };
  const scenarios = [
    "처음부터 구매 가능",
    "계속 보류 중",
    "발신 전에 재선점",
    "표시 직전에 재선점",
    "발신 전에 해제",
    "표시 직전에 해제",
    "잠시 잡혔다가 다시 해제",
    "표시 직후 재선점",
    "표시 후반 재선점",
    "표시 직후 해제",
    "마지막 관측에 해제",
    "표시 중 재선점 후 해제",
    "표시 전 동의 철회",
    "표시 중 동의 철회",
    "두 번 열리는 재고",
    "대기 중에만 잠깐 해제",
  ];
  const num = (n) => n.toLocaleString("ko-KR");
  function node(kind, value, cls) {
    const x = document.createElement(kind);
    if (value !== undefined) x.textContent = value;
    if (cls) x.className = cls;
    return x;
  }
  for (const [i, label] of scenarios.entries()) {
    const option = node("option", label);
    option.value = i;
    el("scenario").append(option);
  }
  el("scenario").value = "11";
  function report() {
    el("totals").replaceChildren();
    for (const [key, label] of Object.entries(arms)) {
      const r = db.totals[key],
        tr = node("tr");
      tr.append(
        node("th", label),
        node("td", r[el("rule").value] + " / " + r.opportunity),
        node("td", r.stock + "회"),
        node("td", r.calls + "회"),
      );
      el("totals").append(tr);
    }
  }
  el("rule").addEventListener("change", report);
  report();
  function render() {
    const c =
      db.cases[Number(el("scenario").value) + 16 * Number(el("repeat").value)];
    const start = c.states[1][0],
      end = c.end;
    const rows = c.rows;
    el("sku").textContent =
      c.sku +
      " · 배송 포함 " +
      num(99000 - (Number(c.sku.slice(-3)) - 101) * 100) +
      "원";
    const count = Object.values(rows).filter((x) => x.hit).length;
    el("summary").textContent = rows.html.opportunity
      ? "1초 이상 읽을 기회가 있었습니다. 여덟 방식 중 " +
        count +
        "개가 제때 표시했습니다."
      : "화면을 열 수 있는 시점부터 1초 이상 이어진 유효한 기회가 없었습니다.";
    el("axis").textContent = num(end - start) + "ms";
    el("lanes").replaceChildren();
    function lane(label, runs, note) {
      const box = node("div", undefined, "lane");
      const track = node("div", undefined, "track");
      for (const [name, lo, hi] of runs) {
        const bar = node("span", undefined, name);
        const left = Math.max(start, lo),
          right = Math.min(end, hi);
        if (left > right) continue;
        bar.style.left = (100 * (left - start)) / (end - start) + "%";
        bar.style.width = (100 * (right - left)) / (end - start) + "%";
        track.append(bar);
      }
      box.append(node("span", label), track, node("span", note));
      el("lanes").append(box);
    }
    const stock = c.states
      .slice(1)
      .map(([at, state], i) => [state, at, c.states[i + 2]?.[0] ?? end]);
    lane("매장과 동의", stock, "이번 실행의 기록");
    for (const [k, label] of Object.entries(arms)) {
      const r = rows[k];
      let note = r.hit ? "1초 충족" : r.shown ? "1초 미달" : "표시 없음";
      if (r.stock) note += " · 보류 " + num(r.stock_ms) + "ms";
      else if (r.revoked) note += " · 철회 후 잔류";
      else if (r.best_ms) note += " · " + num(r.best_ms) + "ms";
      lane(label, r.runs, note);
    }
  }
  function speed() {
    el("speeds").replaceChildren();
    for (const [key, label] of [
      ["tick", "정기 확인"],
      ["verify", "신호 후 카트 확인"],
      ["rescue", "신호로 즉시 회수"],
    ]) {
      const [lo, hi] = db.veto[key][el("lag").value],
        box = node("div", undefined, "speed");
      box.append(
        node("span", label),
        node("b", num(hi) + " ms"),
        node("small", "관측 범위 " + num(lo) + "–" + num(hi) + " ms"),
      );
      el("speeds").append(box);
    }
  }
  el("scenario").addEventListener("change", render);
  el("repeat").addEventListener("change", render);
  el("lag").addEventListener("change", speed);
  const input = el("input"),
    result = el("assessment");
  function clearResult() {
    result.textContent = "";
  }
  el("load").addEventListener("click", () => {
    input.value = JSON.stringify(db.sample);
    clearResult();
  });
  input.addEventListener("input", clearResult);
  el("clear").addEventListener("click", () => {
    input.value = "";
    clearResult();
    input.focus();
  });
  el("grade").addEventListener("click", () => {
    try {
      const r = gradeTimeline(input.value);
      const parts = [
        r.clean
          ? "잔류 없이 1초 충족"
          : r.hit
            ? "1초 충족 · 추가 점검 필요"
            : r.opportunity
              ? "유효 표시 미충족"
              : "1초 기회 없음",
        "연속 유효 " + num(r.best_ms) + "ms",
        r.stock
          ? "보류 중 노출 " + num(r.stock_ms) + "ms"
          : "보류 중 노출 없음",
      ];
      if (r.revoked) parts.push("동의 철회 후 잔류");
      if (r.changing) parts.push("상태 변경 중 표시");
      if (r.wrong) parts.push("다른 상품 또는 가격");
      if (r.unknown) parts.push("판독 불명");
      if (r.gaps) parts.push("150ms 초과 공백 " + num(r.gaps) + "개");
      if (!r.closed) parts.push("마지막 빈 화면 미확인");
      if (r.first === "wait") parts.push("표시 가능 시점 전 노출");
      result.textContent = parts.join(" · ");
    } catch {
      result.textContent =
        "시각 순서, 상태, 화면 표본과 열 이름을 확인하세요. 실측 예시를 기준으로 입력할 수 있습니다.";
    }
  });
  render();
  speed();
})();
