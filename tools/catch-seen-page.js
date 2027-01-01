(function displayHistory() {
  const section = $("seen");
  const style = el(
    "style",
    `
    #seen-presets { margin-top: 12px; display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 5px; }
    #seen-presets button { padding: 6px 2px; }
    #seen-catalog { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 14px; margin-top: 14px; }
    #seen-catalog b { font-size: 14px; display: flex; align-items: center; justify-content: space-between; }
    #seen-catalog small { font-weight: 500; }
    #seen-catalog .products { display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); gap: 5px; margin-top: 5px; }
    #seen-catalog button { padding: 0; min-height: 44px; border: 1px solid transparent; }
    #seen-catalog button:hover { border-color: #48615a; }
    #seen-catalog [data-state="shown"] { background: #d5f0e6; color: #094c3e; }
    #seen-catalog [data-state="missed"] { background: #ffe0c2; color: #80340c; }
    #seen-catalog [data-state="unknown"] { background: #e7ebee; color: #344150; }
    #seen label { display: flex; align-items: center; gap: 7px; min-height: 44px; margin-top: 6px; cursor: pointer; }
    #seen input { height: 20px; width: 20px; min-height: 0; padding: 0; flex-shrink: 0; accent-color: #075e51; }
    #seen-summary { margin: 4px 0 8px; padding: 12px 14px; background: #f0f4f1; border-radius: 10px; }
    #seen-summary strong { display: block; line-height: 1.35; font-size: 18px; }
    #seen-summary p { font-size: 14px; margin-top: 4px; }
    #seen-table tr.selected { background: #e6f3ef; color: #075e51; }
    #seen table { margin-bottom: 6px; }
    @media (max-width: 720px) {
      #seen-catalog { grid-template-columns: 1fr; gap: 9px; }
      #seen-table :is(td, th) { font-size: 12px; padding: 8px 1px; }
    }
  `,
  );
  document.head.append(style);

  const presets = el("div", "");
  presets.id = "seen-presets";
  presets.className = "switch";
  presets.setAttribute("role", "group");
  presets.setAttribute("aria-label", "첫 방문의 표시 건수 조합");
  const catalog = el("div", "");
  catalog.id = "seen-catalog";
  const instructions = el(
    "p",
    "첫 방문에 표시된 개수를 골라 보세요. 상품을 누르면 ✓ 표시 → − 미표시 → ? 미확인 순으로 바뀝니다.",
  );
  instructions.className = "caption";
  const allow = el("input", "");
  allow.id = "seen-retry";
  allow.type = "checkbox";
  allow.checked = true;
  const consent = el("label", "");
  consent.append(allow, "실습에서 미표시 건의 재시도 허용");
  const summary = el("div", "");
  summary.id = "seen-summary";
  summary.setAttribute("aria-live", "polite");
  const table = el("table", "");
  table.id = "seen-table";
  table.setAttribute("aria-label", "재시작 후 다음 방문에서의 검산과 첫 표시");
  const header = table.createTHead().insertRow();
  for (const label of ["선택 기준", "검산", "중복", "첫 표시", "누적"]) {
    const th = el("th", label);
    th.scope = "col";
    header.append(th);
  }
  const body = table.createTBody();
  section.append(
    el("h2", "이미 표시한 할인을 기억한다면?"),
    el(
      "p",
      "가상 실습입니다. 첫 방문에 20개를 모두 검산했습니다. 기기를 다시 켜도 할인 조건은 같고, 다음 방문에서 최대 10개를 검산할 수 있습니다.",
    ),
    instructions,
    presets,
    catalog,
    consent,
    summary,
    table,
    el(
      "small",
      "중복은 이미 보인 조건을 다시 검산한 횟수입니다. 이번에 확인한 미표시 건은 모두 표시된다고 가정합니다. 정확한 실패 목록이 있으면 미표시만 고른 결과와 같습니다.",
    ),
  );

  const states = ["shown", "missed", "unknown"];
  const glyph = { shown: "✓", missed: "−", unknown: "?" };
  const label = { shown: "표시", missed: "미표시", unknown: "미확인" };
  const ids = Array.from({ length: 20 }, (_, i) => i);
  const status = [];
  const tiles = [];
  const badges = [];
  const patterns = [[9, 1], [1, 9], [5, 5], null];
  const template = (pair, i) =>
    pair ? (i % 10 < pair[Math.floor(i / 10)] ? "shown" : "missed") : "unknown";
  for (const pair of patterns) {
    const preset = el("button", pair ? pair.join(" 대 ") : "미확인");
    preset.id = "seen-preset-" + (pair ? pair.join("-") : "unknown");
    preset.setAttribute(
      "aria-label",
      pair
        ? `마감이 빠른 쪽 ${pair[0]}개, 저렴한 쪽 ${pair[1]}개 표시`
        : "모두 미확인",
    );
    preset.onclick = () => {
      for (const i of ids) status[i] = template(pair, i);
      draw();
    };
    presets.append(preset);
  }
  for (const [index, title] of [
    "마감이 빠른 10개",
    "가격이 낮은 10개",
  ].entries()) {
    const group = el("div", "");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", title);
    const heading = el("b", title);
    const badge = el("small", "");
    heading.append(badge);
    badges.push(badge);
    const row = el("div", "");
    row.className = "products";
    for (const i of ids.slice(index * 10, index * 10 + 10)) {
      const tile = el("button", "");
      tile.id = "seen-product-" + (i + 1);
      tile.onclick = () => {
        status[i] = states[(states.indexOf(status[i]) + 1) % states.length];
        draw();
      };
      row.append(tile);
      tiles.push(tile);
    }
    group.append(heading, row);
    catalog.append(group);
  }

  function draw() {
    const shown = ids.filter((i) => status[i] === "shown");
    const unknown = ids.filter((i) => status[i] === "unknown").length;
    const known = allow.checked
      ? ids.filter((i) => status[i] !== "unknown")
      : [];
    const failures = allow.checked
      ? ids.filter((i) => status[i] === "missed")
      : [];
    const visible = new Set(shown);
    for (const i of ids) {
      const tile = tiles[i],
        state = status[i];
      tile.dataset.state = state;
      tile.textContent = glyph[state] + " " + (i + 1);
      tile.title = `상품 ${i + 1} · ${fmt(95000 - 100 * i)}원 · ${label[state]}`;
      tile.setAttribute("aria-label", tile.title);
    }
    patterns.forEach((pair, index) =>
      presets.children[index].setAttribute(
        "aria-pressed",
        String(ids.every((i) => status[i] === template(pair, i))),
      ),
    );
    badges.forEach((badge, index) => {
      const count = shown.filter((i) => Math.floor(i / 10) === index).length;
      badge.textContent = "표시 " + count + "개";
    });
    function score(key, name, ordered) {
      const picks = ordered.slice(0, 10);
      const repeat = picks.filter((i) => visible.has(i)).length;
      const first = picks.length - repeat;
      const cumulative = shown.length + first;
      const row = body.insertRow();
      row.id = "seen-row-" + key;
      if (key === "history") row.className = "selected";
      const title = el("th", name);
      title.scope = "row";
      row.append(title);
      for (const n of [
        picks.length,
        repeat,
        first,
        unknown ? `${cumulative}–${cumulative + unknown}` : cumulative,
      ])
        row.append(el("td", n));
      return { first, cumulative };
    }
    body.replaceChildren();
    const early = score("early", "마감순", known);
    const cheap = score("price", "단가순", known.slice().reverse());
    const unseen = score(
      "history",
      "미표시만",
      known.filter((i) => !visible.has(i)),
    );
    score("queue", "실패 목록", failures);
    let heading = `이번 첫 표시 · 마감순 ${early.first}건 → 미표시만 ${unseen.first}건`;
    let note = `누적은 ${early.cumulative}건에서 ${unseen.cumulative}건으로 바뀝니다. 단가순에서는 이번에 ${cheap.first}건을 처음 표시합니다.`;
    if (!allow.checked) {
      heading = "재시도 허가가 없어 모두 보류합니다.";
      note = `검산 0회 · 앞서 표시가 확인된 상품은 ${shown.length}개입니다.`;
    } else if (unknown) {
      note = `미확인 ${unknown}건은 보류합니다. 누적 범위는 이 상품들이 첫 방문에 표시됐는지에 따라 달라집니다.`;
    } else if (early.first > 0 && cheap.first > 0) {
      const ratio = (a, b) => fmt(Math.round((100 * a) / b) / 100);
      note = `첫 표시는 마감순의 ${ratio(unseen.first, early.first)}배, 단가순의 ${ratio(unseen.first, cheap.first)}배입니다. 마감순과 비교한 누적은 ${early.cumulative}건 → ${unseen.cumulative}건으로 ${ratio(unseen.cumulative, early.cumulative)}배입니다.`;
    }
    summary.replaceChildren(el("strong", heading), el("p", note));
  }
  allow.onchange = draw;
  presets.firstElementChild.click();
})();
