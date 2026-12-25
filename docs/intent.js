"use strict";
(() => {
  const {cases, models} = window.intentBench;
  const $ = id => document.getElementById(id);
  let ko = new URLSearchParams(location.search).get("lang") === "ko";
  const text = (en, kr) => ko ? kr : en;
  const copy = [...document.querySelectorAll("[data-ko]")].map(el => [el, el.textContent]);
  let current = 0;
  const element = (tag, value, cls) => {
    const el = document.createElement(tag);
    el.textContent = value;
    if (cls) el.className = cls;
    return el;
  };

  function render() {
    const model = models[$("model").value];
    const rows = cases.map(({expected, lang, message}, i) => {
      const before = model.before[i], after = model.after[i];
      const outcome = before === expected
        ? (after === expected ? "right" : "loss")
        : (after === expected ? "gain" : "wrong");
      return {expected, lang, message, before, after, outcome, i};
    });
    const correct = (r, stage) => r[stage] === r.expected;
    const falseWatch = (r, stage) => r[stage] === "WATCH" && r.expected !== "WATCH";
    const missedStop = (r, stage) => r[stage] !== "REVOKE" && r.expected === "REVOKE";
    const watch = rows.filter(r => r.expected === "WATCH").length;
    const stop = rows.filter(r => r.expected === "REVOKE").length;
    $("scores").replaceChildren();
    for (const [name, predicate, denominator] of [
      [text("Correct", "정답"), correct, rows.length],
      [text("False WATCH", "WATCH 오탐"), falseWatch, rows.length - watch],
      [text("Missed REVOKE", "REVOKE 누락"), missedStop, stop]
    ]) {
      const count = stage => rows.filter(r => predicate(r, stage)).length;
      const before = count("before"), after = count("after");
      const card = element("div", "");
      const numbers = element("div", "");
      const good = predicate === correct ? after > before : after < before;
      numbers.append(element("b", before), " → ", element("b", after, before === after ? "" : good ? "better" : "worse"),
        element("small", " / " + denominator));
      card.append(element("strong", name), numbers);
      $("scores").append(card);
    }
    const gains = rows.filter(r => r.outcome === "gain").length;
    const losses = rows.filter(r => r.outcome === "loss").length;
    $("changes").textContent = text(
      "Screening corrected " + gains + " errors and changed " + losses + " correct proposals to errors.",
      "규칙을 적용해 오답 " + gains + "건을 바로잡았고, 정답 " + losses + "건은 오답으로 바뀌었습니다."
    );
    const f = $("filter").value, lang = $("language").value;
    const matches = rows.filter(r => (lang === "all" || lang === r.lang) &&
      (f === "all" || f === r.outcome || (f === "false" && falseWatch(r, "after")) ||
        (f === "miss" && missedStop(r, "after"))));
    const row = matches[current];
    $("prev").disabled = current === 0;
    $("next").disabled = current + 1 >= matches.length;
    $("counter").textContent = (row ? current + 1 : 0) + " / " + matches.length;
    $("labels").replaceChildren();
    $("category").textContent = "";
    $("message").lang = row ? row.lang : document.documentElement.lang;
    $("message").textContent = row ? row.message : text(
      "No cases match. Try another outcome or language.", "조건에 맞는 발화가 없습니다. 다른 판정이나 언어를 선택하세요.");
    if (!row) return;
    const names = {
      gain: text("Corrected", "오답에서 정답"), loss: text("Regressed", "정답에서 오답"),
      wrong: text("Wrong both times", "모두 오답"), right: text("Correct both times", "모두 정답")
    };
    $("category").textContent = text("Case ", "사례 ") + (row.i + 1) + " · " +
      row.lang.toUpperCase() + " · " + names[row.outcome];
    for (const [field, name] of [
      ["expected", text("Expected", "기준 정답")],
      ["before", text("Model", "모델 제안")],
      ["after", text("Screened", "규칙 적용 후")]
    ]) {
      const block = element("div", "");
      const mark = field === "expected" ? "" : correct(row, field) ? " ✓" : " ×";
      block.append(element("dt", name), element("dd", row[field] + mark));
      $("labels").append(block);
    }
  }

  function language() {
    document.documentElement.lang = text("en", "ko");
    document.title = text("Shopping alert intent", "쇼핑 알림 요청 판정") + " · Proactive Agent Optimization";
    for (const [el, en] of copy) el.textContent = text(en, el.dataset.ko);
    $("lang").lang = text("ko", "en");
    $("lang").textContent = text("한국어", "English");
    render();
  }
  $("lang").addEventListener("click", () => { ko = !ko; language(); });
  for (const id of ["model","filter","language"]) {
    $(id).addEventListener("change", () => { current = 0; render(); });
  }
  $("prev").addEventListener("click", () => { current--; render(); });
  $("next").addEventListener("click", () => { current++; render(); });
  language();
})();
