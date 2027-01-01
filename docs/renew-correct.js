"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const records = window.CLEAR_RECORDS;
  const names = ["fixed", "any", "sku", "total", "full", "delta"];
  const rules = {
    fixed: [
      "원래 마감",
      "Original timeout",
      "처음 정한 표시 시간이 끝날 때까지 둡니다.",
      "Leave the alert until its original timeout.",
    ],
    any: [
      "매장 전체 변경",
      "Any store change",
      "매장에 변경이 하나라도 있으면 닫습니다.",
      "Dismiss on any store update.",
    ],
    sku: [
      "상품 번호",
      "Product ID",
      "재고가 있는 할인 목록에서 해당 상품 번호가 빠지면 닫습니다.",
      "Dismiss when the product ID drops out of the in-stock sale list.",
    ],
    total: [
      "상품과 총액",
      "Product and total",
      "상품 번호, SKU, 배송 포함 총액 중 하나라도 일치하지 않으면 닫습니다.",
      "Dismiss when no item matches the product ID, SKU and delivered total.",
    ],
    full: [
      "전체 할인 목록",
      "Full bulletin",
      "전체 목록을 대조합니다. 가격이나 재고가 조건을 벗어나면 닫고, 마감이 앞당겨지면 표시도 줄입니다.",
      "Compare the full list. Dismiss on a price or availability mismatch and shorten the display if the sale ends sooner.",
    ],
    delta: [
      "정정 목록",
      "Corrections only",
      "정정된 상품 번호와 새 마감을 읽습니다. 0은 즉시 닫기이며 빈 목록이면 원래 마감을 유지합니다.",
      "Read affected IDs and revised deadlines. Zero means close now. An empty list keeps the original timeout.",
    ],
  };
  const changes = {
    reprice: [
      "배송 포함 합계가 100,001원이 됐습니다",
      "The delivered price rose to ₩100,001",
    ],
    cancel: ["판매자가 할인을 취소했습니다", "The seller cancelled the sale"],
    sold: ["관심 상품이 품절됐습니다", "The watched item sold out"],
    cut: [
      "판매자가 마감을 앞당겼습니다",
      "The seller moved the deadline forward",
    ],
    other: ["다른 상품만 바뀌었습니다", "Only another product changed"],
    same: [
      "재고 수량이 바뀌어도 구매할 수 있습니다",
      "The stock count changed. The item is still available.",
    ],
  };
  const translatable = [...document.querySelectorAll("[data-en]")].map(
    (node) => [node, node.textContent.trim()],
  );
  const params = new URLSearchParams(location.search);
  let en = params.get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const fmt = (x) => x.toLocaleString("en-US");
  const ms = (n) => fmt(n) + " ms";
  const signed = (x) => (x > 0 ? "+" : "") + ms(x);
  const buttons = [...document.querySelectorAll("[data-case], [data-run]")];
  let entry,
    min,
    max,
    animation = null;
  const tracks = new Map();
  const clock = $("clock");

  function node(tag, text, name) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (name) element.className = name;
    return element;
  }
  function percent(time) {
    return ((time - min) * 100) / (max - min) + "%";
  }
  function segment(parent, tag, attrs) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs))
      element.setAttribute(key, value);
    parent.append(element);
    return element;
  }
  function track(name) {
    const { first, last, blank, bytes } = entry.lanes[name];
    const [ko, enLabel, why, reason] = rules[name];
    const row = node("li", "", "lane");
    row.dataset.rule = name;
    const title = node("strong", t(ko, enLabel));
    const label = node("span", "", "phase");
    const line = segment(row, "svg", {
      width: "100%",
      height: 26,
      "aria-hidden": "true",
    });
    const rule = (x1, x2, y1, y2, cls) =>
      segment(line, "line", {
        x1: percent(x1),
        x2: percent(x2),
        y1,
        y2,
        class: cls,
      });
    rule(min, max, 13, 13, "under");
    rule(first, Math.min(last, entry.valid), 13, 13, "good");
    if (last > entry.valid) rule(entry.valid, last, 13, 13, "stale");
    rule(last, blank, 13, 13, "gap");
    rule(0, 0, 0, 26, "zero");
    if (entry.valid > 0 && entry.valid < entry.end)
      rule(entry.valid, entry.valid, 0, 26, "cut");
    segment(line, "circle", {
      cx: percent(blank),
      cy: 13,
      r: 4,
      class: "blank",
    });
    tracks.set(name, { label, marker: rule(min, min, 0, 26, "needle") });
    const samples = node("span", "", "samples");
    samples.append(node("b", fmt(last)), node("span", " / "), fmt(blank));
    row.prepend(title);
    row.append(samples, label);
    $("rows").append(row);
    const detail = node("li", "");
    detail.append(node("strong", t(ko, enLabel)), node("p", t(why, reason)));
    detail.append(
      node(
        "p",
        [
          t("첫 표시 ", "First shown ") + signed(first),
          t("마지막 표시 ", "Last seen ") + signed(last),
          t("첫 빈 화면 ", "First blank ") + signed(blank),
          t("갱신 신호 ", "Update ") + fmt(bytes) + " B",
        ].join(" · "),
        "values",
      ),
    );
    $("details").append(detail);
  }

  function locate(at) {
    clock.value = at;
    const position = percent(at);
    $("stamp").textContent = signed(at);
    const phase =
      at < 0
        ? t("변경 공개 전", "Before the update")
        : at >= entry.valid
          ? t("기존 가격을 알릴 수 없음", "Original offer no longer valid")
          : t("기존 할인 유효", "Original offer still valid");
    $("phase").textContent = phase;
    clock.setAttribute("aria-valuetext", signed(at) + " · " + phase);
    for (const [name, { marker, label }] of tracks) {
      const { first, last, blank } = entry.lanes[name];
      marker.setAttribute("x1", position);
      marker.setAttribute("x2", position);
      const state =
        at < first
          ? "before"
          : at <= last
            ? at < entry.valid
              ? "valid"
              : "invalid"
            : at < blank
              ? "gap"
              : "blank";
      if (label.dataset.state === state) continue;
      label.dataset.state = state;
      label.textContent = {
        before: t("첫 표시 전", "Before alert"),
        valid: t("유효 구간", "Valid"),
        invalid: t("불일치 구간", "Outdated"),
        gap: t("표본 사이", "Sample gap"),
        blank: t("빈 화면 확인", "Cleared"),
      }[state];
    }
  }
  function playback(active) {
    if (animation !== null) cancelAnimationFrame(animation);
    animation = null;
    $("play").setAttribute("aria-pressed", String(active));
    $("play").textContent = active
      ? t("일시 정지", "Pause")
      : t("처음부터 재생", "Replay");
    if (!active) return;
    const start = performance.now();
    function frame(now) {
      const at = Math.max(min, Math.min(max, min + Math.round(now - start)));
      locate(at);
      if (at === max) playback(false);
      else animation = requestAnimationFrame(frame);
    }
    animation = requestAnimationFrame(frame);
  }
  function show(next, time) {
    playback(false);
    entry = next;
    const { lanes, valid, end } = entry;
    min = Math.min(...names.map((n) => lanes[n].first));
    max = Math.max(end, ...names.map((n) => lanes[n].blank));
    clock.min = min;
    clock.max = max;
    for (const b of buttons)
      b.setAttribute(
        "aria-pressed",
        String(
          b.dataset.run
            ? entry.run === b.dataset.run
            : entry.case === b.dataset.case,
        ),
      );
    $("change").textContent = t(...changes[entry.case]);
    $("contrast").textContent =
      valid === end
        ? t(
            `할인은 계속 유효했습니다. 매장 변경마다 알림을 닫으면 ${signed(lanes.any.blank)}에 이미 빈 화면이었습니다. 정정 목록을 읽으면 ${signed(lanes.delta.last)}까지 알림이 보였습니다.`,
            `The sale stayed valid. Dismissing on every change left a blank screen by ${signed(lanes.any.blank)}. With corrections only, the alert remained visible through ${signed(lanes.delta.last)}.`,
          )
        : t(
            `빈 화면을 처음 확인한 시각은 원래 마감을 따르면 공개 후 ${ms(lanes.fixed.blank)}, 정정 목록을 받으면 공개 후 ${ms(lanes.delta.blank)}였습니다.`,
            `After publication, the first blank screen was recorded at ${signed(lanes.fixed.blank)} with the original timeout and ${signed(lanes.delta.blank)} with corrections only.`,
          );
    const publish = ms(entry.publish_ms);
    const elapsed = ms(entry.publish_ms + lanes.delta.blank);
    $("latency").textContent =
      valid === 0
        ? t(
            `정정 목록 기준 · 저장 요청부터 공개까지 ${publish} · 요청부터 빈 화면 확인까지 총 ${elapsed}`,
            `Corrections only · ${publish} from save request to publication · ${elapsed} from request to first blank screen`,
          )
        : t(
            `저장 요청부터 공개까지 ${publish} · 공개 후 기존 할인 유효 시간 ${ms(valid)}`,
            `${publish} from save request to publication · ${ms(valid)} of sale time left at publication`,
          );
    $("bounds").textContent = [
      t("원래 마감 ", "Original deadline ") + signed(end),
      t("기존 조건 종료 ", "Original terms end ") + signed(valid),
      t(
        "파란 선은 변경 공개, 보라색 선은 선택 시점입니다.",
        "Blue marks the store update. Purple marks the selected time.",
      ),
    ].join(" · ");
    $("rows").replaceChildren();
    $("details").replaceChildren();
    tracks.clear();
    for (const k of names) track(k);
    locate(
      time ?? Math.min(max, valid === end ? Math.floor(end / 2) : valid + 100),
    );
  }
  function language() {
    document.documentElement.lang = t("ko", "en");
    document.title =
      t("할인 알림은 언제 사라질까요?", "When does the alert disappear?") +
      " — OfferWatch";
    for (const [el, original] of translatable)
      el.textContent = t(original, el.dataset.en);
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("scenarios").setAttribute("aria-label", t("매장 변경", "Store update"));
    $("stores").setAttribute("aria-label", t("매장", "Store"));
    $("home").href = "./index.html" + t("", "?lang=en");
    $("lab").href = $("home").href + "#evidence";
  }
  $("language").onclick = () => {
    en = !en;
    language();
    if (entry) show(entry, Number(clock.value));
  };
  language();
  if (
    !Array.isArray(records) ||
    !["first", "repeat"].every((run) =>
      Object.keys(changes).every((c) =>
        records.some((r) => r.case === c && r.run === run),
      ),
    )
  ) {
    $("missing").hidden = false;
    return;
  }
  const select = (c, run) => records.find((r) => r.case === c && r.run === run);
  for (const b of buttons)
    b.onclick = () =>
      show(select(b.dataset.case || entry.case, b.dataset.run || entry.run));
  $("play").onclick = () => playback(animation === null);
  clock.oninput = () => {
    playback(false);
    locate(Number(clock.value));
  };
  $("study").hidden = false;
  show(
    select(params.get("case"), params.get("run") || "first") ||
      select("reprice", "first"),
  );
})();
