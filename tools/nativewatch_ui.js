"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const data = JSON.parse(el("data").textContent);
  const jobs = JSON.parse(el("jobs").textContent);
  const scenarios = {
    detail: [
      "설명 수정 뒤 늦은 할인",
      "설명 수정에 바로 반응하면 할인 전에 마지막 조회를 씁니다. 할인가를 확인한 뒤 움직이는 방식과 비교하세요.",
    ],
    copy: [
      "설명 수정 뒤 이른 할인",
      "설명만 먼저 바뀌었습니다. 모든 변경에 반응하는 방식은 두 번째 소식을 활용할 조회가 남지 않습니다.",
    ],
    new: [
      "예고 없이 이른 할인",
      "할인 시작과 함께 가격을 저장했습니다. 늦은 정기 조회는 가격이 맞아도 표시 시간이 부족합니다.",
    ],
    later: [
      "예고 없이 늦은 할인",
      "할인을 저장하기 전에 10초 정기 조회가 끝납니다. 14초 정기 조회도 비교하세요.",
    ],
    booked: [
      "예약 후 이른 할인",
      "예약할 때는 정상가입니다. 공개가 허용된 방식은 예약을 반영하고, 시작 소식을 받으면 다시 조회를 앞당길 수 있습니다.",
    ],
    planned: [
      "예약 후 늦은 할인",
      "예약만 보고 바로 확인하면 정상가입니다. 현재 할인과 예약 소식을 구분해 보세요.",
    ],
    move: [
      "예약한 시작을 연기",
      "예약을 다시 저장했습니다. 일정을 받는 방식이 마지막 조회를 어떻게 옮겼는지 확인하세요.",
    ],
    blind: [
      "시작 소식 없이 종료",
      "예약은 도착했지만 시작 작업의 웹훅은 제때 처리하지 않았습니다. 예약을 받은 방식과 현재 가격만 받은 방식의 차이를 보세요.",
    ],
    merged: [
      "예약부터 종료까지 합쳐짐",
      "같은 상품의 대기 작업 하나에 변경이 합쳐졌습니다. 처리할 때는 이미 정상가여서 행사 중 상태를 전달하지 못했습니다.",
    ],
    delay: [
      "가격 변경 처리 지연",
      "처리를 6초 늦췄습니다. 할인가가 보여도 남은 시간 안에 확인과 표시를 끝낼 수 있는지 살펴보세요.",
    ],
    cancel: ["예약 취소", "예약을 취소했습니다. 정상가로 돌아오면 남아 있던 예약도 해제해야 합니다."],
    above: [
      "배송 포함 1원 초과",
      "상품 97,501원에 배송비 2,500원을 더하면 100,001원입니다. 알림을 보내면 안 됩니다.",
    ],
  };
  const names = {
    html: "HTML 정기 10초",
    regular: "API 정기 10초",
    late: "HTML 정기 14초",
    any: "모든 변경에 즉시",
    filtered: "가격 HTML 선별",
    active: "웹훅 현재 가격",
    plan: "웹훅과 시작 일정",
    instant: "시작 작업 직결",
  };
  const advice = {
    html: "추가 신호가 없다면 정기 조회를 쓰세요. 짧은 할인에는 주기와 시작 시각의 조합이 중요합니다. 14초 방식도 함께 보세요.",
    active:
      "예약 공개 없이 현재 가격과 남은 시간을 확인합니다. 작업이 합쳐지거나 지연되면 할인 중 상태를 놓칠 수 있습니다.",
    plan: "양쪽 모두 예약 공개에 동의한다면 시작 1초 뒤로 조회를 옮길 수 있습니다. 예약 자체가 도착하지 못하면 복구할 수 없습니다.",
    filtered:
      "가격 HTML이 갱신 때마다 이미 도착한다면 할인 여부와 가격을 먼저 확인하세요. 이 실험에서는 추가 HTML을 무료로 제공했습니다.",
    instant:
      "시작을 직접 확인할 수 있는 환경의 비교 기준입니다. 실험 장치가 시작 완료를 즉시 전달했습니다. 실제 전달 속도와 비용은 따로 검증해야 합니다.",
  };
  const notes = {
    html: "첫 상품 HTML 조회 뒤 10초에 다시 확인합니다.",
    regular: "상품 API를 정기 조회합니다. 변경 신호는 사용하지 않습니다.",
    late: "상품 HTML의 조회 간격을 14초로 늘렸습니다.",
    any: "첫 변경 소식을 받자마자 가격과 무관하게 상품 HTML을 읽습니다.",
    filtered: "웹훅 처리와 동시에 무료로 받은 가격 HTML에서 조건이 맞을 때만 상품 HTML을 다시 읽습니다.",
    active: "내장 웹훅의 현재 할인과 마감 여유를 확인합니다. 미래 일정은 받지 않습니다.",
    plan: "양쪽에서 공개를 허용한 미래 시작 시각과 현재 할인을 함께 활용합니다.",
    instant: "실험 장치가 시작 완료를 직접 알립니다. 대기 작업을 거치지 않는 비교 조건입니다.",
  };
  const num = (x) => x.toLocaleString("ko-KR");
  const time = (x) => (x / 1000).toFixed(Number.isInteger(x) ? 3 : 4) + "초";
  const node = (tag, text, cls) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  };
  function verdict(row, m) {
    if (m.hit) return time(m.visible_ms) + " 표시";
    if (!row.eligible) return row.start ? "상한 초과 · 보류" : "취소 · 보류";
    if (m.state === "short") return "표시 시간 부족";
    return m.second_ms < row.start * 1000 ? "시작 전 조회" : "종료 뒤 조회";
  }
  function bar(track, cls, start, duration) {
    const part = node("span", undefined, cls);
    part.style.left = start / 250 + "%";
    if (duration) part.style.width = duration / 250 + "%";
    track.append(part);
  }
  function queue(key, row, mode) {
    const actions = new Map(row.methods[mode].events);
    const history = new Map(row.history.map((e) => [e.index, e]));
    el("queue").replaceChildren();
    let card,
      edits = 0,
      bytes = 0;
    jobs[key].forEach((step, index) => {
      if (step) {
        edits++;
        if (!step.merged) {
          card = node("li");
          el("queue").append(card);
        }
        const what = {
          sale: "할인 저장",
          edit: "설명 수정",
          start: "할인 시작",
          reset: "예약 취소",
          end: "할인 종료",
        }[step.op];
        card.append(
          node(
            "small",
            time(step.at) + " " + what + (step.merged ? " · 합침" : ""),
            step.merged ? "joined" : "job",
          ),
        );
      } else {
        const e = history.get(index);
        bytes += e.bytes;
        const title = node("b", time(e.at) + " 웹훅 준비", "ready");
        title.dataset.at = e.at;
        const future = e.kind === "future" && mode === "plan";
        const label = future
          ? e.start + "초 시작 예정"
          : e.kind === "active"
            ? "할인 중 · " + (row.eligible ? "97,500원" : "97,501원")
            : "정상가 · 111,000원";
        card.append(
          title,
          node("div", label, "message" + (future ? " future" : "")),
          node("small", "웹훅 본문 " + num(e.bytes) + " B"),
        );
      }
      if (actions.has(index)) card.append(node("small", "조회 예정 → " + time(actions.get(index)), "action"));
    });
    el("counts").textContent =
      "변경 " + edits + "회 → 웹훅 " + row.history.length + "회 · " + num(bytes) + " B";
    el("queueNote").textContent =
      notes[mode] +
      " 카드의 가격은 매장 상태입니다. 준비 시각은 매장 작업과 별도 HTML 생성이 끝난 때입니다. 이미 쓴 조회는 되돌릴 수 없습니다.";
  }
  function draw() {
    const key = el("scenario").value,
      mode = el("method").value;
    const row = data.cases[key],
      chosen = row.methods[mode];
    document
      .querySelectorAll("[data-case]")
      .forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.case === key)));
    el("answer").textContent = names[mode] + " · " + verdict(row, chosen);
    el("story").textContent = scenarios[key][1];
    el("stat").textContent =
      "마지막 조회 " + time(chosen.second_ms) + " · 카트 " + chosen.carts + "회 · HTTP " + chosen.http + "회";
    queue(key, row, mode);
    el("window").textContent = row.start ? "할인 " + row.start + "~" + (row.start + 10) + "초" : "할인 없음";
    el("summary").textContent = row.eligible
      ? "이 상황에서는 여덟 방식 중 " +
        Object.values(row.methods).filter((x) => x.hit).length +
        "개가 정확한 금액을 표시했습니다."
      : "표시가 없어야 하는 대조 상황입니다. 유효 기회에서 제외합니다.";
    el("rows").replaceChildren();
    el("overview").replaceChildren();
    for (const [id, label] of Object.entries(names)) {
      const m = row.methods[id],
        selected = mode === id ? " selected" : "";
      const line = node("div", undefined, "row" + selected);
      line.dataset.method = id;
      const title = node("div");
      title.append(node("b", label), node("small", time(m.second_ms) + " 조회", "second"));
      const track = node("div", undefined, "track");
      track.setAttribute("aria-hidden", "true");
      if (row.start) bar(track, "band", row.start * 1000, 10000);
      if (m.hit) bar(track, "display", m.first_ms, m.visible_ms);
      bar(track, "tick", m.second_ms);
      const result = node("div");
      result.append(node("strong", verdict(row, m), m.hit ? "hit" : row.eligible ? "miss" : ""));
      if (m.hit) result.append(node("small", time(m.first_ms) + "부터", "first"));
      result.append(
        node("small", "카트 " + m.carts + " · HTTP " + m.http + " · " + num(m.bytes) + " B", "cost"),
      );
      line.append(title, track, result);
      el("rows").append(line);
      const t = data.totals[id],
        box = node("div", undefined, "metric" + selected);
      box.dataset.method = id;
      const score = node("strong", String(t.hit));
      score.append(node("span", " / " + data.eligible + "건"));
      box.append(
        node("b", label),
        score,
        node("small", "카트 " + t.carts + " · HTTP " + t.http, "calls"),
        node("small", num(t.bytes) + " B", "bytes"),
        node("small", "첫 표시 후 " + time(t.left_median) + " 남음", "left"),
      );
      el("overview").append(box);
    }
  }
  function choose() {
    const id = el("shop").value;
    el("method").value = id;
    el("advice").textContent =
      advice[id] +
      " 이 자료에서 " +
      names[id] +
      " 방식은 유효 " +
      data.eligible +
      "건 중 " +
      data.totals[id].hit +
      "건을 표시했습니다.";
    draw();
  }
  for (const [key, [label]] of Object.entries(scenarios)) el("scenario").add(new Option(label, key));
  for (const [id, label] of Object.entries(names)) el("method").add(new Option(label, id));
  for (const button of document.querySelectorAll("[data-case]"))
    button.addEventListener("click", () => {
      el("scenario").value = button.dataset.case;
      draw();
    });
  el("scenario").addEventListener("change", draw);
  el("method").addEventListener("change", draw);
  el("shop").addEventListener("change", choose);
  el("inspect").addEventListener("click", () => {
    choose();
    el("scenario").focus();
  });
  const totals = data.totals;
  const messages = Object.values(data.cases).flatMap((r) => r.history);
  el("denominator").textContent =
    "표시 건수는 유효 " +
    data.eligible +
    "건 기준입니다. 카트·HTTP·응답 크기는 취소와 상한 초과를 포함한 전체 합계입니다. 남은 시간은 첫 화면부터 행사 종료까지의 중앙값입니다.";
  el("comparison").textContent =
    "무료 가격 HTML은 " +
    totals.filtered.hit +
    "건, 내장 웹훅의 현재 가격은 " +
    totals.active.hit +
    "건, 미래 시작까지 허용하면 " +
    totals.plan.hit +
    "건을 표시했습니다. 특정 매장의 짧은 시험 행사이므로 다른 매장의 성공률을 예측할 수 없습니다.";
  el("webhooks").textContent =
    "매장에서 처리한 공통 웹훅은 " +
    messages.length +
    "회, 본문 합계는 " +
    num(messages.reduce((n, e) => n + e.bytes, 0)) +
    " B입니다.";
  el("measured").textContent = data.kit;
  el("download").addEventListener("click", () => {
    const bytes = Uint8Array.from(atob(el("archive").textContent), (c) => c.charCodeAt(0));
    const a = node("a"),
      url = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
    a.download = "OfferWatch-Native.zip";
    a.href = url;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });
  choose();
})();
