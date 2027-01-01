"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  let en = params.get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const translated = [...document.querySelectorAll("[data-en]")].map((el) => [
    el,
    el.textContent.trim(),
  ]);
  const seconds = (n) => "+" + n + t("초", " s");
  const won = (n) => "₩" + n.toLocaleString("en-US");
  const choices = {
    same: ["A와 동일", "Same as A"],
    cancel: ["할인 취소", "Sale cancelled"],
    reprice: ["가격 +1원", "Price +₩1"],
    cut: ["마감 +5초", "End +5 s"],
    eight: ["마감 +8초", "End +8 s"],
    extend: ["마감 +15초", "End +15 s"],
    other: ["CL-02 할인 확대", "CL-02 price cut"],
  };
  const scenarios = {
    cancel: ["cancel", "same"],
    reprice: ["reprice", "same"],
    cut: ["cut", "extend"],
    other: ["other", "other"],
  };
  const buttons = document.querySelectorAll("[data-case]");
  const selects = [$("missed"), $("current")];
  const start = 1800000000;
  const originalEnd = start + 10;

  // These fixed fixtures are the only input. All timestamps in a bulletin are seconds.
  function bulletin(key, index) {
    const price = key === "reprice" ? 95001 : 95000;
    const other = key === "other" ? 39000 : 40000;
    const end = start + ({ cut: 5, eight: 8, extend: 15 }[key] ?? 10);
    const items =
      key === "cancel"
        ? []
        : [
            [10, "CL-01", 120000, price, 5000, true, price, start, end],
            [11, "CL-02", 50000, other, 0, true, other, start, originalEnd],
          ];
    return [
      index + 1,
      { v: 1, at: start + index, items, more: false, next: null },
    ];
  }
  function sample() {
    const revisions = ["same", ...selects.map((el) => el.value)].map(bulletin);
    return {
      store: "shop.example",
      revisions,
      active: revisions[0][1].items[0],
      now_ms: revisions[2][1].at * 1000 + 100,
    };
  }

  // Only price, presence and end change for CL-01 in these examples.
  // An addition has no previous quote to correct.
  function correction(previous, next) {
    if (!previous) return null;
    if (!next || previous[3] !== next[3]) return 0;
    return next[8] < previous[8] ? next[8] : null;
  }
  function mark(cut) {
    if (cut === null) return "—";
    return cut === 0 ? "0" : seconds(cut - start);
  }
  function node(tag, text, name) {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = name;
    return el;
  }
  function snapshot([revision, { items, at }]) {
    const [first, second] = items;
    const card = node("li", "", "offer");
    card.dataset.stage = revision === 2 ? "missed" : "seen";
    card.append(
      node("span", "ABC"[revision - 1] + " · " + seconds(at - start), "time"),
      node("span", "CL-01", "sku"),
      node(
        "strong",
        first ? won(first[3] + first[4]) : t("취소", "Off sale"),
        "total",
      ),
      node(
        "span",
        first ? t("마감 ", "Ends ") + seconds(first[8] - start) : "—",
        "end",
      ),
      node(
        "span",
        "CL-02 " + (second ? won(second[3] + second[4]) : "—"),
        "note",
      ),
    );
    return card;
  }

  function outcome(end) {
    return {
      decision: end === 0 ? "close" : end === originalEnd ? "keep" : "shorten",
      until_ms: end * 1000,
    };
  }

  function decision(rule, title, trace, end, reference) {
    const row = node("li", "", "decision");
    const reason = node("div", "", "reason");
    const result = outcome(end);
    row.dataset.rule = rule;
    row.dataset.match = String(end === reference);
    row.dataset.untilMs = String(result.until_ms);
    row.dataset.result = result.decision;
    const label =
      result.decision === "close"
        ? t("즉시 닫기", "Close now")
        : (result.decision === "keep"
            ? t("유지 ", "Keep to ")
            : t("단축 ", "Cut to ")) + mark(end);
    const name = node("strong", title, "rule");
    if (end !== reference)
      name.append(
        node("span", t("전체 기록과 다름", "Differs from replay"), "mismatch"),
      );
    reason.append(name, node("span", trace, "trace"));
    row.append(reason, node("span", label, "status"));
    return row;
  }

  function explain(a, b, c, result) {
    if (!b && c && c[3] !== a[3])
      return t(
        "B에서 취소됐다가 C에서 가격이 바뀌어 돌아왔습니다. B→C에는 기존 상품 정정이 없지만, A→C는 가격 변경을 발견해 닫습니다.",
        "The sale returned at a different price. B→C has no prior listing to correct. A→C detects the price change and closes the alert.",
      );
    if (!b && c && !result)
      return t(
        "B에서 취소된 할인이 C에 다시 나타났습니다. B→C는 새로 추가된 상품에 정정을 보내지 않고, A→C는 중간 취소를 놓칩니다. 기존 알림은 닫아야 합니다.",
        "C brought back a sale cancelled at B. B→C sends no correction for a new listing. A→C misses the cancellation. Close the original alert.",
      );
    if (b && b[3] !== a[3] && c && c[3] === a[3])
      return t(
        "가격이 1원 올랐다가 돌아왔습니다. B→C는 가격이 내려가서 닫지만 A→C는 인상을 놓칩니다. B에서 무효가 된 알림을 되살릴 수 없습니다.",
        "The price rose ₩1 and returned. B→C closes on the price drop. A→C misses the increase. The alert lost validity at B and cannot be revived.",
      );
    if (!result)
      return t(
        "취소 또는 가격 변경으로 기존 알림이 무효가 됐습니다. 0은 마감 단축보다 우선합니다.",
        "A cancellation or price change invalidated the original alert. A zero overrides any deadline cut.",
      );
    if (result < originalEnd)
      return t(
        "가장 이른 마감은 " +
          mark(result) +
          "입니다. 이후 행사가 연장돼도 기존 알림의 표시 시간은 늘어나지 않습니다.",
        "The earliest cutoff is " +
          mark(result) +
          ". A later extension cannot lengthen this alert.",
      );
    return t(
      "CL-01의 원래 마감 +10초를 유지합니다. 다른 상품의 변경이나 행사 연장은 이 알림의 표시 시간을 바꾸지 않습니다.",
      "Keep the original +10 s cutoff for CL-01. Changes to another item or an extension cannot change this alert’s lifetime.",
    );
  }

  function render() {
    for (const button of buttons) {
      const pair = scenarios[button.dataset.case];
      button.setAttribute(
        "aria-pressed",
        String(selects.every((el, i) => el.value === pair[i])),
      );
    }
    const { revisions } = sample();
    $("offers").replaceChildren(...revisions.map(snapshot));
    const [a, b, c] = revisions.map(([, page]) => page.items[0]);
    const ab = correction(a, b),
      bc = correction(b, c),
      ac = correction(a, c);
    // Replay checks the original quote against both snapshots. Fold uses adjacent changes.
    const limit = (...cuts) =>
      Math.min(originalEnd, ...cuts.filter((n) => n !== null));
    const replay = limit(ab, ac);
    const folded = limit(ab, bc);
    const trace = (from, to, cut) => from + "→" + to + "  " + mark(cut);
    $("decisions").replaceChildren(
      decision(
        "last",
        t("마지막 변경만", "Last change only"),
        trace("B", "C", bc),
        limit(bc),
        replay,
      ),
      decision(
        "latest",
        t("처음과 현재만", "Endpoints only"),
        trace("A", "C", ac),
        limit(ac),
        replay,
      ),
      decision(
        "replay",
        t("모든 기록 대조", "Full replay"),
        trace("A", "B", ab) + "  ·  " + trace("A", "C", ac),
        replay,
        replay,
      ),
      decision(
        "folded",
        t("두 정정을 합쳐 적용", "Merged corrections"),
        trace("A", "B", ab) + "  ·  " + trace("B", "C", bc),
        folded,
        replay,
      ),
    );
    $("insight").textContent = explain(a, b, c, folded);
    $("prediction").textContent = JSON.stringify(outcome(folded));
  }
  function language() {
    document.documentElement.lang = t("ko", "en");
    document.title =
      t("놓친 할인 변경 복구하기", "Recover a missed update") + " — OfferWatch";
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("home").href = new URL(
      "index.html" + t("", "?lang=en"),
      location.href,
    ).href;
    $("lab").href = $("home").href + "#evidence";
    for (const [el, ko] of translated) el.textContent = t(ko, el.dataset.en);
    for (const select of selects) {
      for (const option of select.options)
        option.textContent = t(...choices[option.value]);
    }
    render();
  }
  $("language").addEventListener("click", () => {
    en = !en;
    language();
  });
  $("export").addEventListener("click", () => {
    const file = new Blob([JSON.stringify(sample()) + "\n"], {
      type: "application/json",
    });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(file);
    a.download = "history.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  const initial = Object.hasOwn(scenarios, params.get("case"))
    ? params.get("case")
    : "cancel";
  selects.forEach((select, i) => {
    for (const key of Object.keys(choices)) select.add(new Option("", key));
    select.value = scenarios[initial][i];
    select.addEventListener("change", render);
  });
  for (const button of buttons)
    button.addEventListener("click", () => {
      selects.forEach(
        (el, i) => (el.value = scenarios[button.dataset.case][i]),
      );
      render();
    });
  language();
})();
