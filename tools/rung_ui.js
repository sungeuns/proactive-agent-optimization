"use strict";
const RungUI = (() => {
  const $ = (id) => document.getElementById(id);
  const set = (id, text) => ($(id).textContent = text);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const won = (n) => fmt(n) + "원";
  const el = (name, value = "", cls = "") => {
    const x = document.createElement(name);
    x.className = cls;
    x.textContent = value;
    return x;
  };
  const labels = {
    price: "단가 즉시",
    wait: "두 번째부터",
    move: "가격·요금 변경",
    free: "무료배송만",
    feeSafe: "배송료 · 확실",
    feePossible: "배송료 · 가능",
    totalSafe: "총액 · 확실",
    totalPossible: "총액 · 가능",
    totalJSON: "총액 · 확실 JSON",
    full: "정확한 배송료",
    changed: "단가 변경",
    stamp: "이전 요금과 변경 회차",
    exact: "정확한 배송료",
    below: "1단위 아래",
    paired: "두 지점 함께",
  };
  const data = Evidence.rung;
  function table(id, rows) {
    $(id).replaceChildren();
    for (const [k, v] of Object.entries(rows)) {
      const tr = $(id).insertRow();
      if (k === "totalSafe" || k === "totalPossible") tr.className = "focus";
      for (const field of [labels[k], fmt(v.timely), fmt(v.found), fmt(v.checks)])
        tr.insertCell().textContent = field;
    }
  }
  function bar(mode, x, n) {
    const node = el("div", "", "rBar"),
      track = el("b");
    for (const [k, v, color] of [
      ["첫 접속", x.timely, "#00715e"],
      ["이후 발견", x.found - x.timely, "#6abda1"],
      ["미리 소진", x.spentEarly, "#eab160"],
    ]) {
      const part = el("i");
      part.style.width = (n ? (100 * v) / n : 0) + "%";
      part.style.background = color;
      part.title = k + " " + v + "건";
      track.append(part);
    }
    track.setAttribute("role", "img");
    track.setAttribute(
      "aria-label",
      "첫 접속 " +
        x.timely +
        "건, 나중에 " +
        (x.found - x.timely) +
        "건, 미리 소진 " +
        x.spentEarly +
        "건",
    );
    node.append(el("span", labels[mode]), track, el("strong", x.found + " / " + n));
    return node;
  }
  function risk(d, edges) {
    return (
      "수신한 판매 중인 상품 행 " +
      fmt(d.offers) +
      "건 중 단가와 총액 상한으로 배송료를 역산할 수 있는 행은 기본 " +
      fmt(d.single) +
      "건, 두 지점을 함께 쓰면 " +
      fmt(edges.single.both) +
      "건입니다. 배송료가 유지된 기간까지 안다면 기본 방식에서도 " +
      fmt(d.withHistory) +
      "건을 알아낼 수 있습니다."
    );
  }
  let labCache = null;
  function lab() {
    const g = +$("rStep").value,
      b = +$("rBudget").value,
      m = $("rMask").value,
      shop = $("rStore").selectedIndex;
    const frames = data.frames[shop];
    if (labCache?.g !== g || labCache.shop !== shop)
      labCache = { g, shop, bundle: RungStudy.build(frames, g) };
    const bundle = labCache.bundle,
      seen = RungStudy.visible(bundle.steps, m);
    const { totals: v } = RungStudy.compare(bundle, seen, b),
      edges = RungStudy.edges(bundle, seen, b);
    const p = v.policies,
      cap = v.reachable;
    set("rTitle", b % g === 0 ? "한도가 눈금과 일치합니다" : "한도가 눈금 사이에 있습니다");
    set("rWhy", "첫 구간 " + v.firsts + "건 중 접속 가능 " + cap + "건 · 두 지역 합산");
    set("rCertain", p.totalSafe.found + " / " + cap);
    set("rMaybe", p.totalPossible.found + " / " + cap);
    for (const btn of document.querySelectorAll("[data-limit]"))
      btn.setAttribute("aria-pressed", String(+btn.dataset.limit === b));
    $("rBars").replaceChildren(...Rung.modes.map((k) => bar(k, p[k], cap)));
    set(
      "rMore",
      "총액을 " +
        won(g) +
        " 단위로 올려 공개합니다. 상한이 예산 안일 때만 확인하면 " +
        (cap - p.totalSafe.found) +
        "건을 놓칩니다. 가능성이 있을 때 바로 확인하면 " +
        p.totalPossible.spentEarly +
        "건에서 조회를 너무 일찍 씁니다.",
    );
    table("rTable", p);
    const list = $("endings");
    list.replaceChildren();
    for (const [key, title, example] of [
      ["00", "기본 눈금", 10000],
      ["99", "눈금보다 1원 아래", 9999],
      ["both", "두 지점 함께", null],
    ]) {
      const item = el("div", "", "endOption"),
        left = el("div", title);
      left.append(
        el("small", example !== null ? "예시 " + won(example) : "예시 9,999원과 10,000원"),
      );
      const right = el("div");
      right.append(
        el("strong", "발견 " + edges.policies[key].found + " / " + cap),
        el("small", "역산 " + edges.single[key] + "행"),
      );
      item.append(left, right);
      list.append(item);
    }
    set("rRisk", risk(v.disclosure, edges));
    const sweep = data.stress[shop][g][m];
    set(
      "rSweep",
      "사후 비교 · 9,000~10,500원 사이 1,501개 예산을 모두 대입하면 " +
        fmt(sweep.reachable) +
        "건 중 기본 눈금은 " +
        fmt(sweep.policies["00"].found) +
        "건, 두 지점은 " +
        fmt(sweep.policies.both.found) +
        "건을 찾습니다. 실제 고객의 예산 분포는 알 수 없습니다.",
    );
  }
  function screens() {
    const a = data.cases[$("rTrial").selectedIndex][$("rCase").value];
    const path = $("rPath"),
      out = $("rScreens");
    path.replaceChildren();
    out.replaceChildren();
    a.docs.forEach((doc, i) => {
      const [, p, f] = Stamp.decode(doc, "full")[6].find((v) => v[0] === a.item);
      const station = el("div", "", "station" + (i === 1 ? " off" : ""));
      station.append(
        el("b", ["1 · 첫 접속", "2 · 기기 꺼짐", "3 · 복귀"][i]),
        el("strong", won(p + f)),
        el("small", "상품 " + won(p) + " ＋ 배송 " + won(f)),
      );
      path.append(station);
    });
    const n = Object.values(a.runs).filter((r) => r.hit).length;
    set(
      "rReceipt",
      a.item +
        " · 한도 " +
        won(a.budget) +
        " · 총 10가지 방법 중 " +
        n +
        "가지가 실제 금액을 표시했습니다.",
    );
    for (const k of Rung.modes) {
      const r = a.runs[k],
        cell = el("section", labels[k], r.hit ? "pass" : "");
      cell.append(
        el("strong", r.hit ? r.hit[1] : "표시 없음"),
        el(
          "small",
          r.hit
            ? (r.hit[0] ? "복귀" : "처음") +
                " · " +
                ((r.hit[3] - r.hit[2]) / 1000).toFixed(3) +
                "초"
            : "조회 " + r.checks + "회",
        ),
      );
      out.append(cell);
    }
  }
  function history() {
    const y = $("rYear").selectedIndex,
      panel = data.panels[y],
      m = $("rConnect").value,
      target = $("rTarget").value;
    const x = panel[target],
      r = x[m],
      s = r.steps[$("rUS").value];
    const { price, changed, stamp, free, exact } = r;
    table("rHistory", {
      price,
      changed,
      free,
      stamp,
      feeSafe: s.feeSafe,
      feePossible: s.feePossible,
      totalSafe: s.totalSafe,
      totalPossible: s.totalPossible,
      exact,
    });
    set(
      "rPublic",
      "첫 구간 " +
        fmt(x.firsts) +
        "건 중 접속 가능 " +
        fmt(r.reachable) +
        "건 · 총액이 한도 안일 가능성이 있을 때 조회하면 " +
        fmt(s.totalPossible.found) +
        "건을 찾고 " +
        fmt(s.totalPossible.spentEarly) +
        "건은 미리 소진합니다.",
    );
    const ref = data.ends[y];
    set(
      "rEffect",
      target === "dollar"
        ? "목표 한도를 달러 단위로 내리면 센트 기준보다 기회가 " +
            fmt(panel.cent.firsts - x.firsts) +
            "건 줄어듭니다. 사용자 예산은 임의로 바꾸지 않습니다."
        : "1달러 단위에서 두 지점을 함께 쓰면 상한이 한도 이내인 첫 구간을 " +
            fmt(ref[m].Tboth.safe.found - ref[m].T00.safe.found) +
            "건 더 찾습니다. 전체 " +
            fmt(ref.exposure.observations) +
            "개 관측 중 유료 배송비를 정확히 역산할 수 있는 관측은 " +
            fmt(ref.exposure.Tboth.paid) +
            "개입니다. 이 수는 접속 일정과 무관합니다.",
    );
  }
  let input = null;
  function invalidate() {
    $("localSave").disabled = true;
    if (input) input.report = null;
  }
  function own() {
    invalidate();
    if (!input || !$("ownRung").open || $("results").hidden) return;
    const { frames, budget, us, source } = input;
    const g = +$("localStep").value,
      pattern = $("localMask").value;
    const seen = RungStudy.visible(frames.length, pattern);
    if (input.bundle?.g !== g) input.bundle = RungStudy.build(frames, g, us ? "USD" : "KRW");
    const { totals: v } = RungStudy.compare(input.bundle, seen, budget),
      edges = RungStudy.edges(input.bundle, seen, budget);
    set(
      "localHead",
      v.known
        ? "대상 " +
            fmt(v.known) +
            "개 · 첫 구간 " +
            fmt(v.firsts) +
            "건 중 " +
            fmt(v.reachable) +
            "건에 접속 가능 · 미상 제외 " +
            fmt(v.n - v.known) +
            "개"
        : "금액과 재고를 모두 아는 상품이 없습니다.",
    );
    table(
      "localTable",
      v.known ? { ...v.policies, below: edges.policies["99"], paired: edges.policies.both } : {},
    );
    $("localRisk").hidden = !v.known;
    set("localRisk", v.known ? risk(v.disclosure, edges) : "");
    if (!v.known) return;
    input.report = {
      version: "rung-report-1",
      source,
      format: us ? "usd" : $("area").value,
      budgetMinor: budget,
      step: g,
      pattern,
      totals: v,
      edges,
    };
    $("localSave").disabled = false;
  }
  function attach(frames, budget, us, source) {
    if (!input) {
      const opts = us
        ? [
            [10, "10센트"],
            [100, "1달러"],
            [500, "5달러"],
          ]
        : [
            [100, "100원"],
            [500, "500원"],
            [1000, "1,000원"],
          ];
      $("localStep").replaceChildren(...opts.map(([v, label]) => new Option(label, String(v))));
      $("localStep").selectedIndex = us ? 0 : 1;
    }
    input = { frames, budget, us, source, bundle: input?.frames === frames ? input.bundle : null };
    $("ownRung").hidden = false;
    own();
  }
  $("localSave").onclick = () => {
    if (!input?.report || $("results").hidden || !$("ownRung").open) return;
    const link = el("a");
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(input.report, null, 2)], { type: "application/json" }),
    );
    link.download = "offerwatch-once.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  function clear() {
    invalidate();
    input = null;
    $("ownRung").open = false;
    $("rungLab").hidden = $("ownRung").hidden = true;
    $("localMask").value = "all";
    for (const k of ["localStep", "localHead", "localTable", "localRisk"]) $(k).replaceChildren();
  }
  function show() {
    $("rungLab").hidden = false;
    lab();
    screens();
    history();
  }
  $("rBudget").replaceChildren(...data.budgets.map((v) => new Option(won(v), String(v))));
  $("rBudget").value = "10000";
  for (const btn of document.querySelectorAll("[data-limit]"))
    btn.onclick = () => {
      $("rBudget").value = btn.dataset.limit;
      lab();
    };
  for (const id of ["rBudget", "rStep", "rMask", "rStore"]) $(id).onchange = lab;
  for (const id of ["rYear", "rTarget", "rUS", "rConnect"]) $(id).onchange = history;
  $("rTrial").onchange = $("rCase").onchange = screens;
  $("localStep").onchange = $("localMask").onchange = $("ownRung").ontoggle = own;
  return { show, attach, clear, invalidate };
})();
