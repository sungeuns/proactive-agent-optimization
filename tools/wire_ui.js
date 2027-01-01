"use strict";
(() => {
  const el = (name) => document.getElementById(name);
  const data = JSON.parse(el("data").textContent);
  const cases = Object.entries(data.cases);
  const eligible = cases.filter(([, row]) => row.eligible);
  const methods = {
    html: ["정기 HTML", "첫 조회 10초 후 상품 HTML을 한 번 더 읽습니다."],
    regular: ["정기 API", "첫 조회 10초 후 상품 API를 한 번 더 읽습니다."],
    filtered: [
      "가격 HTML 선별",
      "웹훅 처리 때 별도로 제공한 가격 HTML을 무료로 보고, 상한 안의 할인이면 조회합니다.",
    ],
    active: ["현재 할인 웹훅", "서명된 상품 변경에서 현재 할인과 남은 시간을 확인한 뒤 조회를 옮깁니다."],
    plan: ["일정 허용 웹훅", "양쪽이 허용한 시작 일정을 반영하고 현재 할인으로 다시 조정할 수 있습니다."],
    save: [
      "저장 직후 신호",
      "실험용 PHP 코드가 상품 저장을 감지하고 종료 처리 때 가격을 다시 읽습니다. 진행 중인 할인만 로컬로 알립니다.",
    ],
  };
  const labels = {
    new: ["예고 없이 이른 할인", "행사가 시작되며 가격이 바뀝니다."],
    later: ["예고 없이 늦은 할인", "10초 간격의 정기 조회를 마친 뒤 행사가 시작됩니다."],
    detail: ["상품 설명부터 바뀜", "설명만 먼저 수정합니다. 이때는 아직 정상가입니다."],
    copy: ["상품 설명 수정 뒤 할인", "할인과 무관한 변경도 먼저 도착합니다."],
    booked: ["이른 할인 예약", "매장이 먼저 시작 일정을 저장합니다."],
    planned: ["늦은 할인 예약", "매장이 먼저 시작 일정을 저장합니다."],
    move: ["예약을 뒤로 미룸", "최초 예약을 더 늦은 시각으로 수정합니다."],
    blind: ["시작 통지를 놓침", "예약은 전달되지만 시작 작업의 웹훅은 행사 중에 처리하지 않습니다."],
    merged: ["대기 작업이 합쳐짐", "한 상품의 대기 작업이 합쳐져 행사 종료 뒤에 정상가만 전달됩니다."],
    delay: ["웹훅 처리가 늦어짐", "할인을 저장한 뒤 웹훅 처리를 늦춥니다."],
    failed: ["첫 전달 실패", "첫 전송에 가상 503 응답을 주고 재시도하지 않습니다."],
    retry: ["실패 뒤 한 번 재시도", "실험에서 허용한 재시도 한 번을 추가합니다."],
    cancel: ["예약 취소", "예약이 취소돼 실제 할인은 시작하지 않습니다."],
    above: ["배송비 포함 1원 초과", "배송비까지 100,001원이므로 사용자 상한을 넘습니다."],
    sweep: ["지연된 정기 처리", "예약과 시작 뒤 매장 쪽 처리를 기다립니다."],
  };
  const stageNames = [
    "저장 완료",
    "조회 예정",
    "호스트 진입",
    "조회 시작",
    "카트 확인",
    "표시 요청",
    "첫 화면",
  ];
  const num = (x) => x.toLocaleString("ko-KR");
  const seconds = (x) => (x / 1000).toFixed(Number.isInteger(x) ? 3 : 4) + "초";
  const millis = (x) => num(x) + "ms";
  function make(tag, text, cls) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  }
  function verdict(row, m) {
    if (m.hit) return seconds(m.visible_ms) + " 표시";
    if (!row.eligible) return row.start == null ? "취소 · 보류" : "상한 초과 · 보류";
    if (m.state === "short") return "표시 시간 부족";
    if (m.second_ms < row.start * 1000) return "행사 전 조회";
    if (m.second_ms >= (row.start + 10) * 1000) return "종료 뒤 조회";
    return "표시 미확인";
  }
  function trace(key, mode, row) {
    const m = row.methods[mode];
    const missed = row.eligible && !m.hit;
    el("lead").textContent =
      m.hit && row.saved_ms !== null
        ? "저장 완료 → 첫 화면"
        : row.eligible
          ? "이 상황의 판정"
          : "알리지 않아야 하는 상황";
    el("answer").textContent =
      m.hit && row.saved_ms !== null ? seconds(m.first_ms - row.saved_ms) : verdict(row, m);
    el("answer").parentElement.parentElement.classList.toggle("missed", missed);
    const story = labels[key]?.[1] ?? "매장과 에이전트의 실제 기록을 비교합니다.";
    const result = m.hit
      ? "종료 " + seconds(m.left_ms) + " 전에 보이기 시작해 " + seconds(m.visible_ms) + " 동안 표시됐습니다."
      : !row.eligible
        ? "성공률의 분모에서 제외합니다."
        : m.state === "short"
          ? "카트를 확인했지만 종료 전에 충분히 표시할 수 없었습니다."
          : m.checked_ms === null
            ? "마지막 조회가 카트 확인으로 이어지지 않았습니다."
            : "카트 확인 뒤 실제 표시가 확인되지 않았습니다.";
    el("why").textContent = story + " " + result;
    el("interval").textContent =
      row.start === null ? "행사 없음" : "할인 " + row.start + "~" + (row.start + 10) + "초";
    const marks = [row.saved_ms, m.due_ms, m.dispatch_ms, m.second_ms, m.checked_ms, m.sent_ms, m.first_ms];
    el("steps").replaceChildren();
    marks.forEach((value, i) => {
      const prev = marks[i - 1];
      const delta = value === null || prev == null ? null : value - prev;
      const item = make(
        "li",
        undefined,
        "step" + (value === null ? " empty" : i === 6 ? " final" : "") + (delta < 0 ? " early" : ""),
      );
      item.append(
        make("b", stageNames[i]),
        make("strong", value === null ? "—" : seconds(value)),
        make(
          "small",
          value === null
            ? "기록 없음"
            : delta === null
              ? "기준 시각"
              : (delta > 0 ? "+" : "") + millis(delta),
        ),
      );
      el("steps").append(item);
    });
    el("basis").textContent =
      "작은 숫자는 앞 단계와의 차이입니다. " +
      (el("steps").querySelector(".early")
        ? "음수는 앞 단계보다 먼저 기록된 경우입니다. 예약과 저장의 순서, 시각을 기록하는 위치에 유의하세요."
        : "예정 시각부터 실제 조회까지 " + millis(m.second_ms - m.due_ms) + " 걸렸습니다.");
    const money = (x) => (x == null ? "—" : num(x) + "원");
    el("before").textContent = "저장 중 " + money(row.during_save);
    el("after").textContent = "요청 종료 시 " + money(row.confirmed_price);
    el("priceNote").textContent =
      row.saved_ms === null
        ? "행사를 취소해 할인 시작 기록이 없습니다."
        : row.during_save !== row.confirmed_price
          ? "저장 중 다시 읽은 상품에는 이전 가격이 남았습니다. 저장 직후 신호 방식은 요청이 끝날 때 할인 단가를 다시 확인합니다."
          : "두 단가가 일치합니다. 사용자 알림은 배송비까지 카트에서 확인한 뒤에만 표시합니다.";
    el("history").replaceChildren();
    const reactions = new Map(m.events);
    for (const event of row.history) {
      const allowed = event.status === 200 && event.kind === "future" && mode === "plan";
      const label =
        event.status === 503
          ? "전달 실패"
          : allowed
            ? event.start + "초 시작 예정"
            : event.kind === "active"
              ? "할인 중"
              : "정상가";
      const item = make(
        "li",
        seconds(event.at) + " · " + event.status + " · " + label,
        event.status === 503 ? "error" : allowed ? "future" : "",
      );
      if (reactions.has(event.index))
        item.append(make("b", " → " + seconds(reactions.get(event.index)) + " 조회 예정"));
      el("history").append(item);
    }
    el("deliveries").textContent =
      "시도 " + row.history.length + "회 · 본문 " + num(row.history.reduce((a, b) => a + b.bytes, 0)) + " B";
    el("path").textContent =
      methods[mode][1] +
      (["html", "regular", "save"].includes(mode) ? " 이 방식은 웹훅을 기다리지 않습니다." : "");
  }
  function bar(track, cls, start, duration, limit) {
    const part = make("span", undefined, cls);
    part.style.left = (100 * start) / limit + "%";
    if (duration != null) part.style.width = (100 * duration) / limit + "%";
    track.append(part);
  }
  function chart(row, mode) {
    el("lines").replaceChildren();
    const end = Math.max(
      25000,
      ((row.start || 0) + 10) * 1000,
      ...Object.values(row.methods).map((m) => m.second_ms + 250),
    );
    const limit = Math.ceil(end / 5000) * 5000;
    el("scale").replaceChildren(
      ...Array.from({ length: 6 }, (_, n) =>
        make("span", (n * limit) / 5000 + (n === 0 || n === 5 ? "초" : "")),
      ),
    );
    const hits = Object.values(row.methods).filter((m) => m.hit).length;
    el("scope").textContent = row.eligible
      ? "이 상황에서는 여섯 방식 중 " +
        hits +
        "개가 표시했습니다. 변경 신호를 쓰는 네 방식은 처음에 14초 뒤로 예약합니다."
      : "이 상황에서 실제 화면 표시는 " + hits + "건입니다. 알림이 없어야 합니다.";
    for (const [id, [label]] of Object.entries(methods)) {
      const m = row.methods[id];
      const line = make("div", undefined, "line" + (mode === id ? " selected" : ""));
      line.dataset.method = id;
      const title = make("div");
      title.append(make("b", label), make("small", seconds(m.second_ms) + " 조회", "second"));
      const track = make("div", undefined, "track");
      track.setAttribute("aria-hidden", "true");
      if (row.start !== null) bar(track, "period", row.start * 1000, 10000, limit);
      if (m.hit) bar(track, "screen", m.first_ms, m.visible_ms, limit);
      bar(track, "check", m.second_ms, null, limit);
      const result = make("div");
      result.append(make("strong", verdict(row, m), m.hit ? "hit" : row.eligible ? "off" : ""));
      if (m.hit) result.append(make("small", seconds(m.first_ms) + "부터", "first"));
      result.append(
        make("small", "카트 " + m.carts + " · HTTP " + m.http + " · " + num(m.bytes) + " B", "cost"),
      );
      line.append(title, track, result);
      el("lines").append(line);
    }
  }
  function timingTarget() {
    const ms = el("threshold").valueAsNumber;
    const label = (ms / 1000).toFixed(2) + "초";
    el("thresholdText").textContent = label;
    el("threshold").setAttribute("aria-valuetext", label);
    for (const card of el("totals").children) {
      const id = card.dataset.method;
      const count = eligible.filter(([, r]) => {
        const m = r.methods[id];
        return m.hit && r.saved_ms !== null && m.first_ms - r.saved_ms <= ms;
      }).length;
      card.querySelector(".inTime").textContent = "목표 이내 " + count + "건";
    }
  }
  function compare() {
    const a = el("chosen").value,
      b = el("baseline").value;
    const outcomes = [0, 0, 0, 0],
      deltas = [];
    for (const [, row] of eligible) {
      const x = row.methods[a],
        y = row.methods[b];
      outcomes[2 * Number(x.hit) + Number(y.hit)]++;
      if (x.hit && y.hit) deltas.push(y.first_ms - x.first_ms);
    }
    const [neither, other, selected, both] = outcomes;
    let text =
      "두 방식 모두 표시 " +
      both +
      "건, " +
      methods[a][0] +
      "만 " +
      selected +
      "건, " +
      methods[b][0] +
      "만 " +
      other +
      "건, 둘 다 놓침 " +
      neither +
      "건입니다.";
    if (both) {
      deltas.sort((x, y) => x - y);
      const median = (deltas[Math.floor((both - 1) / 2)] + deltas[Math.floor(both / 2)]) / 2;
      text +=
        " 함께 표시한 " +
        both +
        "건의 첫 화면 차이 중앙값은 " +
        methods[a][0] +
        " 기준 " +
        (median === 0 ? "0ms입니다." : millis(Math.abs(median)) + (median > 0 ? " 빠릅니다." : " 늦습니다."));
    }
    el("difference").textContent = text;
  }
  function draw() {
    const key = el("scenario").value,
      mode = el("method").value,
      row = data.cases[key];
    for (const button of el("shortcuts").children)
      button.setAttribute("aria-pressed", String(button.dataset.key === key));
    trace(key, mode, row);
    chart(row, mode);
    const missed = eligible.filter(([, c]) => !c.methods[mode].hit);
    const alternate = missed.filter(([k]) => k !== key);
    el("miss").textContent = missed.length
      ? (alternate.length ? "놓친 상황 보기" : "이 방식의 유일한 누락") + " · " + missed.length + "건"
      : "놓친 유효 상황 없음";
    el("miss").disabled = !alternate.length;
    el("miss").onclick = () => {
      const idx = missed.findIndex(([k]) => k === key);
      el("scenario").value = missed[(idx + 1) % missed.length][0];
      draw();
      el("scenario").focus();
    };
    el("chosen").value = mode;
    if (el("baseline").value === mode) el("baseline").value = mode === "filtered" ? "active" : "filtered";
    for (const opt of el("baseline").options) opt.disabled = opt.value === mode;
    for (const card of el("totals").children) card.classList.toggle("selected", card.dataset.method === mode);
    compare();
  }
  for (const [key] of cases) el("scenario").add(new Option(labels[key]?.[0] ?? key, key));
  for (const [key, label] of [
    ["move", "예약 연기"],
    ["blind", "시작 통지 누락"],
    ["delay", "처리 지연"],
    ["retry", "실패 후 재시도"],
  ]) {
    if (!data.cases[key]) continue;
    const button = make("button", label);
    button.type = "button";
    button.dataset.key = key;
    button.addEventListener("click", () => {
      el("scenario").value = key;
      draw();
    });
    el("shortcuts").append(button);
  }
  for (const [mode, [label, description]] of Object.entries(methods)) {
    for (const id of ["method", "chosen", "baseline"]) el(id).add(new Option(label, mode));
    const t = data.totals[mode];
    const card = make("div", undefined, "metric");
    card.dataset.method = mode;
    card.append(
      make("b", label),
      make("strong", String(t.hit)),
      "/ " + data.eligible + "건",
      make("small", "", "inTime"),
      make("small", t.left_median == null ? "표시 없음" : "남은 시간 " + millis(t.left_median), "left"),
      make("small", "카트 " + t.carts + " · HTTP " + t.http, "calls"),
      make("small", num(t.bytes) + " B", "bytes"),
    );
    el("totals").append(card);
    const p = make("p");
    p.append(make("b", label + "　"), description);
    el("guide").append(p);
  }
  el("denominator").textContent =
    "표시는 조건을 충족한 " +
    data.eligible +
    "건 기준입니다. 남은 시간은 표시한 사례에서 첫 화면부터 행사 종료까지의 중앙값입니다. 비용은 전체 " +
    cases.length +
    "건을 합했습니다.";
  el("sha").textContent = data.kit;
  function download(id, filename) {
    const bytes = Uint8Array.from(atob(el(id).textContent), (ch) => ch.charCodeAt(0));
    const a = make("a");
    a.href = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }
  el("download").addEventListener("click", () => download("archive", "OfferWatch-Native.zip"));
  el("diagnostic").addEventListener("click", () => download("wpArchive", "OfferWatch-Wire.zip"));
  el("scenario").addEventListener("change", draw);
  el("method").addEventListener("change", draw);
  el("chosen").addEventListener("change", () => {
    el("method").value = el("chosen").value;
    draw();
  });
  el("baseline").addEventListener("change", compare);
  el("threshold").addEventListener("input", timingTarget);
  timingTarget();
  el("method").value = "active";
  el("baseline").value = "filtered";
  if (data.cases.move) el("scenario").value = "move";
  draw();
})();
