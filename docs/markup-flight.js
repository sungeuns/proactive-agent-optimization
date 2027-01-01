(() => {
  "use strict";
  const { runs, primary, end } = window.OfferFlight;
  const el = (id) => document.getElementById("flight-" + id);
  const button = document.getElementById("language");
  const labels = Array.from(document.querySelectorAll("[data-en]"), (node) => [
    node,
    node.textContent.trim(),
    node.dataset.en,
  ]);
  let en = new URLSearchParams(location.search).get("lang") === "en";
  let selected = "join";
  const t = (ko, english) => (en ? english : ko);
  const money = (n) => {
    const v = n.toLocaleString("en-US");
    return t(v + "원", "₩" + v);
  };
  const ms = (us) => (us === null ? "—" : us / 1000 + " ms");
  const fraction = (row) => row.hits + "/" + row.eligible;
  const node = (tag, text) => {
    const n = document.createElement(tag);
    n.textContent = text;
    return n;
  };
  const cases = {
    postage: [
      "배송료 인하",
      "Shipping cut",
      "상품가는 그대로이고 배송료만 4,000원에서 2,500원으로 내렸습니다.",
      "Shipping fell from ₩4,000 to ₩2,500. The item price stayed the same.",
    ],
    price: [
      "상품가 인하",
      "Price cut",
      "배송료는 그대로이고 상품가만 97,500원에서 96,000원으로 내렸습니다.",
      "The item price fell from ₩97,500 to ₩96,000. Shipping stayed the same.",
    ],
    missed: [
      "배송료 변경 표시 누락",
      "Missing shipping update",
      "배송료가 1,500원 내렸지만 매장은 가격표의 변경 표시를 그대로 뒀습니다.",
      "Shipping fell by ₩1,500 but the store left the price change marker untouched.",
    ],
    stable: [
      "같은 할인가 유지",
      "Steady sale",
      "이미 할인 중입니다. 뒤에 온 비서들이 이번에 처음으로 합계를 확인합니다.",
      "The discount was already active. The later agents checked the total for the first time.",
    ],
    ended: [
      "할인 종료",
      "Sale ended",
      "배송료가 원래대로 올라 할인이 끝난 뒤에 비서들이 확인했습니다.",
      "Agents checked after the shipping discount ended.",
    ],
    clear: [
      "요청이 겹치지 않음",
      "No overlap",
      "첫 응답을 모두 보낸 다음 배송료를 내렸습니다.",
      "The first reply finished before shipping fell.",
    ],
    withdraw: [
      "동의 철회",
      "Consent withdrawn",
      "금액 조건에 맞는 세 명이 요청 직후, 가격표가 도착하기 전에 동의를 철회했습니다.",
      "All three qualifying watches withdrew consent after requesting a price and before receiving it.",
    ],
    rush: [
      "모두 예산 충족",
      "All qualify",
      "배송료를 내리자 24개 감시가 모두 예산 안에 들어왔습니다.",
      "All 24 watches could afford the total after the shipping cut.",
    ],
    late: [
      "기한이 지난 뒤 수신",
      "Late receipt",
      "배송료를 내리고 알림이 도착하는 시각을 의도적으로 마감 뒤로 늦췄습니다.",
      "Shipping fell. We deliberately delayed inbox receipt until after expiry.",
    ],
    never: [
      "할인 없음",
      "No sale",
      "상품가와 배송료 모두 처음부터 끝까지 그대로였습니다. 모든 예산을 초과합니다.",
      "Neither the item price nor shipping changed. The total stayed above every budget.",
    ],
  };
  const methods = {
    solo: ["개별 조회", "Separate reads"],
    join: ["이전 요청에 합류", "Join pending"],
    version: ["변경 표시 확인", "Check marker"],
    batch: ["조회 전 묶기", "Group before read"],
  };
  const ids = Object.keys(methods);
  const title = (id) => t(...methods[id]);
  const active = () => runs[el("run").value][el("case").value];

  function score() {
    const rows = Object.values(runs).flatMap((run) =>
      primary.map((name) => run[name]),
    );
    el("score").replaceChildren(
      ...ids.map((id) => {
        const sum = (key) => rows.reduce((n, row) => n + row[id][key], 0);
        const tr = document.createElement("tr");
        tr.dataset.method = id;
        const label = node("th", title(id));
        label.scope = "row";
        tr.append(
          label,
          node("td", sum("reads")),
          node("td", sum("carts")),
          node("td", sum("hits") + "/" + sum("eligible")),
        );
        return tr;
      }),
    );
  }

  function explain(row) {
    if (selected === "solo")
      return t(
        "뒤에 온 비서마다 매장에서 금액을 따로 읽었습니다.",
        "The store read the price separately for each new agent.",
      );
    if (selected === "batch")
      return t(
        "첫 조회가 시작된 뒤 도착한 요청만 따로 모아 새 가격표를 한 번 읽었습니다.",
        "Only requests waiting before the next store read shared that new quote.",
      );
    if (!row.overlap)
      return t(
        "합류할 요청이 없어 뒤에 온 비서들이 새 조회 한 번을 공유했습니다.",
        "No request was pending. The new agents shared one fresh read.",
      );
    if (selected === "join")
      return t(
        "비서들이 아직 끝나지 않은 첫 요청에 합류해 같은 응답을 받았습니다.",
        "The agents joined the pending request and received its reply.",
      );
    return row.changed
      ? t(
          "매장의 변경 표시가 달라 비서들이 새 가격표를 함께 읽었습니다.",
          "The store marker changed. The agents shared a fresh read.",
        )
      : t(
          "변경 표시가 같아 비서들이 첫 응답을 함께 썼습니다.",
          "The marker stayed the same. The agents shared the first reply.",
        );
  }
  function outcome(row) {
    if (el("case").value === "withdraw")
      return t(
        "철회한 감시에서는 카트를 열거나 알리지 않았습니다.",
        "Revoked watches stopped before cart checks and alerts.",
      );
    if (row.seen > row.actual)
      return t(
        "예전 합계가 너무 높아 카트를 확인하지 못하고 할인을 놓쳤습니다.",
        "The old total looked too high. Agents skipped the cart check and missed the discount.",
      );
    if (row.seen < row.actual)
      return t(
        "카트를 따로 확인해 이미 끝난 할인을 알리지 않았습니다.",
        "Separate cart checks prevented an alert for an expired discount.",
      );
    if (!row.eligible)
      return t("예산에 맞는 감시가 없었습니다.", "No watch was within budget.");
    if (row.done >= end)
      return t(
        "카트 확인을 모두 마쳤을 때는 이미 기한이 지나 알림을 보내지 않았습니다.",
        "The deadline passed before the cart checks finished. No alerts were sent.",
      );
    if (row.receipt !== null && row.receipt >= end)
      return t(
        "카트는 제때 확인했지만 알림이 기한 뒤 도착해 표시하지 않았습니다.",
        "The carts were checked in time. The inbox received the alerts too late to display them.",
      );
    if (row.hits < row.eligible)
      return t(
        "금액은 맞았지만 기한 안에 모든 알림의 표시를 확인하지 못했습니다.",
        "The price was correct. Some or all alerts missed the screen deadline.",
      );
    return t(
      "조건에 맞는 " + row.hits + "건 모두 제때 화면에 표시했습니다.",
      "All " + row.hits + " eligible alerts appeared in time.",
    );
  }
  function story() {
    const row = active()[selected];
    for (const part of ["old", "actual", "seen"])
      el(part).textContent = money(row[part]);
    el("hold").textContent = row.overlap
      ? t(
          "첫 응답이 아직 도착하지 않았습니다.",
          "The first reply was still pending.",
        )
      : t("첫 응답을 이미 보냈습니다.", "The first reply had finished.");
    el("marker").textContent = row.changed
      ? t("매장이 변경 표시를 갱신했습니다.", "The store updated its marker.")
      : t("변경 표시가 그대로입니다.", "The marker stayed the same.");
    const match = row.actual === row.seen;
    el("agreement").parentElement.className = match ? "match" : "changed";
    el("agreement").textContent = match
      ? t("현재 카트와 일치합니다.", "Matches the current cart.")
      : t("현재 카트와 다릅니다.", "Differs from the current cart.");
    el("reason").textContent = explain(row) + " " + outcome(row);
    for (const b of el("methods").children) {
      b.setAttribute("aria-pressed", String(b.dataset.method === selected));
    }
    for (const item of el("results").children) {
      item.setAttribute(
        "aria-current",
        String(item.dataset.method === selected),
      );
    }
  }

  function clock({ ready, carts, done, receipt, ack }, max) {
    const box = node("div", "");
    box.className = "timing";
    const p = node("p", "");
    p.append(
      node("span", t("금액 ", "Quotes ") + ms(ready)),
      node("span", t("표시 ", "Screen ") + ms(ack)),
    );
    const plot = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    plot.setAttribute("aria-hidden", "true");
    const percent = (us) => (100 * us) / max + "%";
    function rect(x, y, width, height, fill) {
      const r = document.createElementNS(plot.namespaceURI, "rect");
      for (const [k, v] of Object.entries({ x, y, width, height, fill }))
        r.setAttribute(k, v);
      plot.append(r);
    }
    for (const [value, y, color] of [
      [ready, 4, "#244cde"],
      [ack, 16, "#218762"],
    ]) {
      rect(0, y, "100%", 8, "#e6eaf3");
      if (value !== null) rect(0, y, percent(value), 8, color);
    }
    rect(percent(end), 0, 2, 28, "#192b50");
    box.append(p, plot);
    if (carts) {
      const log = node(
        "small",
        t("카트 판정 ", "Cart decision ") +
          ms(done) +
          t(" · 수신 ", " · Inbox ") +
          ms(receipt),
      );
      if (done >= end || (receipt !== null && receipt >= end))
        log.className = "overdue";
      box.append(log);
    }
    return box;
  }

  function groups() {
    const rows = [...window.OfferFlight.rush].sort((a, b) => a.size - b.size);
    el("groups").replaceChildren(
      ...rows.map((row) => {
        const tr = document.createElement("tr");
        tr.dataset.size = row.size;
        const label = node("th", row.size + t("건", " carts"));
        label.scope = "row";
        const td = node("td", "");
        const bar = document.createElement("progress");
        bar.max = row.eligible;
        bar.value = row.hits;
        bar.setAttribute("aria-hidden", "true");
        const meter = node("div", "");
        meter.append(bar, node("b", fraction(row)));
        td.append(meter);
        tr.append(label, td, node("td", ms(row.first)));
        return tr;
      }),
    );
    const [small, , large] = rows;
    el("rush-result").textContent = t(
      "카트 24개가 모두 끝날 때까지 기다리면 " +
        large.hits +
        "건, 4개씩 확인해 알리면 " +
        small.hits +
        "건이 제때 화면에 떴습니다.",
      "Waiting for all 24 carts yielded " +
        large.hits +
        " on-time alerts. Showing alerts every four checks yielded " +
        small.hits +
        ".",
    );
  }

  function render() {
    const name = el("case").value;
    const rows = active();
    el("jump").hidden = name !== "rush";
    el("event").textContent = t(...cases[name].slice(2));
    el("budgets").textContent =
      name === "rush"
        ? t(
            "24명 모두 배송비 포함 10만 원까지로 정했습니다.",
            "All 24 watches allowed up to ₩100,000 delivered.",
          )
        : t(
            "배송비 포함 10만 원 한도 3명, 99,999원 한도 21명입니다.",
            "Three budgets allow ₩100,000 delivered. The other 21 allow ₩99,999.",
          );
    const max =
      Math.max(
        end,
        ...Object.values(rows).flatMap((r) => [r.ready, r.ack ?? 0]),
      ) * 1.04;
    el("results").replaceChildren(
      ...ids.map((id) => {
        const row = rows[id];
        const article = node("article", "");
        article.dataset.method = id;
        article.className = "result";
        const metrics = node("dl", "");
        metrics.className = "metrics";
        for (const [label, value] of [
          [t("원본 조회", "Reads"), row.reads],
          [t("개별 카트", "Carts"), row.carts],
          [
            t("기한 내 알림", "On time"),
            row.eligible ? fraction(row) : t("대상 없음", "None due"),
          ],
        ]) {
          const item = node("div", "");
          item.append(node("dt", label), node("dd", value));
          metrics.append(item);
        }
        article.append(node("h3", title(id)), metrics, clock(row, max));
        return article;
      }),
    );
    story();
  }

  function language() {
    const lang = t("ko", "en");
    document.documentElement.lang = lang;
    document.title =
      t("동시 조회와 할인 알림", "Concurrent reads and discount alerts") +
      " — OfferWatch";
    button.lang = t("en", "ko");
    button.textContent = t("EN", "한국어");
    button.setAttribute("aria-label", t("English", "한국어"));
    for (const [element, ko, english] of labels)
      element.textContent = t(ko, english);
    for (const [id, path, hash] of [
      ["home", "index.html", ""],
      ["back", "markup-origin.ko.html", ""],
      ["origin-study", "markup-origin.ko.html", ""],
      ["seller", "markup-channel.ko.html", "#check"],
    ])
      document.getElementById(id).href = "./" + path + "?lang=" + lang + hash;
    const chosen = el("case").value || "missed";
    el("case").replaceChildren(
      ...Object.entries(cases).map(([name, words]) => {
        const prefix = primary.includes(name) ? "" : t("대조 · ", "Control · ");
        return new Option(prefix + t(...words), name, false, name === chosen);
      }),
    );
    el("methods").replaceChildren(
      ...ids.map((id) => {
        const b = node("button", title(id));
        b.type = "button";
        b.dataset.method = id;
        b.setAttribute("aria-controls", "flight-story");
        b.onclick = () => {
          selected = id;
          story();
        };
        return b;
      }),
    );
    score();
    groups();
    render();
    document.dispatchEvent(new Event("flight-language"));
  }
  button.onclick = () => {
    en = !en;
    language();
  };
  el("case").onchange = el("run").onchange = render;
  language();
})();
