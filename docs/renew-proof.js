"use strict";
(() => {
  const data = window.OFFERWATCH_PROOF;
  if (!data?.rows?.length) return;
  const $ = (id) => document.getElementById("proof" + id);
  const t = (ko, en) => (document.documentElement.lang === "ko" ? ko : en);
  const cases = {
    replay: ["같은 응답 반복 · 1원 인상", "Replayed message · +₩1"],
    queue: ["지연 누적 · 1원 인상", "Growing delay · +₩1"],
    silent: ["모든 연결 중단 · 1원 인상", "Total outage · +₩1"],
    live: ["정상 중계 · 1원 인상", "Live relay · +₩1"],
    stable: ["정상 중계 · 가격 유지", "Live relay · same price"],
    brief: ["짧은 중단 · 가격 유지", "Brief gap · same price"],
    held: ["같은 응답 반복 · 가격 유지", "Replayed message · same price"],
    other: ["다른 상품만 변경", "Other item changed"],
  };
  const methods = {
    end: ["원래 마감", "Original expiry"],
    arrival: ["모든 응답 수신", "Any arrival"],
    advancing: ["새 시각 수신", "New timestamp"],
    html: ["매장 시각 · HTML", "Store time · HTML"],
    json: ["매장 시각 · JSON", "Store time · JSON"],
    direct: ["매장 직접 확인", "Direct snapshot"],
  };
  const chooser = $("Case"),
    clock = $("Clock"),
    play = $("Play");
  for (const value of Object.keys(cases)) chooser.add(new Option("", value));
  let record,
    axis,
    lanes,
    frame = null;
  function create(tag, text) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  }
  function stroke(track, name, width) {
    const line = document.createElementNS(track.namespaceURI, "line");
    line.setAttribute("class", name);
    line.setAttribute("stroke-width", width);
    line.setAttribute("vector-effect", "non-scaling-stroke");
    if (name === "stop" || name === "cursor") {
      line.setAttribute("y1", name === "stop" ? -6 : -10);
      line.setAttribute("y2", name === "stop" ? 6 : 10);
    }
    track.append(line);
    return (start, end) => {
      line.setAttribute("x1", (1000 * start) / axis);
      line.setAttribute("x2", (1000 * end) / axis);
    };
  }
  function lane(name, label) {
    const values = record.lanes[name];
    const { first, last, blank } = values;
    const tr = create("tr"),
      heading = create("th", label);
    heading.scope = "row";
    tr.append(
      heading,
      ...[first, last, blank, values.bytes].map((v) => create("td", v)),
    );
    $("Readings").append(tr);

    const item = create("li"),
      status = create("span");
    item.dataset.lane = name;
    const track = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    track.setAttribute("viewBox", "0 -10 1000 20");
    track.setAttribute("preserveAspectRatio", "none");
    track.setAttribute("aria-hidden", "true");
    stroke(track, "base", 8)(0, axis);
    const fresh = stroke(track, "fresh", 8),
      old = stroke(track, "old", 8);
    const gap = stroke(track, "gap", 2),
      stop = stroke(track, "stop", 3);
    const cursor = stroke(track, "cursor", 1.5);
    item.append(create("b", label), track, status);
    $("Lanes").append(item);
    const rise = record.change ?? Infinity;
    return (time) => {
      const until = Math.min(time, last);
      fresh(first, Math.max(first, Math.min(until, rise)));
      const changed = Math.max(first, Math.min(last, rise));
      old(changed, Math.max(changed, until));
      gap(last, Math.max(last, Math.min(blank, time)));
      stop(blank, blank);
      cursor(time, time);
      const phase =
        time >= blank
          ? "blank"
          : time > last
            ? "gap"
            : time < first
              ? "before"
              : time >= rise
                ? "old"
                : "fresh";
      if (item.dataset.phase === phase) return;
      item.dataset.phase = phase;
      status.textContent = {
        blank: blank + " ms",
        gap: t("판독 사이", "Between reads"),
        before: t("관측 전", "Before first"),
        old: t("옛 금액 구간", "Old price span"),
        fresh: t("표시 구간", "Price span"),
      }[phase];
    };
  }
  function finding() {
    const { arrival, json } = record.lanes;
    if (record.change !== null) {
      const last = (item) =>
        item.last < record.change
          ? t("인상 후 관측 없음", "no sample after the rise")
          : "+" + (item.last - record.change) + " ms";
      return t(
        "가격 인상을 기준으로 옛 금액을 마지막으로 확인한 시점을 비교했습니다. 수신 시각 기준은 " +
          last(arrival) +
          ", 매장 시각(JSON) 기준은 " +
          last(json) +
          "입니다.",
        "The last old-price sample relative to the price rise was " +
          last(arrival) +
          " using arrival time and " +
          last(json) +
          " using store time (JSON).",
      );
    }
    const early = (item) => record.end - item.blank + " ms";
    return t(
      "관심 상품의 가격은 그대로였습니다. 수신 시각 기준은 마감 " +
        early(arrival) +
        " 전, 매장 시각(JSON) 기준은 마감 " +
        early(json) +
        " 전에 처음 빈 화면을 확인했습니다.",
      "The price stayed valid. The first blank appeared " +
        early(arrival) +
        " before expiry using arrival time and " +
        early(json) +
        " before expiry using store time (JSON).",
    );
  }
  function seek(time) {
    clock.value = time;
    $("Time").textContent = time + " ms";
    for (const display of lanes) display(time);
  }
  function button() {
    play.textContent =
      frame === null ? t("▶ 재생", "▶ Play") : t("Ⅱ 정지", "Ⅱ Pause");
  }
  function pause() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    button();
  }
  function renderProbes() {
    const result = data.probes.find(
      (row) => row.run === record.run && row.case === record.case,
    );
    const change =
      result.change === null
        ? t("가격 유지", "unchanged price")
        : t("가격 인상 ", "price rise at ") + result.change + " ms";
    $("Trial").textContent =
      t("후속 실험 · 매장 ", "Follow-up · Store ") +
      (record.run === "first" ? 1 : 2) +
      " · " +
      t(...cases[result.case]) +
      " · " +
      change +
      t(
        ". 빈 화면은 행사 시작부터 잰 시간입니다. 단절로 차단된 시도는 GET에서 제외합니다.",
        ". Blank times start at sale opening. Blocked attempts are excluded from GETs.",
      );
    $("Probes").replaceChildren();
    for (const [key, ko, en] of [
      ["json", "중계만", "Relay only"],
      ["once", "한 번 보강", "One check"],
      ["probe", "필요할 때마다", "As needed"],
      ["poll", "주기 조회", "Periodic"],
    ]) {
      const lane = result.lanes[key];
      const tr = create("tr"),
        th = create("th", t(ko, en));
      th.scope = "row";
      tr.dataset.method = key;
      tr.append(
        th,
        create("td", lane.http_count),
        create("td", lane.blank),
        create("td", result.change === null ? "—" : lane.blank - result.change),
      );
      $("Probes").append(tr);
    }
  }
  function render(reset) {
    pause();
    for (const option of chooser.options)
      option.textContent = t(...cases[option.value]);
    clock.setAttribute(
      "aria-label",
      t("행사 시작 후 밀리초", "Milliseconds from sale opening"),
    );
    record = data.rows.find(
      (r) => r.case === chooser.value && r.run === $("Run").value,
    );
    axis = Math.max(
      record.end,
      ...Object.values(record.lanes).map((v) => v.blank),
    );
    clock.max = axis;
    $("Event").textContent =
      record.change === null
        ? t("₩100,000 유지", "₩100,000 unchanged")
        : "₩100,000 → ₩100,001 · " + record.change + " ms";
    $("Lanes").replaceChildren();
    $("Readings").replaceChildren();
    lanes = Object.entries(methods).map(([key, names]) =>
      lane(key, t(...names)),
    );
    $("Finding").textContent = finding();
    renderProbes();
    $("Rules").textContent = t(
      "기본 방식은 정정을 받지 못하면 원래 마감(" +
        record.end +
        " ms)을 따릅니다. 나머지는 " +
        data.ttl +
        " ms씩 표시합니다. 수신 기준은 응답이 올 때마다, 또는 확인 시각이 더 최신인 경우에만 수신 시각부터 셉니다. HTML과 JSON은 매장이 기록한 확인 시각부터 셉니다. 직접 확인은 중계 없이 매장에서 전체 가격표를 받고 같은 시각 기준을 씁니다. 전송 주기는 " +
        data.period +
        " ms입니다.",
      "Without a correction, the original expiry is " +
        record.end +
        " ms. Other methods allow " +
        data.ttl +
        " ms from each arrival, from the arrival of a newer timestamp only, or from the store’s check time (HTML or JSON). Direct snapshots use the store’s time and full listing without the relay. The send interval is " +
        data.period +
        " ms.",
    );
    seek(reset ? axis : Number(clock.value));
  }
  play.addEventListener("click", () => {
    if (frame !== null) return pause();
    const start =
      performance.now() -
      (Number(clock.value) === axis ? 0 : Number(clock.value));
    function step(now) {
      const current = Math.min(axis, Math.max(0, Math.round(now - start)));
      seek(current);
      if (current >= axis) pause();
      else frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
    button();
  });
  clock.addEventListener("input", () => {
    pause();
    seek(Number(clock.value));
  });
  for (const field of [chooser, $("Run")])
    field.addEventListener("change", () => render(true));
  new MutationObserver(() => render(false)).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ["lang"],
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) pause();
  });
  render(true);
  $("").hidden = false;
})();
