(() => {
  const el = (id) => document.getElementById(id),
    text = (id, v) => {
      el(id).textContent = v;
    };
  const data = JSON.parse(el("records").textContent),
    lanes = data.arms;
  const fmt = (n) => n.toLocaleString("ko-KR");
  const titles = {
    html: "기본 HTML",
    offers: "기본 Offer 추가",
    flag: "첫 보류 정보",
    repair: "실패할 때 갱신",
    refresh: "견적 직전 갱신",
    four: "판매자에 최대 4개",
    bundle: "전 후보 위임",
    amend: "표시 전 변경 반영",
    last: "표시 직전 위임",
  };
  const how = {
    html: "공개 당시 HTML 가격과 재고 문구로 한 개를 고릅니다.",
    offers: "같은 HTML에 기본 Offer를 추가합니다.",
    flag: "최초 상품 정보에 다른 손님의 보류 여부를 반영합니다.",
    repair: "담지 못하거나 후보가 없을 때만 공개 목록을 다시 읽습니다.",
    refresh: "첫 견적 직전에 무조건 목록을 갱신하고 하나를 고릅니다.",
    four: "처음 견적을 받을 때 가장 싼 상품을 네 개까지 판매자에게 보냅니다.",
    bundle: "처음 견적을 받을 때 예산 안의 관심 상품을 모두 보냅니다.",
    amend: "표시 직전에 목록을 다시 읽고 후보가 바뀌면 이전 견적을 버립니다.",
    last: "처음에는 기다렸다가 표시 직전에 허용한 후보를 모두 보냅니다.",
  };
  const groups = {
    all: [0, 20],
    stable: [0, 6],
    before: [6, 12],
    after: [12, 18],
    empty: [18, 20],
  };
  const changes = [
    "최저가 등 여섯 개 보류",
    "유일한 상품 교체",
    "두 개 보류 해제",
    "더 싼 상품도 가능",
    "절반씩 교체",
    "전부 보류",
  ];
  const labels = [
    "모두 가능",
    "가장 비싼 것만",
    "가장 싼 것만",
    "비싼 여덟 개만",
    "번갈아 여덟 개",
    "네 개만",
    ...changes.map((t) => "견적 전 · " + t),
    ...changes.map((t) => "견적 후 · " + t),
    "처음부터 전부 보류",
    "검토 동의 철회",
  ];
  const grades = {
    hit: "최저가 일치",
    miss: "기회를 놓침",
    costly: "더 비싼 상품을 표시",
    unavailable: "이미 담을 수 없는 상품을 표시",
    quiet: "표시할 기회 없음",
    short: "표시 시간 부족",
  };
  const total = (k) => fmt(99000 - 100 * (Number(k.slice(3)) - 101)) + "원";
  for (const [id, m] of [
    ["basic", "html"],
    ["flag", "flag"],
    ["latest", "amend"],
  ])
    text(id, data.shared[m].hit + " / " + data.shared[m].opportunities + "회");
  labels.forEach((v, i) =>
    el("scenario").add(new Option(i + 1 + "회 · " + v, i)),
  );
  for (const k of lanes) el("method").add(new Option(titles[k], k));
  el("scenario").value = "9";
  el("person").value = "1";
  el("method").value = "amend";
  function show() {
    const j = Number(el("scenario").value),
      c = data.cases[j],
      p = c.users[Number(el("person").value)],
      k = el("method").value,
      a = p.arms[k];
    const possible = p.rank.html;
    text(
      "limits",
      "등록 " +
        p.watch.toString(2).replaceAll("0", "").length +
        "개 · 예산 " +
        fmt(p.cap) +
        "원 · 표시 준비 시 남은 시간 " +
        fmt(c.left) +
        "ms",
    );
    el("steps").replaceChildren();
    ["할인 공개", "첫 견적 시점", "표시 직전"].forEach((label, n) => {
      const best = possible.find((sku) => c.eligible[n].includes(sku)),
        node = document.createElement("div"),
        tag = document.createElement("small"),
        name = document.createElement("b"),
        desc = document.createElement("span");
      node.className = "step";
      tag.textContent = String(n + 1) + "　" + label;
      name.textContent =
        n === 2 && j === 19
          ? "동의 철회"
          : best
            ? best + " · " + total(best)
            : "후보 없음";
      desc.textContent =
        n === 2 && j === 19
          ? "새 확인 중단"
          : "예산 내 가능 " +
            possible.filter((k) => c.eligible[n].includes(k)).length +
            "개";
      node.append(tag, name, desc);
      el("steps").append(node);
    });
    text(
      "decision",
      titles[k] +
        "　/　" +
        grades[a.grade] +
        (a.sku
          ? " · " + a.sku + " · " + total(a.sku) + " · " + fmt(a.ms) + "ms"
          : ""),
    );
    el("decision").dataset.grade = a.grade;
    text(
      "request",
      how[k] +
        " 견적 " +
        a.quotes +
        "회 · 개인 요청에 포함한 상품 코드 " +
        a.listed +
        "개 · 장바구니 " +
        a.carts +
        "회.",
    );
    text("allowed", "한도 안의 관심 상품 " + (possible.join(", ") || "없음"));
    text(
      "other",
      "개인 견적에 보낸 코드 " +
        (a.trace
          .flat()
          .map((x) => x.join(", "))
          .join(" → ") || "없음"),
    );
    table();
  }
  function table() {
    const group = el("group").value,
      metric = el("metric").value,
      share = el("shared").checked;
    const selected = data.cases.slice(...groups[group]),
      active = el("method").value;
    const count = selected.flatMap((c) => c.users).filter((p) => p.goal).length;
    text("meter", el("metric").selectedOptions[0].textContent);
    el("rows").replaceChildren();
    for (const k of lanes) {
      let hits = 0,
        wrong = 0,
        value = 0;
      for (const c of selected) {
        let reads = [];
        for (const u of c.users) {
          const a = u.arms[k];
          hits += Number(a.grade === "hit");
          wrong += Number(["unavailable", "costly"].includes(a.grade));
          reads.push(...a.reads);
          value +=
            metric === "wire"
              ? a.private[0]
              : metric === "sql"
                ? a.private[1]
                : a[metric] || 0;
        }
        for (const phase of share ? new Set(reads) : reads)
          value +=
            metric === "wire"
              ? c[phase][0]
              : metric === "sql"
                ? c[phase][1]
                : metric === "public"
                  ? 1
                  : 0;
      }
      const row = el("rows").insertRow(),
        th = document.createElement("th");
      th.scope = "row";
      th.textContent = titles[k];
      row.append(th);
      if (k === active) row.className = "active";
      const hit = row.insertCell();
      hit.textContent = count ? hits + " / " + count : "—";
      const bar = document.createElement("div"),
        fill = document.createElement("span");
      bar.className = "bar";
      fill.className = "fill";
      fill.style.width = (count ? (100 * hits) / count : 0) + "%";
      bar.append(fill);
      hit.append(bar);
      row.insertCell().textContent = wrong;
      row.insertCell().textContent = fmt(value);
    }
    const v = data[share ? "shared" : "separate"];
    text(
      "cost",
      "전체 20회로 보면, 표시 직전에 변경을 반영한 비서가 보낸 개인 상품 코드는 " +
        v.amend.listed +
        "개, 전 후보를 보낸 비서는 " +
        v.last.listed +
        "개입니다. 공개 조회를 포함한 통신량은 각각 " +
        fmt(v.amend.wire) +
        "바이트와 " +
        fmt(v.last.wire) +
        "바이트입니다.",
    );
  }
  function finalTable() {
    const pairs = Number(el("agents").value) / 2,
      unit = el("unit").value;
    const titles = {
      plain: "기본 HTML",
      public: "공개 가격과 재고",
      lean: "공개 재고만",
      batch: "전 후보 위임",
      chunk: "네 개씩 나눠 요청",
    };
    const spend = (k, n) =>
      data.late[k][unit] * n + data.late[k]["common_" + unit];
    text("unitLabel", el("unit").selectedOptions[0].textContent);
    el("late").replaceChildren();
    for (const [k, row] of Object.entries(data.late)) {
      const tr = el("late").insertRow(),
        th = document.createElement("th");
      th.scope = "row";
      th.textContent = titles[k];
      tr.append(th);
      tr.insertCell().textContent =
        fmt(pairs * row.hit) + " / " + fmt(pairs * row.opportunities);
      tr.insertCell().textContent = fmt(pairs * row.listed);
      tr.insertCell().textContent = fmt(
        unit === "cpu" ? Math.round(spend(k, pairs) / 1000) : spend(k, pairs),
      );
    }
    const crossover = Array.from({ length: 64 }, (_, i) => i + 1).find(
      (n) => spend("lean", n) < spend("batch", n),
    );
    text(
      "cross",
      (pairs === 1
        ? "두 비서 실측과 인원별 추정"
        : "비서 " + fmt(2 * pairs) + "명으로 환산") +
        " · " +
        (crossover
          ? "비서 " +
            fmt(crossover * 2) +
            "명부터 공개 재고를 한 번 공유하는 쪽의 비용이 전 후보를 판매자에게 맡기는 쪽보다 낮아질 것으로 계산됩니다."
          : "비서 128명까지는 공개 재고를 공유해도 이 비용이 더 낮아지지 않습니다."),
    );
  }
  for (let i = 1; i <= 64; i++)
    el("agents").add(
      new Option(
        i * 2 + "명" + (i === 1 ? " · 실측" : " · 계산"),
        String(i * 2),
      ),
    );
  el("unit").onchange = finalTable;
  el("agents").onchange = finalTable;
  finalTable();
  const words = {
    check: "견적 요청",
    matched: "일치",
    no_sale: "정상가 확인",
    revoked: "철회",
    unmatched: "요청과 달라 무시",
    hold: "보류",
    wait: "대기",
    late: "마감",
    refresh: "갱신 필요",
  };
  function demo() {
    try {
      const value = shortlist.example(
        el("change").value,
        stock.num(el("cap").value),
        el("consent").checked,
        Number(el("wait").value),
      );
      const r = shortlist.replay(value);
      const msg = r.candidate
        ? r.candidate[1] + " · " + fmt(r.candidate[2]) + "원 대조 완료"
        : words[r.history.at(-1)];
      text(
        "status",
        msg + " · 개인 견적 요청 " + r.requests.length + "회 · 발송과 주문 0건",
      );
      text("sequence", r.history.map((x) => words[x]).join(" → "));
      text("payload", JSON.stringify(value));
      el("save").disabled = false;
    } catch {
      text("payload", "");
      text("sequence", "");
      text("status", "한도를 정수로 입력하세요.");
      el("save").disabled = true;
    }
  }
  for (const id of ["method", "scenario", "person"]) el(id).onchange = show;
  for (const id of ["metric", "group", "shared"]) el(id).onchange = table;
  for (const id of ["change", "consent", "cap", "wait"]) el(id).oninput = demo;
  el("save").onclick = () => {
    if (el("save").disabled) return;
    const href = URL.createObjectURL(
        new Blob([el("payload").textContent], { type: "application/json" }),
      ),
      anchor = document.createElement("a");
    anchor.href = href;
    anchor.download = "offerwatch-local.json";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(href), 2000);
  };
  show();
  demo();
})();
