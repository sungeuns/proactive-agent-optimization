// Synthetic, local scope exercise. No coupon codes, requests or notification delivery.
(() => {
  "use strict";
  const products = ["차", "컵", "접시", "수건", "비누"];
  const ids = ["A", "B", "C", "D", "E"];
  const lengths = { solo: 1, chain: 3, four: 4, all: 5, common: 5 };
  const issues = ["blocked", "expired", "unknown", "ok"];
  const overlap = (a, b) => a.filter((item) => b.includes(item));

  function replay(layout, fault, phase, item) {
    if (
      typeof layout !== "string" ||
      !Object.hasOwn(lengths, layout) ||
      !issues.includes(fault) ||
      !["new", "return"].includes(phase) ||
      !products.includes(item)
    )
      throw new RangeError("설정을 확인하세요.");
    // Each coupon has a distinct main product. The seller can add a shared target.
    const targets = products.map((p, i) => {
      if (layout === "common") return i ? [p, products[0]] : [p];
      return i + 1 < lengths[layout] ? [p, products[i + 1]] : [p];
    });
    const missing = fault === "unknown";
    const blocked = fault === "blocked";
    const expired = fault === "expired";
    if (missing) targets[0] = null;
    const live = expired ? ids.slice(1) : ids.slice();
    const withheld = new Set();
    if (missing) {
      for (const id of live) withheld.add(id);
    } else if (blocked) {
      const queue = [0];
      withheld.add(ids[0]);
      while (queue.length) {
        const i = queue.shift();
        targets.forEach((group, j) => {
          if (!withheld.has(ids[j]) && overlap(targets[i], group).length) {
            withheld.add(ids[j]);
            queue.push(j);
          }
        });
      }
    }
    // Compare only hypothetical outputs. No unsafe selection is ever used below.
    const whole = blocked || missing ? [] : live.slice();
    const single = missing ? [] : blocked ? live.slice(1) : live.slice();
    const islands = live.filter((id) => !withheld.has(id));
    const rows = ids.map((id, i) => {
      const status =
        i === 0 && fault !== "ok"
          ? { unknown: "대상 불명", expired: "만료", blocked: "조건 변경" }[
              fault
            ]
          : withheld.has(id)
            ? "보류"
            : "공개";
      let link = "";
      if (i > 0 && missing && i === 1) link = "?";
      else if (i > 0 && !(expired && i === 1))
        link = overlap(targets[i - 1], targets[i]).join(" · ");
      return { id, items: targets[i], status, link };
    });
    const visible = islands.filter((id) =>
      targets[ids.indexOf(id)].includes(item),
    );
    const ambiguous = blocked
      ? targets[0].filter(
          (p) =>
            single.filter((id) => targets[ids.indexOf(id)].includes(p))
              .length === 1,
        )
      : [];
    const partial = blocked && islands.length > 0;
    let verdict, reason;
    if (!islands.length) {
      verdict = "전체 보류";
      reason = missing
        ? "A의 대상을 읽을 수 없어 다른 쿠폰과의 관계를 확인할 수 없습니다."
        : "다섯 쿠폰이 상품을 통해 연결돼 있습니다. 조건이 확인될 때까지 기다립니다.";
    } else if (partial && phase === "new") {
      verdict = "신규 등록 보류";
      reason =
        "목록이 일부만 보입니다. 지금 빠진 쿠폰이 복구될 때 새 할인으로 오인할 수 있어 완전한 목록을 기다립니다.";
    } else if (visible.length > 1) {
      verdict = phase === "new" ? "신규 등록 보류" : "후보 선택 보류";
      reason =
        "적용 후보가 " +
        visible.join(" · ") +
        "로 겹칩니다. 이 실습에서는 쿠폰을 임의로 고르지 않습니다.";
    } else if (phase === "new") {
      verdict = "신규 등록 가능";
      reason = visible.length
        ? "현재 쿠폰 " +
          visible[0] +
          "가 적용된다는 기록을 남깁니다. 기존 할인을 새 할인으로 알리지 않습니다."
        : "완전한 목록에 해당 상품의 쿠폰이 없음을 등록 기준으로 남깁니다.";
    } else if (!visible.length) {
      verdict = partial ? "확인 보류" : "새 후보 없음";
      reason = partial
        ? "관심 상품이 보류 범위에 있습니다. 원래 등록 기록을 유지하고 나중에 다시 확인합니다."
        : "현재 적용할 쿠폰이 없습니다. 원래 등록 기록을 유지합니다.";
    } else {
      verdict = "장바구니 확인 후보";
      reason =
        "쿠폰 " +
        visible[0] +
        " 한 건을 찾았습니다. 알리기 전에 별도 비회원 장바구니에서 배송비 포함 총액과 남은 기한을 확인해야 합니다.";
    }
    let explanation;
    if (missing)
      explanation =
        "A가 어떤 상품과 겹치는지 확인할 수 없어 세 방식 모두 멈춥니다.";
    else if (expired)
      explanation =
        "A의 승인된 조건과 종료 시각이 그대로여서 A만 종료 처리합니다.";
    else if (!blocked)
      explanation =
        "모든 조건을 확인했습니다. 상품이 겹쳐도 공지 자체는 모두 공개합니다.";
    else if (withheld.size === 1)
      explanation = "A에만 문제가 있고 다른 쿠폰과 공유하는 상품이 없습니다.";
    else if (layout === "common")
      explanation =
        "다섯 쿠폰 모두 차에 적용됩니다. A의 조건이 바뀌면 전부 보류합니다.";
    else
      explanation =
        "A부터 " +
        ids[withheld.size - 1] +
        "까지 상품을 공유합니다. A와 직접 겹치지 않아도 그 사이에 다른 쿠폰이 있으면 함께 보류합니다.";
    return {
      rows,
      whole,
      single,
      islands,
      ambiguous,
      partial,
      visible,
      verdict,
      reason,
      explanation,
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { replay, products };
    return;
  }
  const get = (id) => document.getElementById(id);
  const node = (tag, name, text) => {
    const el = document.createElement(tag);
    el.className = name;
    el.textContent = text;
    return el;
  };
  function draw() {
    const layout = get("layout").value,
      fault = get("fault").value;
    const phase = get("phase").value,
      item = get("item").value;
    const state = replay(layout, fault, phase, item);
    const graph = get("graph");
    graph.replaceChildren();
    for (const row of state.rows) {
      const ticket = node("li", "ticket", "");
      ticket.dataset.state = row.status;
      if (row.id !== "A") {
        const label = row.link === "?" ? "미확인" : row.link;
        const edge = node("div", "edge", "");
        edge.dataset.link = row.link ? "yes" : "no";
        if (label) {
          const bridge = node("span", "", label);
          bridge.prepend(
            node(
              "span",
              "sr",
              row.link === "?"
                ? "앞 쿠폰과 연결 여부 "
                : "앞 쿠폰과 함께 적용되는 상품 ",
            ),
          );
          edge.append(bridge);
        } else edge.append(node("span", "sr", "앞 쿠폰과 현재 연결 없음"));
        ticket.append(edge);
      }
      const face = node("div", "face", "");
      const lines = node("div", "products", "");
      if (!row.items) lines.textContent = "알 수 없음";
      else
        for (const p of row.items) {
          const label = node(p === item ? "mark" : "span", "", p);
          if (p === item) label.append(node("span", "sr", " 관심 상품"));
          lines.append(label);
        }
      face.append(
        node("b", "code", "쿠폰 " + row.id),
        lines,
        node("span", "status", row.status),
      );
      ticket.append(face);
      graph.append(ticket);
    }
    get("explanation").textContent = state.explanation;
    for (const method of ["whole", "single", "islands"]) {
      get(method).textContent = state[method].length + "건";
      get(method + "List").textContent =
        state[method].join(" · ") || "공개 없음";
    }
    get("risk").textContent = state.ambiguous.length
      ? "A만 숨기면 " +
        state.ambiguous.join(" · ") +
        "에 적용될 쿠폰이 하나뿐인 것처럼 보입니다."
      : fault === "blocked" && layout === "common"
        ? "A를 숨겨도 차에 적용되는 쿠폰은 여전히 여러 개입니다."
        : fault === "unknown"
          ? "대상 정보가 없어 비교를 멈춥니다."
          : "이 조건에서는 한 건으로 오인할 상품이 없습니다.";
    get("focus").textContent =
      item + " · " + (phase === "new" ? "신규 등록" : "기존 등록");
    get("decision").textContent = state.verdict;
    get("reason").textContent = state.reason;
    get("assumption").textContent =
      phase === "return"
        ? "처음 등록할 때 이 상품의 쿠폰은 없었고, 사용자가 부분 목록 확인에 동의했다고 가정합니다."
        : "지금 처음 관심 상품을 등록합니다. 전체 목록을 확인해야 나중에 새 할인을 구별할 수 있습니다.";
  }
  get("controls").addEventListener("change", draw);
  get("reset").addEventListener("click", () => {
    for (const id of ["layout", "fault", "phase", "item"])
      get(id).selectedIndex = 0;
    draw();
  });
  draw();
})();
