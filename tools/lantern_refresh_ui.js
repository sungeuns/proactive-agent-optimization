"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const set = (id, value) => {
    el(id).textContent = value;
  };
  const { trials, scores, texts, queue, queueScores, reasons, check, focus } =
    JSON.parse(el("data").textContent);
  const names = {
    scheduled: "희망 시각에만",
    prior: "첫 JSON 유지",
    rule: "한국어 규칙",
    model: "Qwen3 1.7B",
    template: "문구 대조표",
    structured: "JSON 재확인",
    revisit: "JSON 추가 관측",
  };
  const events = {
    short: [
      "한 번 남고 곧 만료",
      "한 번 남은 상태가 유지되지만 희망 시각 전에 쿠폰이 끝납니다.",
    ],
    release: [
      "결제 점유 해제",
      "두 번 중 한 번을 다른 결제가 잡고 있다가 놓았습니다. 한 번만 남았다는 이유로 일찍 알릴 수 없게 됐습니다.",
    ],
    fall: [
      "뒤늦게 한 번 남음",
      "다른 결제가 한 번을 잡아 한 번만 남았습니다. 희망 시각에는 쿠폰이 이미 끝납니다.",
    ],
    steady: [
      "여러 번 남고 유지",
      "여러 번 남은 상태가 계속됩니다. 희망 시각에 알릴 수 있습니다.",
    ],
    spent: [
      "카트 확인 중 소진",
      "마지막 한 번도 소진됐습니다. 먼저 카트에서 할인을 확인했더라도 알리지 않아야 합니다.",
    ],
    hidden: [
      "남은 횟수 비공개",
      "몇 번 남았는지 알 수 없습니다. 희망 시각에는 총액과 쿠폰을 확인하면 됩니다.",
    ],
  };
  const state = {
    one: "한 번 남음",
    many: "여러 번 남음",
    unknown: "알 수 없음",
    empty: "소진",
  };
  const rows = new Map();
  for (const [k, [label]] of Object.entries(events))
    el("event").add(new Option(label, k));
  for (const [k, label] of Object.entries(names)) {
    el("mode").add(new Option(label, k));
    const row = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = label;
    row.append(th);
    const s = scores[k];
    for (const n of [s.hit + "/20", s.wrong, s.carts]) {
      const td = document.createElement("td");
      td.textContent = n;
      row.append(td);
    }
    row.dataset.mode = k;
    el("scores").append(row);
    rows.set(k, row);
  }
  function result(t, k) {
    const i = t.slots.findIndex((s) => s.shown[k]);
    if (i < 0)
      return [
        t.permitted.some(Boolean) ? "표시 기회를 놓침" : "표시 기회 없음",
        "화면에 알림이 뜨지 않았습니다.",
        t.permitted.some(Boolean) ? "" : "neutral",
      ];
    const s = t.slots[i];
    const timing = i === 0 ? "조기 표시" : "희망 시각에 표시";
    const success = t.permitted[i] && s.visible[k] >= 500;
    return [
      !t.permitted[i] ? "잘못 앞당김" : success ? timing : "표시 시간 부족",
      s.shown[k][1].toLocaleString("ko-KR") +
        "원 · 연속 " +
        s.visible[k] +
        "ms",
      success ? "good" : "",
    ];
  }
  function render() {
    const mode = el("mode").value;
    const t = trials.find(
      (row) =>
        row.event === el("event").value &&
        row.style === Number(el("style").value),
    );
    for (const [k, row] of rows) row.classList.toggle("chosen", k === mode);
    const [early, late] = t.slots;
    const { before, after } = early;
    set("change", events[t.event][1]);
    const source = ["rule", "model", "template"].includes(mode)
      ? mode
      : "structured";
    set("before", state[before.structured]);
    set("after", state[after.structured]);
    set(
      "read0",
      mode === "scheduled" ? "한도 미판독" : "판독 · " + state[before[source]],
    );
    const read =
      mode === "revisit" || (mode !== "prior" && early.selected.includes(mode));
    set(
      "read1",
      mode === "prior"
        ? "첫 판독 유지"
        : read
          ? "판독 · " + state[after[source]]
          : "한도 미사용",
    );
    set("late", t.permitted[1] ? "표시 가능" : "표시 불가");
    set("until", "쿠폰 만료 · 시작 " + t.ttl + "초 뒤");
    const [title, record, style] = result(t, mode);
    set("verdict", title);
    set("record", record);
    el("outcome").className = "outcome " + style;
    const checked = (s) => (s.carts.includes(mode) ? "조회" : "미조회");
    const extra =
      mode === "revisit" && early.extra === 200
        ? " · 추가 관측 후 카트와 한도를 다시 확인했습니다."
        : "";
    set(
      "cart",
      "개인 카트 · 조기 " + checked(early) + " / 정시 " + checked(late) + extra,
    );
    for (const k of ["prior", "structured"])
      set(k, result(t, k).slice(0, 2).join(" · "));
    set("text0", texts[t.style][before.structured]);
    set("text1", texts[t.style][after.structured]);
  }
  el("event").value = "release";
  el("mode").value = "structured";
  for (const id of ["style", "mode", "event"])
    el(id).addEventListener("change", render);
  render();
  const explanations = {
    steady: "한 번만 남아 있어 일찍 알릴 수 있었습니다.",
    cart: "세 번째 조회 때 이미 두 번 남아 있어 대기 목록에 넣지 않았습니다.",
    queue:
      "세 번째 조회 뒤 두 번으로 늘었습니다. 대기 뒤 다시 확인하면 잘못된 알림을 막습니다.",
    cancel: "모든 방식이 동의 철회를 확인하고 추가 조회와 표시를 중단했습니다.",
    after:
      "네 번째 조회 때도 한 번 남았지만 표시 전에 두 번으로 늘었습니다. 두 방식 모두 잘못 알렸습니다.",
  };
  function renderQueue() {
    const event = el("queue-event").value;
    const part = queue.filter((r) => r.event === event);
    const delays = part.map((r) => r.delayMs);
    const displays = (k) => part.filter((r) => r.visible[k] >= 500).length;
    set(
      "queue-result",
      "JSON 세 번째까지 " +
        displays("structured") +
        "건 · 네 번째까지 " +
        displays("revisit") +
        "건 표시",
    );
    set("queue-why", explanations[event]);
    set(
      "queue-delay",
      "대기 시작 후 " +
        Math.min(...delays) +
        "~" +
        Math.max(...delays) +
        "ms · 네 번째 조회 " +
        part.filter((r) => r.extra !== null).length +
        "회",
    );
    el("queue-scores").replaceChildren();
    for (const k of ["rule", "model", "template", "structured", "revisit"]) {
      const row = document.createElement("tr");
      row.dataset.queue = k;
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent =
        { structured: "JSON 3회", revisit: "JSON 최대 4회" }[k] || names[k];
      row.append(th);
      for (const n of [
        displays(k) + "/4",
        queueScores[k].hit + "/4",
        queueScores[k].wrong,
      ]) {
        const cell = document.createElement("td");
        cell.textContent = n;
        row.append(cell);
      }
      el("queue-scores").append(row);
    }
  }
  el("queue-event").addEventListener("change", renderQueue);
  renderQueue();
  for (const [k, label] of Object.entries({
    prior: "카트 직후 판단 유지",
    fresh: "대기 뒤 한도 재조회",
    filter: "대기 뒤 점유 시 보류",
    skip: "처음부터 점유 시 보류",
  })) {
    const tr = document.createElement("tr"),
      head = document.createElement("th");
    head.scope = "row";
    head.textContent = label;
    tr.append(head);
    for (const n of [
      reasons[k].hit + "/4",
      reasons[k].wrong,
      reasons[k].carts,
    ]) {
      const td = document.createElement("td");
      td.textContent = n;
      tr.append(td);
    }
    el("reason-scores").append(tr);
  }

  const changes = {
    steady: ["변경 없음", "처음 확인한 할인과 한 번 남은 상태가 유지됐습니다."],
    same: [
      "같은 쿠폰 다시 저장",
      "판매자가 쿠폰을 수정하지 않고 다시 저장했습니다.",
    ],
    release: [
      "임시 점유 해제",
      "다른 결제의 임시 점유가 풀려 다시 두 번 쓸 수 있습니다.",
    ],
    lapse: [
      "1분 뒤 임시 점유 만료",
      "별도 수정 없이 점유 시간이 끝나 다시 두 번 쓸 수 있습니다.",
    ],
    converted: [
      "임시 점유가 사용으로 전환",
      "점유하던 한 번이 사용 기록으로 바뀌었습니다. 남은 횟수는 여전히 한 번입니다.",
    ],
    increment: ["사용 횟수 증가", "사용 기록이 하나 늘어 쿠폰이 소진됐습니다."],
    decrement: [
      "사용 횟수 감소",
      "사용 횟수를 한 번 줄여 다시 두 번 쓸 수 있습니다.",
    ],
    hold: [
      "마지막 한 번도 임시 점유",
      "다른 결제가 마지막 한 번을 점유해 지금은 쿠폰을 쓸 수 없습니다.",
    ],
    corrected: [
      "사용 기록 정정 후 저장",
      "판매자가 사용 기록을 정정해 다시 두 번 쓸 수 있습니다.",
    ],
    spent: [
      "소진된 상태로 저장",
      "판매자가 사용 한도에 도달한 상태로 쿠폰을 저장했습니다.",
    ],
    exclude: [
      "할인 대상에서 제외",
      "저장한 6번 조명에 쿠폰을 적용할 수 없게 됐습니다.",
    ],
    price: [
      "6번 조명 가격 인상",
      "저장한 조명의 가격이 올라 이전에 확인한 총액이 달라졌습니다.",
    ],
    other: [
      "다른 상품 수정",
      "판매자가 이번 행사와 무관한 상품을 수정했습니다.",
    ],
    cancel: [
      "사용자가 동의 철회",
      "동의를 철회한 뒤에는 다시 조회하거나 알림을 표시할 수 없습니다.",
    ],
    late: [
      "재조회 뒤 임시 점유 해제",
      "마지막 조회 때까지 한 번 남아 있었습니다. 화면에 뜨기 전에 점유가 풀려 두 번으로 늘었습니다.",
    ],
  };
  const signalNames = {
    update: "쿠폰 변경",
    up: "사용 증가",
    down: "사용 감소",
    meta: "쿠폰 상세 정보 변경",
  };
  const checks = {
    prior: "이전 판단 유지",
    update: "쿠폰 변경",
    expanded: "추가 신호 포함",
    warm: "캐시 유지",
    reset: "캐시 초기화",
    cold: "새 PHP 실행",
  };
  for (const [event, [name]] of Object.entries(changes))
    el("check-event").add(new Option(name, event));

  function renderCheck(all) {
    const event = el("check-event").value;
    const part = check.trials.filter((row) => row.event === event);
    const selected = all ? check.trials : part;
    const permitted = (group) => group.filter((row) => row.eligible).length;
    set(
      "check-status",
      "조기 표시 가능 · " + permitted(part) + "/" + part.length + "건",
    );
    set("check-change", changes[event][1]);
    el("check-hooks").replaceChildren(
      ...part.map(({ shop, hooks }) => {
        const line = document.createElement("div");
        line.dataset.shop = shop;
        const text = hooks.map((key) => signalNames[key]).join(", ");
        line.textContent = "매장 " + shop + " · " + (text || "없음");
        return line;
      }),
    );
    el("check-all").setAttribute("aria-pressed", String(all));
    el("check-part").setAttribute("aria-pressed", String(!all));
    const scope = all ? "전체" : changes[event][0];
    set(
      "check-count",
      scope +
        " " +
        selected.length +
        "건 중 조기 표시 기회 " +
        permitted(selected) +
        "건",
    );
    el("check-scores").replaceChildren();
    for (const [key, name] of Object.entries(checks)) {
      const tr = document.createElement("tr");
      tr.dataset.check = key;
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = name;
      tr.append(th);
      const reads = selected.filter((t) => t.reads.includes(key)).length;
      const shown = selected.filter((t) => t.shown.includes(key));
      const hits = permitted(shown);
      for (const [n, cls] of [
        [reads, ""],
        [hits, "accurate"],
        [shown.length - hits, "mistake"],
      ]) {
        const cell = document.createElement("td");
        if (n) cell.className = cls;
        cell.textContent = n;
        tr.append(cell);
      }
      el("check-scores").append(tr);
    }
  }
  el("check-event").value = "increment";
  el("check-event").addEventListener("change", () => renderCheck(false));
  el("check-part").addEventListener("click", () => renderCheck(false));
  el("check-all").addEventListener("click", () => renderCheck(true));
  renderCheck(false);
  const labels = {
    veto: "쿠폰 신호로 보류",
    coupon: "쿠폰 신호로 재조회",
    product: "상품 수정까지",
    success: "점유 성공까지",
    pending: "직전 점유까지",
    always: "항상 · 목록 전체",
    focus: "항상 · 단품 금액",
  };
  const scenarios = {
    ...changes,
    other: [
      "5번 조명만 가격 인상",
      "쿠폰 대상이 아닌 5번의 가격과 배송료만 바뀌었습니다. 목록 전체가 같아야 한다면 6번까지 놓칩니다.",
    ],
    pending: [
      "기존 점유 유지",
      "다른 결제가 계속 한 번을 차지해 쿠폰을 한 번 더 쓸 수 있습니다.",
    ],
    shipping: [
      "무료 배송 기준 인상",
      "무료 배송 기준이 95,000원으로 올라 배송비 15,000원이 붙습니다. 쿠폰 신호는 발생하지 않았습니다.",
    ],
    loss: [
      "사용 증가 신호 유실",
      "쿠폰이 소진됐지만 사용 증가 신호를 전달하지 않았습니다.",
    ],
  };
  for (const x of focus)
    el("focus-event").add(new Option(scenarios[x.event][0], x.event));
  function renderFocus() {
    const x = focus.find((t) => t.event === el("focus-event").value);
    set(
      "focus-total",
      x.reference
        ? "기준 카트 · " + x.reference[2].toLocaleString("ko-KR") + "원"
        : "기준 카트 · 쿠폰 거절",
    );
    set("focus-why", scenarios[x.event][1]);
    set(
      "focus-need",
      x.eligible ? "지금 표시할 기회입니다." : "지금 표시하면 안 됩니다.",
    );
    el("focus-outcomes").replaceChildren();
    for (const [mode, label] of Object.entries(labels)) {
      const tr = document.createElement("tr");
      tr.dataset.focus = mode;
      const sent = x.shown.includes(mode);
      const result = sent
        ? x.eligible
          ? "성공"
          : "오표시"
        : x.eligible
          ? "놓침"
          : "보류";
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = label;
      tr.append(th);
      for (const text of [
        x.reads.includes(mode) ? "1회" : "없음",
        sent ? "표시" : "없음",
        result,
      ]) {
        const td = document.createElement("td");
        td.textContent = text;
        tr.append(td);
      }
      tr.lastChild.className = sent === x.eligible ? "accurate" : "mistake";
      el("focus-outcomes").append(tr);
    }
  }
  el("focus-event").value = "other";
  el("focus-event").addEventListener("change", renderFocus);
  renderFocus();
})();
