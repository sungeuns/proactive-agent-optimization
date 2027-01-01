(() => {
  const el = (id) => document.getElementById(id),
    db = JSON.parse(el("records").textContent);
  const { cases, lanes } = db,
    titles = [
      "기본 HTML",
      "HTML + 기본 Offer",
      "Store API",
      "HTML + 보류 반영 문구",
      "Offer + 보류 반영 속성",
      "같은 속성 다시 조회",
      "싼 순서로 하나씩",
    ];
  const labels = [
    "가능한 상품 16개",
    "가능한 상품 12개",
    "가능한 상품 8개",
    "가능한 상품 4개",
    "모두 보류",
    "최저가 보류",
    "가능한 상품 교체",
    "보류 1건 해제",
    "모두 보류로 변경",
    "동의 철회",
  ];
  const groups = {
    single: [0, 16],
    mixed: [16, 21],
    race: [21, 26],
    all: [0, 26],
  };
  const fmt = (n) => n.toLocaleString("ko-KR"),
    text = (id, v) => {
      el(id).textContent = v;
    };
  const matches = (rows, key) =>
    rows.filter((r) => r.arms[key][0] === "hit").length;
  const first = cases.slice(0, 16);
  text("basic", matches(first, "html") + " / 16회");
  text("added", matches(first, "property") + " / 16회");
  lanes.forEach((m, i) => el("method").add(new Option(titles[i], m)));
  el("method").value = "refresh";
  function select() {
    const [i, j] = groups[el("group").value];
    el("scenario").replaceChildren();
    for (let k = i; k < j; k++)
      el("scenario").add(
        new Option(
          k +
            1 +
            "회 · " +
            (k < 16 ? cases[k].goal + "만 가능" : labels[k - 16]),
          String(k),
        ),
      );
    show();
  }
  function show() {
    const key = el("method").value,
      group = el("group").value,
      rows = cases.slice(...groups[group]),
      n = rows.filter((r) => r.goal).length;
    el("table").replaceChildren();
    lanes.forEach((m, i) => {
      const tr = el("table").insertRow(),
        th = document.createElement("th");
      th.scope = "row";
      th.textContent = titles[i];
      tr.append(th);
      if (key === m) tr.className = "active";
      tr.insertCell().textContent = matches(rows, m) + " / " + n;
      tr.insertCell().textContent =
        rows.reduce((s, r) => s + r.arms[m][2], 0) + "회";
    });
    text(
      "readout",
      {
        single:
          "한 번만 고르면 보류 여부를 아는 편이 유리합니다. 싼 순으로 확인하면 같은 16회를 맞히는 데 장바구니 확인이 136회 필요했습니다.",
        mixed:
          "가능한 상품이 늘자 기본 정보만으로도 4번 중 3번 성공했습니다. 모두 보류된 회차에는 16번 확인해도 담을 수 없었습니다.",
        race: "처음에 맞던 정보가 금방 바뀌었습니다. 상품을 다시 읽거나 싼 순서로 재시도하면 담을 수 있는 세 번을 모두 찾았습니다.",
        all: "기본 Offer만 추가했을 때는 차이가 없었습니다. 판매자가 보류 여부를 반영하면 같은 문구와 속성이 동률입니다. 마지막 갱신에도 비용이 듭니다.",
      }[group],
    );
    frontier();
    trace();
  }
  function frontier() {
    const b = db.cost.budgets[el("group").value][el("width").value];
    const [hit, calls] = b.limits[Number(el("budget").value) - 1];
    text(
      "frontier",
      "목록 " +
        fmt(b.count) +
        "개 중 담을 수 있는 기회는 " +
        fmt(b.opportunities) +
        "건입니다. 싼 순으로 " +
        fmt(calls) +
        "번 확인하면 " +
        fmt(hit) +
        "건을 찾습니다. 보류를 반영한 최신 표가 정확하다면 " +
        fmt(b.opportunities) +
        "번 확인해 모두 찾습니다.",
    );
  }
  for (const name of ["width", "budget"]) {
    for (let i = 1; i <= 16; i++)
      el(name).add(new Option(i + (name === "width" ? "개" : "회"), String(i)));
    el(name).onchange = frontier;
  }
  el("width").value = "1";
  el("budget").value = "1";
  for (const [key, label] of [
    ["walk", "기본 API와 순차 확인"],
    ["refresh", "보류 반영 HTML과 속성 두 번"],
    ["api_twice", "보류 반영 API 두 번"],
    ["api_cached", "변경이 있을 때만 두 번째 본문"],
  ]) {
    const row = db.cost.size[key],
      line = document.createElement("p");
    line.textContent = label + " · " + fmt(row.partial) + "바이트";
    el("cost").append(line);
  }
  function endpoint() {
    const key = el("endpoint").value;
    const a = db.extension.metrics[key],
      b = db.extension.metrics.brief;
    const cost =
      key === "extra_brief"
        ? " 선택한 기본 목록에 비해 " +
          fmt(a.wire - b.wire) +
          "바이트와 SQL " +
          fmt(a.sql - b.sql) +
          "회가 더 들었습니다."
        : key === "separate"
          ? " 같은 필드를 묶어서 요청하면 전송량이 약 12분의 1로 줄어듭니다."
          : key === "one"
            ? " 가격과 기한은 별도로 확인해야 합니다."
            : key === "brief" || key === "base"
              ? " 보류된 상태와 해제된 상태의 응답 본문이 같았습니다."
              : "";
    text(
      "endpointResult",
      "상품 조회 " +
        fmt(a.requests) +
        "회 · " +
        fmt(a.wire) +
        "바이트 · SQL " +
        fmt(a.sql) +
        "회." +
        cost,
    );
  }
  el("endpoint").onchange = endpoint;
  endpoint();
  function trace() {
    const c = cases[Number(el("scenario").value)],
      k = el("method").value,
      [state, ms, n] = c.arms[k],
      phase = el("phase").value;
    const asked = c.totals[k];
    const before = phase === "before",
      gap = !before && !c.consent;
    el("items").replaceChildren();
    for (let i = 0; i < 16; i++) {
      const sku = "WX-" + (101 + i),
        good = before ? c.before.includes(sku) : c.carts[i] === 201;
      const tile = document.createElement("div"),
        label = document.createElement("b");
      label.textContent = sku;
      tile.className =
        "tile " +
        (gap ? "none" : good ? "yes" : "") +
        (gap || sku !== c[phase].at(-1) ? "" : " best");
      tile.append(
        label,
        gap
          ? "미검산"
          : before
            ? good
              ? "가능"
              : "보류"
            : good
              ? "담김"
              : "거절",
      );
      el("items").append(tile);
    }
    const msg =
      state === "hit"
        ? c.goal +
          " · " +
          fmt(99000 - (Number(c.goal.slice(3)) - 101) * 100) +
          "원 · 화면 일치 " +
          fmt(ms) +
          "ms"
        : !c.consent
          ? "동의 철회로 확인 중단"
          : c.goal
            ? "놓친 후보 " + c.goal
            : "가능한 상품 없음";
    text("trace", titles[lanes.indexOf(k)] + "　/　" + msg);
    text(
      "path",
      "판단 시 마감까지 " +
        fmt(c.ends) +
        "ms · 장바구니 " +
        n +
        "회" +
        (n ? " · " + asked.join(" → ") : ""),
    );
  }
  function review() {
    const decision = el("decision");
    const say = (state, msg) => {
      decision.dataset.state = state;
      decision.textContent = msg;
    };
    text("payload", "");
    el("save").disabled = true;
    try {
      const doc = stock.publish(el("csv").value, "SEOUL", 100, 160);
      text("payload", JSON.stringify(doc));
      el("save").disabled = false;
      const r = stock.review(
        doc,
        "SEOUL",
        el("watch").value,
        100 + stock.num(el("age").value),
        stock.num(el("cap").value),
        el("allow").checked,
      );
      const msgs = {
        hold: "현재 조건에 맞는 후보가 없습니다.",
        late: "마감이 임박했거나 지났습니다.",
        refresh: "5초가 지났습니다. 새 가격표가 필요합니다.",
        revoked: "검토 동의를 해제했습니다.",
      };
      say(
        r.status,
        r.status === "check"
          ? r.sku +
              " · 배송 포함 " +
              fmt(r.total) +
              "원. 담기 직전에 가격과 재고를 다시 확인하세요."
          : msgs[r.status],
      );
    } catch {
      say("error", "입력을 확인하세요. 잘못된 값이 있어 검토를 멈췄습니다.");
    }
  }
  el("group").onchange = select;
  el("method").onchange = show;
  for (const id of ["phase", "scenario"]) el(id).onchange = trace;
  for (const id of ["csv", "watch", "cap", "age", "allow"])
    el(id).oninput = review;
  function demo(released) {
    el("csv").value = released
      ? db.csv.replace("2500,1,1", "2500,1,0")
      : db.csv;
    review();
  }
  el("reset").onclick = () => {
    el("watch").value = "TEA-100,TEA-200";
    el("cap").value = "12000";
    el("age").value = "2";
    demo(false);
  };
  el("release").onclick = () => demo(true);
  el("clear").onclick = () => {
    for (const id of ["watch", "cap", "age", "csv"]) el(id).value = "";
    el("allow").checked = false;
    review();
  };
  el("save").onclick = () => {
    if (el("save").disabled) return;
    const href = URL.createObjectURL(
      new Blob([el("payload").textContent], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = href;
    link.download = "one-guest.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(href), 2000);
  };
  select();
  demo(false);
})();
