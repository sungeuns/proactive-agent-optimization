"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const evidence = JSON.parse($("evidence").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const text = (id, value) => {
    $(id).textContent = value;
  };
  const rounds = (n) => fmt(n) + "회";
  const sample = evidence.sample;
  const methods = {
    full: "전수 확인",
    none: "버전 없이 선별",
    sku: "상품별 재사용",
    shared: "상품 간 공유",
  };
  let result, input, prices, published;
  function clear(message) {
    result = input = prices = published = null;
    $("valid").hidden = true;
    $("labInfo").hidden = true;
    $("save").disabled = true;
    $("issue").hidden = !message;
    $("sku").replaceChildren();
    $("stats").replaceChildren();
    $("plot").replaceChildren();
    text("context", "단품 견적 비교");
    for (const id of [
      "match",
      "step",
      "sent",
      "gross",
      "cap",
      "unit",
      "charge",
      "token",
      "why",
    ])
      text(id, "");
    text("issue", message);
    text("editStatus", "");
  }
  function mark(tag, attrs, label) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attrs))
      e.setAttribute(name, value);
    if (label !== undefined) e.textContent = label;
    $("plot").append(e);
  }
  function plot() {
    if (!result) return;
    const cap = input.caps[$("sku").selectedIndex][1];
    const current = Number($("tick").value) - 1;
    const w = Math.max(190, $("plot").clientWidth),
      h = 196;
    const count = Math.min(
      prices.length,
      Math.max(3, Math.min(12, Math.floor(w / 51))),
    );
    const start = Math.max(
      0,
      Math.min(current - Math.floor(count / 2), prices.length - count),
    );
    const view = prices.slice(start, start + count);
    const lo = Math.min(...view, cap),
      hi = Math.max(...view, cap);
    const x = (i) =>
      count === 1 ? w / 2 : 23 + ((i - start) * (w - 46)) / (count - 1);
    const y = (p) => (lo === hi ? 88 : 25 + ((hi - p) * 121) / (hi - lo));
    const points = view.map((p, i) => x(i + start) + "," + y(p)).join(" ");
    $("plot").setAttribute("viewBox", [0, 0, w, h].join(" "));
    $("plot").replaceChildren();
    mark("rect", {
      x: x(current) - 16,
      y: 4,
      width: 32,
      height: 190,
      rx: 10,
      fill: "#e3f3e9",
    });
    for (const level of [25, 85, 146])
      mark("line", { x1: 0, x2: w, y1: level, y2: level, stroke: "#dfe9e6" });
    mark("line", {
      x1: 0,
      x2: w,
      y1: y(cap),
      y2: y(cap),
      stroke: "#c55b26",
      "stroke-width": 1.8,
      "stroke-dasharray": "5 4",
    });
    mark("polyline", {
      points,
      fill: "none",
      stroke: "#46716b",
      "stroke-width": 2.2,
      "stroke-linejoin": "round",
    });
    view.forEach((price, j) => {
      const i = start + j,
        sent = published.has(i + 1);
      if (current === i)
        mark("circle", {
          cx: x(i),
          cy: y(price),
          r: 11,
          stroke: "#16634d",
          "stroke-width": 1.6,
          fill: "#ecfaf0",
        });
      mark("circle", {
        cx: x(i),
        cy: y(price),
        r: 5.5,
        stroke: sent ? "#0b7055" : "#567373",
        "stroke-width": 2,
        fill: sent ? "#0b7055" : "white",
      });
      mark(
        "text",
        {
          x: x(i),
          y: 181,
          "text-anchor": "middle",
          "font-size": prices.length > 9999 ? 10 : 12,
          "font-weight": current === i ? 800 : 500,
          fill: current === i ? "#083f35" : "#49615f",
        },
        i + 1,
      );
    });
    $("plot").setAttribute(
      "aria-label",
      view
        .map(
          (p, i) =>
            start +
            i +
            1 +
            "회차 " +
            fmt(p) +
            (published.has(start + i + 1) ? " 공지" : " 미발행"),
        )
        .join(", "),
    );
  }
  function move(value) {
    if (!result) return;
    $("tick").value = value;
    const t = Number($("tick").value),
      index = $("sku").selectedIndex;
    const cap = input.caps[index][1],
      row = input.ticks[t - 1][index];
    const gross = prices[t - 1],
      sent = published.has(t);
    $("prev").disabled = t === 1;
    $("next").disabled = t === prices.length;
    text("step", fmt(t) + " / " + fmt(prices.length) + "회차");
    text("sent", sent ? "공지" : "미발행");
    $("sent").classList.toggle("sent", sent);
    text("gross", fmt(gross));
    text("cap", fmt(cap));
    text("unit", fmt(row[1]));
    text("charge", "+" + fmt(row[5]));
    text("token", row[4] ?? "없음");
    text(
      "why",
      gross > cap
        ? "공개 상한보다 " + fmt(gross - cap) + " 높습니다."
        : sent
          ? "상한 안에 들고 이 총액 이하의 이전 관측이 두 번 미만입니다."
          : "같거나 더 낮은 총액이 앞서 두 번 이상 있었습니다.",
    );
    plot();
  }
  function select() {
    if (!result) return;
    const index = $("sku").selectedIndex;
    prices = input.ticks.map((rows) => rows[index][1] + rows[index][5]);
    published = new Set(
      result.full.posts
        .filter((row) => row[1] === input.caps[index][0])
        .map((row) => row[0]),
    );
    $("tick").max = prices.length;
    $("tick").disabled = prices.length === 1;
    move(published.values().next().value ?? 1);
  }
  function locate(value) {
    if (!Array.isArray(value?.ticks)) return "";
    const fees = new Map();
    for (const [i, tick] of value.ticks.entries()) {
      if (!Array.isArray(tick)) return "";
      for (const [j, row] of tick.entries()) {
        if (!Array.isArray(row) || row.length !== 6) return "";
        const [, , low, high, token, current] = row;
        const where = i + 1 + "회차 " + (j + 1) + "번째 상품";
        if (![low, high, current].every(Number.isSafeInteger)) return "";
        if (current < low || current > high)
          return where + "의 실비가 하한과 상한을 벗어났습니다. ";
        if (typeof token !== "string") continue;
        const first = fees.get(token);
        if (first && first.current !== current)
          return where + "의 실비가 " + first.where + "과 다릅니다. ";
        if (!first) fees.set(token, { current, where });
      }
    }
    return "";
  }
  function apply() {
    clear("");
    try {
      input = window.Sieve.parse($("raw").value);
      result = window.Sieve.audit(input);
    } catch (error) {
      const location = locate(input);
      clear(
        "검증을 중단했습니다. " +
          location +
          (error instanceof SyntaxError
            ? "JSON 형식과 괄호를 확인하세요."
            : "상품 순서와 금액 범위를 확인하세요. 같은 요금 버전의 실비가 달라졌다면 버전을 나누거나 null로 바꾸세요."),
      );
      text("editStatus", "검증 실패");
      return;
    }
    text(
      "context",
      "상품 " +
        fmt(input.caps.length) +
        "개 · " +
        fmt(input.ticks.length) +
        "회차",
    );
    for (const [key, name] of Object.entries(methods)) {
      const stat = document.createElement("div"),
        label = document.createElement("small"),
        number = document.createElement("strong"),
        badge = document.createElement("span");
      label.textContent = name;
      number.id = "count-" + key;
      number.textContent = rounds(result[key].carts);
      badge.textContent =
        key === "full"
          ? "기준"
          : rounds(result.full.carts - result[key].carts) + " 절감";
      stat.append(label, number, badge);
      $("stats").append(stat);
    }
    text(
      "match",
      result.full.posts.length
        ? "✓　네 방식 모두 공지 " +
            fmt(result.full.posts.length) +
            "건의 상품·시점·총액이 일치합니다."
        : "✓　네 방식 모두 공지가 없습니다.",
    );
    const options = document.createDocumentFragment();
    for (const [sku] of input.caps) options.append(new Option(sku, sku));
    $("sku").append(options);
    $("save").disabled = false;
    $("valid").hidden = false;
    text("editStatus", "검증 완료");
    select();
  }
  function history() {
    const row = evidence.history[$("month").value],
      n = row.catalog;
    const carts = row.carts[$("method").value];
    const extra = n[$("extra").value] ?? 0;
    const total = row.base + 3 * carts + extra,
      poll = row[$("baseline").value];
    text("ratio", (poll / total).toFixed(2) + "배");
    text("total", rounds(total));
    text("poll", rounds(poll));
    $("pollBar").style.width = (100 * poll) / Math.max(total, poll) + "%";
    $("totalBar").style.width = (100 * total) / Math.max(total, poll) + "%";
    const left = Math.floor(poll / 10) - total;
    text(
      "gate",
      "10배 목표까지 " +
        (left >= 0 ? rounds(left) + " 여유" : rounds(-left) + " 초과"),
    );
    $("gate").classList.toggle("over", left < 0);
    text(
      "bill",
      "등록·공지·개인 확인 " +
        rounds(row.base) +
        " + 매장 견적 " +
        fmt(carts) +
        "건 × 3회 + 기준가 수집 " +
        rounds(extra),
    );
    text(
      "missing",
      "유효한 가격 " +
        fmt(n.valid) +
        "건에서 공지 " +
        fmt(n.posts_five) +
        "건을 보존했습니다. 관측이 없던 " +
        fmt(n.missing) +
        "칸과 단가가 충돌한 " +
        fmt(n.conflict) +
        "칸에서 놓친 할인은 알 수 없습니다.",
    );
  }
  $("raw").oninput = () => {
    clear("");
    text("editStatus", "변경 후 다시 검증하세요.");
  };
  ["A", "B"].forEach((name, i) => {
    $("store" + name).onclick = () => {
      $("raw").value = JSON.stringify(evidence.stores[i]);
      apply();
      if (!result) return;
      text(
        "labInfo",
        "격리된 WooCommerce 매장 " +
          name +
          "에서 시험 상품 48개의 단품 견적을 16회 확인했습니다. 두 매장은 배송 등급과 요금 적용 순서가 반대입니다. 아래 횟수는 판매자 카트만 셉니다.",
      );
      $("labInfo").hidden = false;
    };
  });
  $("restore").onclick = () => {
    $("raw").value = sample;
    apply();
  };
  $("stale").onclick = () => {
    const invalid = JSON.parse(sample);
    invalid.ticks[1][0][5] = 300;
    $("raw").value = JSON.stringify(invalid);
    apply();
  };
  $("apply").onclick = apply;
  $("sku").onchange = select;
  $("tick").oninput = (e) => move(e.target.value);
  $("prev").onclick = () => move(Number($("tick").value) - 1);
  $("next").onclick = () => move(Number($("tick").value) + 1);
  $("save").onclick = () => {
    if (!result) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(result)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "sieve-audit.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  for (const id of ["month", "method", "baseline", "extra"])
    $(id).onchange = history;
  window.addEventListener("resize", plot);
  $("restore").click();
  history();
})();
