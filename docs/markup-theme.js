(() => {
  "use strict";
  const data = window.OfferThemes;
  if (!data) return;
  const $ = (id) => document.getElementById(id);
  const trace = $("trace"),
    filter = $("event-filter"),
    themes = $("theme-filter");
  const key = (r) => [r.theme, r.run, r.name].join("|");
  const arm = {
    A: ["본문만", "Visible line"],
    B: ["JSON-LD 추가", "Add JSON-LD"],
    F: ["설명 태그 제거", "Remove wrapper"],
    D: ["별도 안내", "Separate notice"],
  };
  const tool = { markdown: "OpenClaw", hermes: "Hermes" };
  const scenarios = {
    "short-sale": ["상품가 · 짧은 설명", "Price · short text"],
    "long-sale": ["상품가 · 재시작 후", "Price · after restart"],
    "brief-sale": ["상품가 · 첫 관측만", "Price · first check only"],
    "long-postage": ["배송료 · 재시작 후", "Shipping · after restart"],
    "brief-postage": ["배송료 · 첫 관측만", "Shipping · first check only"],
    never: ["인하 없음", "No cut"],
    revoke: ["동의 철회", "Revoked"],
    expiry: ["마감 지연", "Expiry"],
    stale: ["D 갱신 누락", "Stale D"],
  };
  let en,
    records,
    method = "markdownB";
  const t = (ko, eng) => (en ? eng : ko);
  const money = (n) =>
    t(n.toLocaleString("en-US") + "원", "₩" + n.toLocaleString("en-US"));
  const node = (tag, text) => {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  };
  const total = (p) => p.unit + p.shipping;
  const hit = (p, id) => {
    const lane = p.lanes[id];
    return (
      !p.revoked &&
      total(p) <= data.limit &&
      lane.check &&
      lane.sent &&
      lane.shown &&
      p.received < data.end &&
      p.ack < data.end
    );
  };
  const wins = (r, id) => r.steps.slice(1).some((p) => hit(p, id));
  function cause(r) {
    const p = r.steps.slice(1).find((row) => total(row) <= data.limit);
    if (!p)
      return t(
        "끝까지 예산을 넘어 알릴 조건이 없었습니다.",
        "The total stayed over budget throughout.",
      );
    if (p.revoked)
      return t(
        "동의 철회 후에는 페이지를 읽거나 알림을 보내지 않았습니다.",
        "After withdrawal the agent stopped reading the page and sent no alert.",
      );
    const m = p.lanes[method];
    if (!m.check) {
      if (r.steps[1].lanes[method].check)
        return t(
          "첫 관측에서 가격을 읽지 못해 한 번뿐인 추가 확인을 썼습니다. 재시작 후 할인이 와도 다시 확인할 수 없었습니다.",
          "An unreadable price used the only extra cart check. None remained when the price fell after restart.",
        );
      return t(
        "별도 안내에 옛 배송료가 남아 예산을 넘는 것으로 읽었습니다. 장바구니를 확인하지 않아 할인을 놓쳤습니다.",
        "The separate notice still showed the old shipping rate. The apparent total was over budget, so the agent skipped the cart and missed the cut.",
      );
    }
    if (!m.sent)
      return t(
        "가격은 맞았지만 장바구니 확인이 끝날 때 이미 3초가 지나 발송을 보류했습니다.",
        "The cart confirmed the price after the 3-second window closed. The agent withheld the alert.",
      );
    if (p.received >= data.end)
      return t(
        "발송했지만 마감 후에 도착해 수신함이 표시를 막았습니다.",
        "The alert arrived after expiry. The inbox suppressed it.",
      );
    if (!hit(p, method))
      return t(
        "기한 안에 도착했지만 표시 응답이 늦어 성공으로 세지 않았습니다.",
        "The alert arrived in time, but the display confirmation was late.",
      );
    if (m.source !== "line")
      return t(
        "금액을 읽지 못했지만 바로 확인한 장바구니에 할인이 이미 반영돼 제때 알렸습니다.",
        "The amount was unclear, but the cut was already live when the agent checked the cart.",
      );
    return p === r.steps[2]
      ? t(
          "첫 관측에서 예산 초과를 읽어 확인 기회를 남겼습니다. 재시작 후 10만 원을 장바구니에서 확인하고 알렸습니다.",
          "Reading the over-budget total saved the check. After restart the cart confirmed ₩100,000 in time to alert.",
        )
      : t(
          "첫 관측에만 적용된 할인을 장바구니에서 확인하고 기한 안에 알렸습니다.",
          "The cart confirmed the brief cut at the first observation and the alert appeared in time.",
        );
  }
  function replay() {
    const r = records.find((x) => key(x) === trace.value);
    $("theme-steps").replaceChildren(
      ...r.steps.map((p, i) => {
        const li = document.createElement("li"),
          m = p.lanes[method];
        const read =
          m.source === "line"
            ? money(total(m))
            : p.revoked
              ? t("읽기 중단", "Stopped")
              : t("금액 미상", "Unknown");
        const title = [
          t("등록", "Signup"),
          t("첫 관측", "First check"),
          t("재시작 후", "After restart"),
        ][i];
        const status = hit(p, method)
          ? t("제때 표시", "Shown in time")
          : p.revoked
            ? t("철회", "Revoked")
            : m.sent
              ? t("기한 초과", "Late")
              : m.check
                ? t("카트 확인", "Cart checked")
                : t("확인 생략", "No cart check");
        li.classList.toggle("hit", hit(p, method));
        li.append(
          node("strong", title),
          node(
            "small",
            t("상품 ", "Item ") +
              money(p.unit) +
              t(" + 배송 ", " + shipping ") +
              money(p.shipping),
          ),
          node(
            "span",
            t("합계 ", "Total ") +
              money(total(p)) +
              " · " +
              (m.source === "line" ? t("판독 ", "Read ") : "") +
              read,
          ),
          node("b", status),
        );
        return li;
      }),
    );
    $("theme-why").textContent = cause(r);
    const p = r.steps[total(r.steps[1]) <= data.limit ? 1 : 2],
      m = p.lanes[method];
    const time = (n) => (n / 1e6).toFixed(6) + t("초", " s");
    const marks = [];
    if (!p.revoked) marks.push(t("읽기 완료 ", "Read ") + time(p.cartAt));
    if (m.check) marks.push(t("카트 완료 ", "Cart ") + time(p.cartDone));
    if (m.sent)
      marks.push(
        t("발송 ", "Sent ") + time(p.sent),
        t("수신 ", "Received ") + time(p.received),
      );
    if (m.shown)
      marks.push(t("표시 응답 ", "Display confirmed ") + time(p.ack));
    $("theme-clock").textContent = marks.length
      ? (p === r.steps[1]
          ? t("첫 관측", "First check")
          : t("재시작 후", "After restart")) +
        " · " +
        marks.join(" → ")
      : "";
  }
  function selectMethod(id) {
    method = id;
    const mode = id.slice(0, -1),
      letter = id.at(-1);
    for (const b of $("theme-grid").querySelectorAll("button"))
      b.setAttribute("aria-pressed", String(b.dataset.method === method));
    const diff = (a, b) =>
      records.filter((r) => wins(r, mode + a) && !wins(r, mode + b)).length;
    const gain = diff("F", "B"),
      loss = diff("B", "F");
    $("theme-contrast").textContent =
      tool[mode] +
      " · " +
      t(
        "같은 조건에서 F만 표시 " + gain + "건, B만 표시 " + loss + "건",
        "Matched watches · F only " + gain + " · B only " + loss,
      );
    $("theme-choice").textContent = [
      tool[mode],
      letter,
      t(...arm[letter]),
    ].join(" · ");
    const count = (i) => records.filter((r) => hit(r.steps[i], id)).length;
    $("theme-split").textContent = t(
      "첫 관측 " + count(1) + "건 · 재시작 후 " + count(2) + "건 표시",
      "Shown at first check " + count(1) + " · After restart " + count(2),
    );
    replay();
  }
  function refresh() {
    const subset = {
      all: data.primary,
      sale: ["long-sale", "brief-sale"],
      postage: ["long-postage", "brief-postage"],
    }[filter.value] || [filter.value];
    records = data.records.filter(
      (r) =>
        (themes.value === "all" || themes.value === r.theme) &&
        subset.includes(r.name),
    );
    const previous = trace.value || "ipsum|first|long-sale";
    trace.replaceChildren(
      ...records.map((r) => {
        const title = [
          themes.querySelector('option[value="' + r.theme + '"]').textContent,
          r.run === "first" ? t("1차", "Run 1") : t("2차", "Run 2"),
          t(...scenarios[r.name]),
        ].join(" · ");
        return new Option(title, key(r), false, key(r) === previous);
      }),
    );
    const body = $("theme-grid").tBodies[0];
    body.replaceChildren();
    for (const [letter, name] of Object.entries(arm)) {
      const row = body.insertRow(),
        th = node("th", t(...name));
      th.scope = "row";
      th.prepend(node("b", letter));
      row.append(th);
      for (const [mode, label] of Object.entries(tool)) {
        const id = mode + letter;
        const n = records.filter((r) => wins(r, id)).length;
        const b = node("button", n + "/" + records.length);
        b.type = "button";
        b.dataset.method = id;
        b.setAttribute(
          "aria-label",
          [label, letter, t(...name), b.textContent].join(" · "),
        );
        b.setAttribute("aria-controls", "theme-detail");
        const bar = document.createElement("progress");
        bar.max = records.length;
        bar.value = n;
        bar.setAttribute("aria-hidden", "true");
        b.append(bar);
        b.onclick = () => selectMethod(id);
        row.insertCell().append(b);
      }
    }
    $("theme-note").textContent = ["never", "expiry", "revoke"].includes(
      filter.value,
    )
      ? t(
          "이 대조 조건에서는 0건 표시가 올바른 결과입니다.",
          "Zero displays is the desired result in this control.",
        )
      : filter.value === "stale"
        ? t(
            "D만 할인 전 배송료를 유지했습니다. 이 대조는 할인 전체에서 제외합니다.",
            "Only D kept the old shipping rate. This control is excluded from the main comparison.",
          )
        : t(
            "표시 건수 / 감시 건수입니다. 숫자를 눌러 같은 기록에서 B와 F를 비교해 보세요.",
            "Displays / watches. Select a number to inspect its records.",
          );
    const bytes = (letter) =>
      records.reduce(
        (sum, record) =>
          sum +
          record.steps.reduce((count, p) => count + (p.bytes[letter] ?? 0), 0),
        0,
      );
    const ratio = Math.round(bytes("F") / bytes("D"));
    const raw = (id) => bytes(id).toLocaleString("en-US") + " B";
    $("theme-weight").textContent =
      t("도구별 원본 HTML 합계", "Raw HTML per tool") +
      " · F " +
      raw("F") +
      " / D " +
      raw("D") +
      t(
        ". 별도 안내는 약 1/" +
          ratio +
          " 크기입니다. 주소를 이미 알고 있어야 하며 최신 요금과 함께 갱신해야 합니다.",
        ". The separate notice is about 1/" +
          ratio +
          " the size. It requires a known URL and synchronized prices.",
      );
    selectMethod(method);
  }
  themes.onchange = filter.onchange = refresh;
  trace.onchange = replay;
  window.renderThemes = (english) => {
    en = english;
    $("themes").hidden = false;
    $("themeJump").hidden = false;
    refresh();
  };
})();
