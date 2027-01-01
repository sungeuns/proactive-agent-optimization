"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const data = JSON.parse(el("data").textContent);
  const entries = Object.entries(data.cases);
  const methods = { html: "HTML · 순차", htmlbatch: "HTML · 묶음", api: "API · 순차", batch: "API · 묶음" };
  const labels = {
    new: "할인을 바로 시작",
    later: "할인을 늦게 시작",
    blind: "예약 할인 시작",
    delay: "요청마다 200ms 추가",
    cancel: "예약 취소",
    above: "배송비 포함 1원 초과",
  };
  const names = {
    base: "기본 조건",
    slow: "요청 지연만 추가",
    stress: "신호까지 늦춘 실험",
    negative: "알림을 보류할 상황",
  };
  const groups = { base: [], slow: [], stress: [], negative: [] };
  const armButtons = [...document.querySelectorAll("[data-mode]")];
  let selected = "batch";
  const current = () => data.cases[el("scenario").value];
  const pair = () => (selected.startsWith("html") ? ["html", "htmlbatch"] : ["api", "batch"]);
  const bucket = (key, row) =>
    !row.eligible ? "negative" : /^r\d+$/.test(key) ? "stress" : row.delay_ms ? "slow" : "base";
  const num = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 3 });
  const ms = (n) => num(n) + "ms";
  const time = (n) => (n / 1000).toFixed(3) + "초";
  function node(tag, text, cls) {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  }
  function margin(row, m) {
    if (row.deadline_ms == null || m.checked_ms == null) return "카트 확인 없음";
    const room = row.deadline_ms - m.checked_ms;
    return ms(Math.abs(room)) + (room < 0 ? " 초과" : " 여유");
  }
  function compare(row) {
    const [single, batch] = pair().map((k) => row.methods[k]);
    if (!row.eligible)
      return "알림을 보내면 안 되는 상황입니다. 두 방식이 카트와 화면 표시를 모두 생략했는지 확인하세요.";
    const intro = (selected.startsWith("html") ? "HTML" : "API") + "로 읽었을 때 ";
    if (single.checked_ms == null || batch.checked_ms == null)
      return intro + "두 방식 모두 카트 확인을 마친 경우에만 시차를 계산합니다.";
    const delta = single.checked_ms - batch.checked_ms;
    const pace =
      delta === 0
        ? "두 방식의 카트 확인 시각이 같았습니다."
        : "묶음이 순차보다 카트 확인을 " +
          ms(Math.abs(delta)) +
          (delta > 0 ? " 먼저" : " 늦게") +
          " 끝냈습니다.";
    const verdict =
      single.hit === batch.hit
        ? single.hit
          ? "두 방식 모두 표시했습니다."
          : "두 방식 모두 표시하지 못했습니다."
        : (single.hit ? "순차" : "묶음") + " 방식만 표시했습니다.";
    return intro + pace + " " + verdict;
  }
  function renderMatrix(row) {
    for (const button of armButtons) {
      const id = button.dataset.mode,
        m = row.methods[id];
      const verdict = m.hit
        ? "표시 성공"
        : !row.eligible
          ? "알림 보류"
          : m.state === "short"
            ? "시간 부족"
            : "표시 없음";
      const status = node("span", verdict, "tag " + (m.hit ? "hit" : row.eligible ? "miss" : "skip"));
      button.setAttribute("aria-pressed", String(id === selected));
      button.setAttribute("aria-label", methods[id] + ", " + verdict + ", " + margin(row, m));
      button.replaceChildren(
        status,
        node("b", margin(row, m), "margin"),
        node("small", "HTTP " + m.http + "회 · 카트 " + m.carts + "회"),
      );
    }
    el("pair").textContent = compare(row);
  }
  function renderTimes(row) {
    const m = row.methods[selected];
    el("selection").textContent = methods[selected] + " 진행 기록";
    const points = [
      ["저장 완료", row.saved_ms],
      ["신호 전달", row.release_ms],
      ["조회 예정", m.due_ms],
      ["작업 호출", m.dispatch_ms],
      ["실제 조회", m.second_ms],
      ["카트 확인", m.checked_ms],
      ["표시 요청", m.sent_ms],
      ["첫 화면", m.first_ms],
    ];
    el("times").replaceChildren();
    points.forEach(([stage, t], i) => {
      const prev = i ? points[i - 1][1] : null;
      const delta = t == null || prev == null ? null : t - prev;
      const status =
        t == null
          ? "empty"
          : i === 5 && row.deadline_ms != null
            ? t > row.deadline_ms
              ? "over"
              : "quote"
            : "";
      const li = node("li", undefined, status);
      li.append(
        node("b", stage),
        node("span", t == null ? "—" : time(t)),
        node("small", delta == null ? "—" : (delta > 0 ? "+" : "") + ms(delta)),
      );
      el("times").append(li);
    });
    const info = row.deadline_ms == null ? "" : "카트 마감 " + time(row.deadline_ms) + " · ";
    let message = "유효한 화면을 확인하지 못했습니다.";
    if (m.hit) message = "종료 " + time(m.left_ms) + " 전부터 " + time(m.visible_ms) + " 표시했습니다.";
    else if (!row.eligible)
      message =
        row.start == null
          ? "예약을 취소했습니다. 신호와 알림이 없어야 합니다."
          : "배송비를 합치면 100,001원입니다. 알림을 보내지 않습니다.";
    else if (m.state === "short") message = "할인 중에 카트를 확인했지만 표시할 시간이 부족했습니다.";
    else if (m.checked_ms == null) message = "마지막 조회 뒤 카트 확인까지 이어지지 않았습니다.";
    el("conclusion").textContent = info + message;
  }
  function renderCosts() {
    const group = el("group").value;
    const rows =
      group === "all" ? entries : group === "single" ? [[el("scenario").value, current()]] : groups[group];
    const summary = {};
    el("groupNote").textContent =
      group === "all"
        ? "전체 비용만 합쳤습니다. 지연 조건을 섞은 성공률은 표시하지 않습니다."
        : group === "stress"
          ? "각각 다른 지연을 한 번씩 설정했습니다. 실제 매장 발생률로 해석할 수 없습니다."
          : "선택한 " + rows.length + "건의 합계입니다. 방식별로 화면 표시와 매장 요청을 함께 확인하세요.";
    el("costs").replaceChildren();
    for (const [id, name] of Object.entries(methods)) {
      const counts = {};
      for (const key of ["hit", "http", "carts", "callbacks", "sql", "cpu_us", "bytes"]) {
        counts[key] = rows.reduce((n, [, row]) => n + Number(row.methods[id][key]), 0);
      }
      summary[id] = counts;
      const card = node("div", undefined, "cost" + (selected === id ? " selected" : ""));
      card.dataset.arm = id;
      const title =
        group === "all" ? "카트 " + counts.carts + "회" : "표시 " + counts.hit + " / " + rows.length + "건";
      const dl = node("dl");
      const values = [
        ["http", "HTTP", num(counts.http) + "회"],
        ["callbacks", "REST", num(counts.callbacks) + "회"],
        ["sql", "SQL", num(counts.sql) + "회"],
        ["cpu_us", "CPU", ms(counts.cpu_us / 1000)],
        ["bytes", "응답", num(counts.bytes) + " B"],
      ];
      for (const [key, label, value] of values) {
        const line = node("div");
        line.append(node("dt", label), node("dd", value, key));
        dl.append(line);
      }
      card.append(node("b", name), node("strong", title), dl);
      el("costs").append(card);
    }
    const batched = selected === "batch" || selected === "htmlbatch";
    const [first, second] =
      el("factor").value === "cart" ? pair() : batched ? ["htmlbatch", "batch"] : ["html", "api"];
    const [a, b] = [summary[first], summary[second]];
    function change(value, unit) {
      return value === 0 ? "같음" : num(Math.abs(value)) + unit + (value < 0 ? " 감소" : " 증가");
    }
    el("contrastTitle").textContent = methods[first] + "　→　" + methods[second];
    el("trade").textContent =
      "HTTP " +
      change(b.http - a.http, "회") +
      ", 내부 REST " +
      change(b.callbacks - a.callbacks, "회") +
      ", SQL " +
      change(b.sql - a.sql, "회") +
      ", PHP CPU " +
      change((b.cpu_us - a.cpu_us) / 1000, "ms") +
      ", 응답 본문 " +
      change(b.bytes - a.bytes, " B");
    const gaps = [];
    let gain = 0,
      loss = 0;
    for (const [, r] of rows) {
      const x = r.methods[first],
        y = r.methods[second];
      if (x.hit && y.hit) gaps.push(x.first_ms - y.first_ms);
      if (!x.hit && y.hit) gain++;
      if (x.hit && !y.hit) loss++;
    }
    el("paired").hidden = group === "all" || !rows.some(([, r]) => r.eligible);
    let insight = "추가로 표시 " + gain + "건 · 반대로 놓침 " + loss + "건";
    if (gaps.length) {
      gaps.sort((x, y) => x - y);
      const mid = Math.floor(gaps.length / 2);
      const median = gaps.length % 2 ? gaps[mid] : (gaps[mid - 1] + gaps[mid]) / 2;
      const pace = median === 0 ? "시간 차이 없음" : ms(Math.abs(median)) + (median > 0 ? " 빠름" : " 늦음");
      insight += " · 함께 표시한 " + gaps.length + "건의 첫 화면 차이 중앙값은 변경 후 " + pace;
    }
    el("paired").textContent = el("paired").hidden ? "" : insight;
  }
  function draw() {
    const key = el("scenario").value,
      row = current(),
      type = bucket(key, row);
    el("condition").classList.toggle("stress", type === "stress");
    el("budget").textContent =
      row.deadline_ms == null
        ? row.start == null
          ? "할인 없음"
          : "알림 상한 초과"
        : "신호부터 카트 마감까지 " + ms(row.deadline_ms - row.release_ms);
    el("explain").textContent =
      (type === "stress" ? "신호 지연 실험 · " : "") +
      (row.delay_ms ? "요청마다 " + ms(row.delay_ms) + " 추가" : "추가 지연 없음") +
      (row.start == null ? "" : " · 할인 " + row.start + "~" + (row.start + 10) + "초");
    for (const entry of el("stress").children)
      entry.setAttribute("aria-pressed", String(entry.dataset.case === key));
    renderMatrix(row);
    renderTimes(row);
    renderCosts();
  }
  for (const [key, row] of entries) groups[bucket(key, row)].push([key, row]);
  el("group").add(new Option("지금 선택한 상황", "single"));
  for (const [key, title] of Object.entries(names)) {
    if (!groups[key].length) continue;
    const group = node("optgroup");
    group.label = title;
    for (const [id] of groups[key])
      group.append(
        new Option(key === "stress" ? "늦은 신호 · 마감 " + id.slice(1) + "ms 전" : (labels[id] ?? id), id),
      );
    el("scenario").append(group);
    el("group").add(new Option(title + " · " + groups[key].length + "건", key));
  }
  el("group").add(new Option("전체 " + entries.length + "건의 비용만", "all"));
  for (const [key, row] of groups.stress) {
    const hits = Object.values(row.methods).filter((m) => m.hit).length;
    const b = node("button", key.slice(1) + "ms");
    b.type = "button";
    b.dataset.case = key;
    b.append(node("small", hits + " / 4 표시"));
    b.addEventListener("click", () => {
      el("scenario").value = key;
      el("group").value = "single";
      draw();
      el("scenario").focus();
      el("trial").scrollIntoView();
    });
    el("stress").append(b);
  }
  el("stressBox").hidden = !groups.stress.length;
  for (const b of armButtons)
    b.addEventListener("click", () => {
      selected = b.dataset.mode;
      draw();
    });
  el("scenario").addEventListener("change", () => {
    el("group").value = "single";
    draw();
  });
  el("group").addEventListener("change", renderCosts);
  el("factor").addEventListener("change", renderCosts);
  el("sha").textContent = data.kit;
  el("download").addEventListener("click", () => {
    const bytes = Uint8Array.from(atob(el("archive").textContent), (c) => c.charCodeAt(0));
    const link = node("a");
    link.download = "OfferWatch-Swift.zip";
    link.href = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  });
  if (data.cases.delay) el("scenario").value = "delay";
  draw();

  function setupBeacon() {
    const reports = {
      first: JSON.parse(el("beaconData").textContent),
      review: JSON.parse(el("beaconReview").textContent),
    };
    const firstModes = {
      push: "상품 신호만",
      html: "가격 HTML",
      product: "상품 변경 번호",
      text: "상품·배송 변경 번호 HTML",
      both: "상품·배송 변경 번호 JSON",
    };
    const reviewModes = {
      push: firstModes.push,
      both: firstModes.both,
      direct: "매번 조건 조회",
      select: "선택 조회",
      combined: "선택 조회 + 신호",
    };
    let active = "first";
    const changes = {
      none: "그대로",
      price: "상품가 +1원",
      reset: "할인 취소",
      shipping: "배송비 +1,500원",
      same: "같은 가격 재저장",
      back: "가격 인상 후 복원",
      stop: "사용자가 중지",
      stock: "품절",
    };
    const choices = el("beaconCase"),
      metric = el("beaconMetric");
    for (const [phase, title] of [
      ["before", "카트 응답 후 · 표시 전"],
      ["during", "표시 중"],
    ]) {
      const group = node("optgroup");
      group.label = title;
      for (const [id, row] of Object.entries(reports.first.cases)) {
        if (row.phase !== phase) continue;
        const signal = row.change === "price" ? (row.push ? " · 수신" : " · 유실") : "";
        const label =
          (phase === "before" ? "표시 전" : "표시 중") +
          " · " +
          changes[row.change] +
          signal +
          (row.outage ? " · 장애" : "");
        group.append(new Option(label, id));
        if (phase === "during" && row.change === "shipping") group.lastChild.selected = true;
      }
      choices.append(group);
    }
    function explain(row, modes) {
      const phase = row.phase === "before" ? "카트 응답 뒤 표시 전" : "알림 표시 중";
      let signal;
      if (row.change === "stop") signal = "사용자가 중지를 요청해 모두 직접 전달받았습니다.";
      else if (row.change === "shipping") signal = "배송비 변경은 상품 신호에 포함되지 않습니다.";
      else if (row.change === "none") signal = "매장 조건은 그대로입니다.";
      else signal = row.push ? "상품 신호가 도착했습니다." : "상품 신호를 받지 못했습니다.";
      const outage = row.outage ? " 변경 번호를 읽을 때 오류가 발생했습니다." : "";
      const verdict = row.valid ? "기존 알림 유효" : "기존 알림 중단 필요";
      el("beaconNote").replaceChildren(
        node("b", phase + " · " + changes[row.change] + " → " + verdict),
        node("small", signal + outage),
      );
      for (const [id, m] of Object.entries(row.methods))
        for (const t of m.unknown_ms)
          el("beaconNote").append(
            node(
              "small",
              modes[id] +
                "에서 실험 시각 " +
                ms(t) +
                " 표본 하나는 판독할 수 없어 집계에서 제외했습니다. " +
                (t >= row.changed_ms
                  ? "이후 확인된 무효 표시 시간은 포함했습니다."
                  : "변경 완료는 " + ms(row.changed_ms) + "입니다."),
            ),
          );
    }
    const amounts = {
      stale_ms: ["무효", ms],
      valid_ms: ["유효", ms],
      http: ["추가 HTTP", (n) => num(n) + "회"],
      bytes: ["응답", (n) => num(n) + " B"],
      gap_ms: ["최대 관측 간격", ms],
    };
    function plot() {
      const { cases } = reports[active];
      const modes = active === "first" ? firstModes : reviewModes;
      const rows = Object.values(cases);
      const row = cases[choices.value];
      const key = metric.value;
      const max = Math.max(1, ...rows.flatMap((r) => Object.values(r.methods).map((m) => m[key])));
      explain(row, modes);
      el("beaconRows").replaceChildren();
      for (const [id, name] of Object.entries(modes)) {
        const m = row.methods[id];
        const line = node("div", undefined, "beaconRow");
        line.dataset.check = id;
        const label = node("div", undefined, "beaconName");
        const verdict = !m.shown
          ? "미표시"
          : m.stale_seen
            ? "무효 표시"
            : m.hit
              ? "3초 충족"
              : "표시 후 중단";
        label.append(
          node("b", name),
          node("span", verdict, "tag " + (m.stale_seen ? "miss" : m.hit ? "hit" : "skip")),
        );
        const track = node("div", undefined, "beaconTrack");
        track.setAttribute("aria-hidden", "true");
        const bar = node("div");
        bar.style.width = (100 * m[key]) / max + "%";
        track.append(bar);
        const info = node("small");
        for (const [field, [title, format]] of Object.entries(amounts)) {
          if (field !== key) info.append(node("span", title + " " + format(m[field]), field));
        }
        if (active === "review")
          info.append(node("span", "HTTP 중 조건 조회 " + num(m.probes) + "회", "probes"));
        line.append(label, track, node("strong", amounts[key][1](m[key]), key), info);
        el("beaconRows").append(line);
      }
      el("beaconRows").dataset.metric = key;
    }
    function showRound(round) {
      active = round;
      const { cases, totals } = reports[active];
      const rows = Object.values(cases);
      const first = active === "first";
      const modes = first ? firstModes : reviewModes;
      for (const button of el("beaconRounds").children)
        button.setAttribute("aria-pressed", String(button.dataset.round === active));
      el("beaconGuide").textContent = first
        ? "1차에서 변경 번호를 읽는 방식은 번호가 달라지거나 확인할 수 없으면 알림을 거둡니다. ‘같은 가격 재저장’을 고르고 두 시험을 번갈아 보세요."
        : "후속 확인에서는 번호가 달라지거나 확인에 실패할 때 공개 조건을 다시 읽는 ‘선택 조회’를 시험했습니다. 조건 조회는 추가 HTTP와 응답 크기에 이미 포함됩니다.";
      el("beaconTotals").replaceChildren();
      const valid = rows.filter((r) => r.valid),
        invalid = rows.filter((r) => !r.valid);
      el("beaconScope").textContent =
        (first ? "1차" : "후속 확인") +
        "에서 기존 알림이 유효한 " +
        valid.length +
        "건 중 3초를 채우지 못한 건수와 중단해야 할 " +
        invalid.length +
        "건 중 무효 표시가 한 번이라도 관측된 건수와 그 시간 합계입니다. 추가 요청은 전체 " +
        rows.length +
        "건에서 공통 카트를 뺀 합계입니다.";
      for (const [id, name] of Object.entries(modes)) {
        const tr = node("tr");
        const title = node("th", name);
        title.scope = "row";
        const sum = totals[id];
        const observation = node("td");
        observation.append(
          node("span", sum.stale_seen + " / " + invalid.length),
          node("br"),
          node("small", ms(sum.stale_ms)),
        );
        tr.dataset.check = id;
        tr.append(
          title,
          node("td", valid.length - sum.hit + " / " + valid.length),
          observation,
          node("td", num(sum.http) + "회"),
        );
        el("beaconTotals").append(tr);
      }
      el("beaconCompare").textContent = first
        ? "상품·배송 변경 번호 두 개를 똑같이 제공했을 때 전체 추가 응답 본문은 한글 HTML " +
          num(totals.text.bytes) +
          " B, JSON " +
          num(totals.both.bytes) +
          " B였습니다. 형식에 따라 알림이 더 정확하다고 단정할 수 없습니다."
        : "추가 요청 중 공개 조건을 읽은 횟수와 전체 응답 본문 크기입니다. " +
          ["direct", "select", "combined"]
            .map((id) => modes[id] + " " + num(totals[id].probes) + "회 (" + num(totals[id].bytes) + " B)")
            .join(", ") +
          ". 번호 확인과 조건 확인이 모두 필요하면 요청 수가 늘 수 있습니다. 이 결과는 시험한 16개 상황에 한정됩니다.";
      plot();
    }
    choices.addEventListener("change", plot);
    metric.addEventListener("change", plot);
    for (const button of el("beaconRounds").children)
      button.addEventListener("click", () => showRound(button.dataset.round));
    showRound("first");
  }
  setupBeacon();
})();
