"use strict";
(() => {
  const $ = (id) => document.getElementById(id),
    data = JSON.parse($("data").textContent);
  const labels = {
    html: "일반 HTML 단가",
    schema: "기본 JSON-LD",
    learn: "재방문 때 발견",
    link: "설명 문서 먼저",
    inline: "사전 안내 가격표",
    native: "기존 Store API",
  };
  const keys = Object.keys(labels),
    fmt = (n) => n.toLocaleString("ko-KR"),
    text = (id, v) => ($(id).textContent = v);
  const node = (tag, val, cls) => {
    const el = document.createElement(tag);
    if (val !== null) el.textContent = val;
    if (cls) el.className = cls;
    return el;
  };
  const rows = data.stores.flat();
  let phase = 1;
  function draw() {
    const all = $("outside").checked;
    const cases = rows.filter(
      ([kind]) => kind === "sale" || (kind === "omitted" && all),
    );
    const hits = {};
    $("bars").replaceChildren();
    for (const k of keys) {
      const n = cases.filter(
        ([, , cells]) =>
          cells[k][0] !== null && cells[k][0] + 500 <= phase * data.period,
      ).length;
      hits[k] = n;
      const line = node("div", null, "chart " + k),
        rail = node("div", null, "rail"),
        fill = node("div", null, "fill");
      fill.style.width = (100 * n) / cases.length + "%";
      rail.append(fill);
      line.append(node("span", labels[k]), rail, node("b", n + "건"));
      $("bars").append(line);
    }
    for (const [i, k] of ["early", "final"].entries())
      $(k).setAttribute("aria-pressed", String(i + 1 === phase));
    text(
      "when",
      phase === 1 ? "첫 확인 · 3.6초 이내" : "두 번째 확인 · 7.2초 이내",
    );
    text("mainValue", hits.inline + "건");
    text("denom", "/ " + cases.length + "건");
    text(
      "delta",
      "일반 HTML보다 " +
        (hits.inline - hits.html) +
        "건 더 표시했습니다. 같은 상품을 JSON-LD로 읽을 때는 일반 HTML과 같았습니다.",
    );
    text(
      "nativeNote",
      hits.native === hits.inline
        ? "기존 Store API와 결과가 같습니다."
        : "기존 Store API가 " +
            (hits.native - hits.inline) +
            "건 더 표시했습니다.",
    );
    text(
      "takeaway",
      all
        ? "판매자가 가격표에서 제외한 상품도 매장 기본 목록에는 남아 있었습니다. 가격표에서 빠진 네 건을 포함하면 기본 목록의 성공률이 가장 높습니다."
        : phase === 1
          ? "첫 확인에 12개를 함께 읽은 두 방식이 모두 성공했습니다. 설명 문서를 먼저 읽은 방식은 다음 기회까지 기다려야 했습니다."
          : "첫 상품을 열 때 가격표를 발견하거나 설명 문서를 따로 읽어도 두 번째 확인까지는 24건을 모두 표시했습니다.",
    );
  }
  function table(id, heads, entries, cls = "") {
    const box = $(id);
    box.replaceChildren();
    box.setAttribute("role", "table");
    for (const [i, cells] of [heads, ...entries].entries()) {
      const line = node("div", null, "trow " + cls);
      line.setAttribute("role", "row");
      for (const [j, value] of cells.entries()) {
        const parts = String(value).split("|");
        const cell = node(i && j === cells.length - 1 ? "b" : "span", parts[0]);
        if (parts.length > 1) cell.append(node("small", parts[1]));
        cell.setAttribute("role", i ? "cell" : "columnheader");
        line.append(cell);
      }
      box.append(line);
    }
  }
  function walk() {
    const [kind, fixed] = $("event").value.split("/");
    const i =
      kind === "sale"
        ? Number($("position").value)
        : kind === "revoked"
          ? 2
          : Number(fixed || 0);
    $("position").disabled = kind !== "sale";
    $("position").value = i;
    const cells = data.stores[Number($("shop").value)].find(
      ([k, p]) => k === kind && p === i,
    )[2];
    const facts = {
      sale: "단가 100,000원에 쿠폰을 적용한 배송 포함 금액은 90,000원입니다.",
      fee: "단가는 99,999원이지만 배송료 15,000원이 붙어 104,999원입니다. 한도 10만 원을 넘습니다.",
      out: "품절 상품은 알림을 표시하지 않습니다.",
      omitted:
        "기본 상품 페이지에서 구매할 수 있지만 판매자가 가격표에는 넣지 않았습니다.",
      revoked:
        "조회 전에 동의를 철회했습니다. 기기는 새 요청을 하지 않았습니다.",
    };
    text("fact", "DP" + String(i + 1).padStart(2, "0") + " · " + facts[kind]);
    const actions = {
      page: "상품 페이지",
      doc: "설명 문서",
      native: "기본 목록",
      prices: "가격표",
      stop: "중지",
    };
    table(
      "steps",
      ["방법", "첫 확인", "두 번째", "첫 표시"],
      keys.map((k) => {
        const [t, steps] = cells[k];
        return [
          labels[k],
          ...steps.map(
            ([v, amount]) =>
              actions[v] + (amount ? "|" + fmt(amount) + "원" : ""),
          ),
          t === null ? "없음" : (t / 1000).toFixed(3) + "초",
        ];
      }),
    );
  }
  function history() {
    const e = $("dataset").value === "electronics";
    for (const el of document.querySelectorAll(".e")) el.hidden = !e;
    for (const el of document.querySelectorAll(".c")) el.hidden = e;
    const source = e
      ? data.electronics[$("rate").value + "/" + $("campaign").value]
      : data.cosmetics[$("group").value];
    const values = e ? source.hits : source[$("quota").value];
    const names = [
      "상품별 순환",
      labels.learn,
      labels.link,
      labels.inline,
      labels.native,
    ];
    text(
      "scope",
      "확인 가능한 첫 기회 " +
        fmt(source.n) +
        "건 · " +
        (e
          ? "행사 종료 전까지 집계"
          : "17일간 관측 · 가상 등록 " + fmt(source.pairs) + "건"),
    );
    table(
      "table",
      ["방법", "첫 기회 확인", e ? "행사 종료 전" : "관측 종료 전"],
      values.map((pair, i) => [names[i], ...pair.map((v) => fmt(v) + "건")]),
      "hist",
    );
    const delta = values[3][0] - values[1][0];
    text(
      "compare",
      "사전 안내로 첫 기회에 확인한 건수는 재방문 때 발견한 방식" +
        (delta === 0
          ? "과 같습니다."
          : "보다 " +
            fmt(Math.abs(delta)) +
            "건 " +
            (delta > 0 ? "많습니다." : "적습니다.")) +
        " 기본 목록에서도 같은 상품 정보를 주면 사전 안내와 같은 결과입니다.",
    );
  }
  for (let i = 0; i < 12; i++)
    $("position").add(new Option(i + 1 + "번째 상품", i));
  $("position").value = 11;
  function budget() {
    const r = data.budgets[$("month").value + "/" + $("band").value],
      key = $("rule").value;
    const label = {
      single: "단건 순환",
      one: "묶음 · 1개",
      burst4: "묶음 · 4개",
      burst8: "묶음 · 8개",
      fresh8: "새 가격 우선",
      busy8: "배송료 제한",
    };
    const current = r[key],
      control = r.one;
    text(
      "budgetScope",
      "등록자·월 " +
        fmt(r.buyers) +
        "건 · 첫 기회 " +
        fmt(r.n) +
        "건 · 각 회차에 하나씩 충전",
    );
    table(
      "quotaTable",
      ["방법", "첫 기회", "기간 내", "카트 사용"],
      ["single", "one", key].map((m) => [
        label[m],
        fmt(r[m][0]) + "건",
        fmt(r[m][1]) + "건",
        fmt(r[m][3]) + "회",
      ]),
    );
    const left = current[3] - control[3];
    text(
      "change",
      "묶음 1개 기준보다 첫 기회를 " +
        fmt(current[4]) +
        "건 더 찾고 " +
        fmt(current[5]) +
        "건 놓쳤습니다. 카트 사용은 " +
        (!left
          ? "같습니다."
          : fmt(Math.abs(left)) +
            "회 " +
            (left > 0 ? "늘었습니다." : "줄었습니다.")),
    );
    text(
      "caveat",
      "선택한 방식의 공개 조회는 " +
        fmt(current[2]) +
        "회입니다. " +
        (key === "busy8"
          ? "이 조건은 11월에 이득이 집중됐고 이후 세 달에는 일부 기회를 더 놓쳤습니다."
          : "확인 횟수를 모아도 실제로 사용할 수 있는 만큼만 차감합니다."),
    );
  }
  for (const k of ["month", "band", "rule"]) $(k).onchange = budget;
  budget();
  $("early").onclick = () => {
    phase = 1;
    draw();
  };
  $("final").onclick = () => {
    phase = 2;
    draw();
  };
  $("outside").onchange = draw;
  for (const k of ["shop", "event", "position"]) $(k).onchange = walk;
  for (const k of ["dataset", "campaign", "rate", "group", "quota"])
    $(k).onchange = history;
  draw();
  walk();
  history();
})();
