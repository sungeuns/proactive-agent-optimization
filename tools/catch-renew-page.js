(function renewedDiscounts() {
  const section = $("renew");
  document.head.append(
    el(
      "style",
      `
      #renew .switch { margin: 15px 0 9px; display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 5px; }
      #renew .switch button { padding: 6px 2px; }
      #renew table { margin: 8px 0; }
      #renew td, #renew th { padding: 6px 4px; }
      #renew tbody th { font-weight: 550; }
      #renew-price { table-layout: fixed; }
      #renew-price th, #renew-price td { text-align: center; }
      #renew-price th:first-child { width: 25%; padding: 2px 0; }
      #renew-price button { padding: 4px 0; width: 100%; min-height: 44px; background: #f0f4f1; border-color: transparent; }
      #renew-price button[aria-pressed="true"] { background: #193d39; color: white; }
      #renew-price [data-state="regular"] { background: #d5f0e6; color: #094c3e; font-weight: bold; }
      #renew-price [data-state="earlier"] { color: #636974; background: #f4f4f4; }
      #renew-price [data-state="missing"] { background: #ffe0c2; color: #80340c; }
      #renew-detail, #renew-status { font-size: 14px; }
      #renew-detail { margin: 8px 0 14px; }
      #renew-status { background: #f0f4f1; padding: 11px 14px; border-radius: 10px; }
      #renew-status strong { display: block; font-size: 17px; margin-bottom: 2px; }
      #renew-scores tr:last-child { background: #e6f3ef; color: #075e51; font-weight: bold; }
      @media (max-width: 640px) {
        #renew td, #renew th, #renew-price button { font-size: 12px; padding-inline: 1px; }
      }
      `,
    ),
  );
  function table(id, title, labels) {
    const t = el("table", "");
    t.id = id;
    t.setAttribute("aria-label", title);
    const row = t.createTHead().insertRow();
    for (const label of labels) {
      const h = el("th", label);
      h.scope = "col";
      row.append(h);
    }
    t.createTBody();
    return t;
  }
  const modes = el("div", "");
  modes.className = "switch";
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-label", "정상가 조회와 등록 시점");
  const time = el("small", "");
  time.id = "renew-time";
  const prices = table(
    "renew-price",
    "상품 번호별 조회 기록과 판매자가 적은 시작 시각",
    ["WX 번호", "11초 전", "7초 전", "현재", "기재 시작"],
  );
  const detail = el("p", "");
  detail.id = "renew-detail";
  detail.setAttribute("aria-live", "polite");
  const status = el("div", "");
  status.id = "renew-status";
  status.setAttribute("aria-live", "polite");
  const scores = table("renew-scores", "실제 가격 변화에 따른 가상 알림 분류", [
    "안내 기준",
    "유효",
    "조건 외",
    "누락",
  ]);
  section.append(
    el("h2", "다시 할인한 순간을 알 수 있을까?"),
    el(
      "p",
      "“등록 뒤 정상가에서 할인으로 바뀌면 알려 줘.” 가상 상품 8개 중 6개가 3초 전에 바뀌었습니다. 나머지 2개는 계속 할인 중입니다.",
    ),
    modes,
    time,
    prices,
    detail,
    status,
    scores,
    el(
      "small",
      "상품 번호를 눌러 가격을 확인하세요. 정상가 12만 원, 건당 배송비 4천 원입니다. 현재는 모두 배송 포함 10만 원 이내입니다. 가상 검산은 모두 성공한다고 가정합니다.",
    ),
  );

  const normal = 120000;
  const items = Array.from({ length: 8 }, (_, i) => {
    const n = 101 + i,
      unit = 95000 - i * 100;
    return {
      n,
      unit,
      initial: n <= 104 ? normal : unit,
      middle: n <= 104 || n >= 107 ? normal : unit,
      start: n <= 102 || (n >= 105 && n <= 106) ? -3 : -18,
    };
  });
  const examples = [
    ["full", "모두 조회", -12, true],
    ["missed", "중간 누락", -12, false],
    ["late", "늦은 등록", -6, true],
  ];
  const pairs = items.filter((_, i) => i % 2 === 0);
  let mode = "full",
    focus = 107;
  for (const [id, label] of examples) {
    const option = el("button", label);
    option.id = "renew-" + id;
    option.onclick = () => {
      mode = id;
      draw();
    };
    modes.append(option);
  }
  for (const x of pairs) {
    const row = prices.tBodies[0].insertRow(),
      cell = el("th", "");
    cell.scope = "row";
    const button = el("button", x.n + "·" + (x.n + 1));
    button.id = "renew-pair-" + x.n;
    button.setAttribute("aria-label", `WX-${x.n}과 WX-${x.n + 1}의 가격 변화`);
    button.onclick = () => {
      focus = x.n;
      draw();
    };
    cell.append(button);
    row.append(cell);
    for (let i = 0; i < 4; i++) row.insertCell();
  }
  function draw() {
    const [, , registered, middle] = examples.find(([k]) => k === mode);
    for (const [id] of examples)
      $("renew-" + id).setAttribute("aria-pressed", String(id === mode));
    const late = registered > -7;
    time.textContent =
      `${-registered}초 전 등록 · ` +
      (late
        ? "11초 전과 7초 전 기록은 모두 등록 전"
        : middle
          ? "정상가를 확인한 칸은 녹색"
          : "7초 전 조회 기록 없음");
    pairs.forEach((x, i) => {
      const cells = prices.tBodies[0].rows[i].cells;
      $("renew-pair-" + x.n).setAttribute(
        "aria-pressed",
        String(x.n === focus),
      );
      for (const [pos, amount] of [
        [1, x.initial],
        [2, middle ? x.middle : null],
        [3, x.unit],
      ]) {
        const cell = cells[pos];
        cell.textContent =
          amount === null ? "누락" : amount === normal ? "정상" : "할인";
        cell.dataset.state =
          amount === null
            ? "missing"
            : pos < 3 && late
              ? "earlier"
              : amount === normal
                ? "regular"
                : "sale";
      }
      cells[4].textContent = -x.start + "초 전";
    });
    const totals = items
      .filter((x) => x.n === focus || x.n === focus + 1)
      .map((x) => fmt(x.unit + 4000) + "원");
    const story = {
      101: "할인과 함께 새 시작 시각을 적었습니다.",
      103: "실제로 3초 전 바뀌었지만 시작을 과거로 적었습니다.",
      105: "가격은 그대로 두고 시작 시각만 바꿨습니다.",
      107: "중간에 정상가로 돌아갔다가 같은 값으로 다시 할인했습니다.",
    };
    detail.textContent = `${focus}·${focus + 1} 합계는 각각 ${totals.join(", ")}입니다. ${story[focus]}`;

    // The simulation knows the price between visits even when the host missed one.
    const changed = (x) => x.middle === normal && -3 > registered;
    const actual = items.filter(changed).length;
    const rules = [
      ["현재 할인", (x) => x.unit < normal],
      ["등록 직후 가격", (x) => -11 > registered && x.initial > x.unit],
      ["기재 시작 시각", (x) => x.start > registered],
      [
        "정상가 관측",
        (x) =>
          (-11 > registered && x.initial === normal) ||
          (middle && -7 > registered && x.middle === normal),
      ],
    ];
    const body = scores.tBodies[0];
    body.replaceChildren();
    let valid;
    for (const [label, pick] of rules) {
      const selected = items.filter(pick),
        row = body.insertRow();
      valid = selected.filter(changed).length;
      const title = el("th", label);
      title.scope = "row";
      row.append(title);
      for (const count of [valid, selected.length - valid, actual - valid])
        row.insertCell().textContent = count;
    }
    status.replaceChildren(
      el("strong", `정상가 관측으로 ${actual}개 중 ${valid}개 확인`),
      el(
        "p",
        late
          ? "등록 후 첫 조회에서 모두 할인가였습니다. 등록 전 정상가 기록만으로는 안내를 보류합니다."
          : middle
            ? "시작 시각만 보면 계속 할인한 105·106도 고릅니다. 정상가 기록은 이 둘을 거릅니다."
            : "107·108이 정상가였던 한 번을 놓쳤습니다. 처음과 지금의 할인가만으로는 두 상품의 변화를 알 수 없습니다.",
      ),
    );
  }
  draw();
})();
