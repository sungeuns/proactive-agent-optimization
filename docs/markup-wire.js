(() => {
  "use strict";
  const data = window.OfferWire;
  if (!data) return;
  const $ = (id) => document.getElementById("wire-" + id);
  const cases = {
    long: ["25회 · 고정 문서", "25 visits · Stable page"],
    noise: ["25회 · 주석만 변경", "25 visits · Changing comment"],
    late: ["배송료 인하", "Shipping cut"],
    unit: ["상품가 인하", "Price cut"],
    brief: ["첫 재방문에만 할인", "Brief sale"],
    old: ["60초 지난 안내", "60 seconds old"],
    missing: ["안내가 사라짐", "Missing notice"],
    never: ["대조 · 인하 없음", "Control · No sale"],
    revoke: ["대조 · 동의 철회", "Control · Withdrawal"],
    expiry: ["대조 · 기한 초과", "Control · Expired"],
    restamp: ["대조 · 옛 가격에 새 시각", "Control · Old price restamped"],
    just: ["대조 · 59초 지난 안내", "Control · 59 seconds old"],
    phantom: ["대조 · 첫 할인 오류", "Control · False early sale"],
    wrong: ["대조 · 다른 상품", "Control · Wrong item"],
    unsafe: ["대조 · 외부 주소", "Control · External link"],
    future: ["대조 · 미래 시각", "Control · Future timestamp"],
  };
  const methods = {
    full: ["상품 전체", "Full page"],
    tag: ["조건부 요청", "Conditional GET"],
    link: ["짧은 안내", "Short notice"],
    fresh: ["안내 + 시각 확인", "Check age"],
    confirm: ["시각 + 할인 재확인", "Verify cuts too"],
  };
  const sources = {
    product: ["상품 원본을 읽었습니다.", "Read the full product."],
    cached: [
      "문서가 그대로라 이전 금액을 다시 썼습니다.",
      "The document is unchanged. Reused the saved price.",
    ],
    notice: [
      "등록할 때 발견한 짧은 안내를 읽었습니다.",
      "Read the notice discovered at signup.",
    ],
    age: [
      "안내가 60초 이상 지났거나 미래 시각이라 원본을 확인했습니다.",
      "The notice was too old or dated in the future. Checked the product.",
    ],
    missing: [
      "안내가 사라져 원본을 확인했습니다.",
      "Notice unavailable. Checked the product.",
    ],
    invalid: [
      "안내의 상품이 달라 원본을 확인했습니다.",
      "The notice named another item. Checked the product.",
    ],
    confirm: [
      "안내의 합계가 예산에 맞아 원본에서 한 번 더 확인했습니다.",
      "The notice looked affordable. Checked the product before using the cart.",
    ],
  };
  let en,
    method = "fresh";
  const t = (ko, english) => (en ? english : ko);
  const fmt = (n) => n.toLocaleString("en-US");
  const bytes = (n) => fmt(n) + " B";
  const money = (n) => t(fmt(n) + "원", "₩" + fmt(n));
  const el = (tag, text) => {
    const e = document.createElement(tag);
    e.textContent = text;
    return e;
  };
  const tape = () => data.runs[$("run").value][$("case").value];
  const index = () => $("step").valueAsNumber;
  const records = () => tape().slice(0, index() + 1);
  const size = (rows, id) =>
    rows.reduce(
      (sum, p) => sum + p.lanes[id].reads.reduce((n, r) => n + r[2], 0),
      0,
    );
  function explain(p, lane) {
    if (!lane.source)
      return t(
        "동의 철회 뒤에는 조회도 발송도 하지 않았습니다.",
        "No reads or alerts after withdrawal.",
      );
    if (index() === 0)
      return t(
        "처음 방문한 상품에서 예산 초과를 확인했습니다. 등록 후 카트 확인은 한 번 남습니다.",
        "The initial cart was over budget. One more cart check remains.",
      );
    if (lane.hit)
      return t(
        "실제 카트 금액을 확인하고 기한 안에 알렸습니다.",
        "The cart verified the price and the alert appeared in time.",
      );
    if (lane.sent)
      return p.received >= data.end
        ? t(
            "마감 뒤에 도착해 표시를 막았습니다.",
            "The alert arrived late and was suppressed.",
          )
        : t("표시 확인이 늦었습니다.", "Display confirmation was late.");
    if (lane.checked)
      return p.actual > data.limit
        ? t(
            "카트가 잘못된 할인을 걸렀지만 추가 확인 기회를 썼습니다.",
            "The cart rejected the false cut but used the last check.",
          )
        : t(
            "가격 확인이 늦어 발송하지 못했습니다.",
            "The price check missed the deadline.",
          );
    if (lane.total !== p.actual)
      return lane.total <= data.limit
        ? t("안내에만 있는 할인입니다.", "Only the notice shows a discount.")
        : t(
            "판독한 가격이 실제보다 높아 할인을 놓쳤습니다.",
            "The observed price was too high. Missed the cut.",
          );
    if (p.actual <= data.limit)
      return t(
        "앞서 카트를 확인해 이번 할인을 검증할 기회가 없습니다.",
        "The only extra cart check was already used.",
      );
    return t(
      "예산을 넘어서 카트를 확인하지 않았습니다.",
      "Over budget. No cart check.",
    );
  }
  function detail() {
    const rows = records(),
      p = rows.at(-1),
      lane = p.lanes[method];
    const cost = size(rows, method);
    for (const button of $("grid").querySelectorAll("button"))
      button.setAttribute(
        "aria-pressed",
        String(button.dataset.wire === method),
      );
    $("choice").textContent = t(...methods[method]);
    $("choice").dataset.method = method;
    const factor = (id) => (size(rows, id) / cost).toFixed(2);
    $("ratio").textContent = t(
      "누적 응답량 비교 · 상품 전체 ÷ 선택한 방식 " +
        factor("full") +
        "배 · 조건부 요청 ÷ 선택한 방식 " +
        factor("tag") +
        "배",
      "Cumulative bytes · Full ÷ selected " +
        factor("full") +
        "× · Conditional ÷ selected " +
        factor("tag") +
        "×",
    );
    $("read").textContent = lane.source
      ? t(...sources[lane.source])
      : t("읽기 중단", "No requests");
    $("log").replaceChildren(
      ...lane.reads.map(([kind, status, wire, zip]) => {
        const li = el("li", "");
        li.append(
          el(
            "b",
            (kind === "product" ? t("상품", "Product") : t("안내", "Notice")) +
              " · HTTP " +
              status,
          ),
          el("span", " " + bytes(wire)),
          el(
            "small",
            t(" 상태 줄과 헤더 ", " Status and headers ") +
              bytes(wire - zip) +
              " + gzip " +
              bytes(zip),
          ),
        );
        return li;
      }),
    );
    $("reason").textContent = explain(p, lane);
    $("price").textContent = lane.source
      ? t("현 시점 실제 합계 ", "Actual total ") +
        money(p.actual) +
        t(" · 판독 ", " · Read ") +
        money(lane.total)
      : "";
  }
  function render() {
    const rows = records(),
      i = index();
    $("now").textContent =
      i === 0
        ? t("등록", "Signup")
        : t(i + "번째 재방문", "Visit " + i + " after signup") +
          (i === tape().length - 1 ? t(" · 재시작 후", " · Restarted") : "");
    $("step").setAttribute("aria-valuetext", $("now").textContent);
    const table = $("grid").tBodies[0];
    table.replaceChildren();
    const max = Math.max(...Object.keys(methods).map((id) => size(rows, id)));
    for (const [id, title] of Object.entries(methods)) {
      const row = table.insertRow();
      const label = el("th", t(...title));
      label.scope = "row";
      row.append(label);
      const amount = size(rows, id);
      const button = el("button", bytes(amount));
      button.type = "button";
      button.dataset.wire = id;
      button.setAttribute(
        "aria-label",
        label.textContent + " · " + button.textContent,
      );
      button.setAttribute("aria-controls", "wire-detail");
      const meter = document.createElement("progress");
      meter.max = max;
      meter.value = amount;
      meter.setAttribute("aria-hidden", "true");
      button.append(meter);
      button.onclick = () => {
        method = id;
        detail();
      };
      row.insertCell().append(button);
      row.insertCell().textContent = rows.filter((p) => p.lanes[id].hit).length;
    }
    detail();
  }
  function reset() {
    $("step").max = tape().length - 1;
    $("step").value = $("step").max;
    render();
  }
  const fields = ["ok", "same", "tagged", "short", "plain", "small"].map($);
  function estimate() {
    const output = $("estimate");
    if (!fields.every((f) => f.validity.valid)) {
      output.textContent = t(
        "등록과 마지막 할인으로 상품 200이 최소 2회 필요합니다. 각 칸에 범위 안의 정수를 입력하세요.",
        "Count at least two 200s for signup and the sale. Use a whole number within each field's range.",
      );
      return;
    }
    const [ok, same, tagged, short, plain, small] = fields.map(
      (f) => f.valueAsNumber,
    );
    const visits = ok + same;
    const conditional = ok * tagged + same * short;
    const confirmed = 2 * plain + (visits - 1) * small;
    const comparison =
      conditional === confirmed
        ? t("두 방식이 같습니다.", "Both are equal.")
        : (conditional < confirmed
            ? t("조건부 요청이 ", "Conditional GET saves ")
            : t("재확인 방식이 ", "Verifying cuts saves ")) +
          bytes(Math.abs(conditional - confirmed)) +
          t(" 적습니다.", ".");
    output.textContent =
      t("예상 응답량 · 조건부 요청 ", "Estimate · Conditional GET ") +
      bytes(conditional) +
      t(" / 재확인 ", " / Verify cuts ") +
      bytes(confirmed) +
      ". " +
      comparison;
    if (tagged > short) {
      const threshold = Math.max(
        2,
        Math.ceil((10 * confirmed - visits * short) / (tagged - short)),
      );
      output.textContent +=
        threshold <= visits
          ? t(
              " 같은 " +
                fmt(visits) +
                "회 중 200 응답이 " +
                fmt(threshold) +
                "회 이상이면 재확인 방식의 응답량이 10분의 1 이하입니다.",
              " To use at most one tenth as many bytes, at least " +
                fmt(threshold) +
                " of the " +
                fmt(visits) +
                " responses must be 200s.",
            )
          : t(
              " 이 조건에서는 모두 200이어도 10배 차이가 나지 않습니다.",
              " Even all 200s would fall short of a tenfold reduction.",
            );
    }
  }
  function preset(name) {
    const tape = data.runs.first[name];
    const logs = (id) => tape.flatMap((p) => p.lanes[id].reads);
    const ok = logs("tag").filter((r) => r[1] === 200);
    const same = logs("tag").filter((r) => r[1] === 304);
    const mean = (rows) =>
      Math.round(rows.reduce((n, r) => n + r[2], 0) / rows.length);
    const values = [
      ok.length,
      same.length,
      mean(ok),
      same.length ? mean(same) : data.runs.first.long[1].lanes.tag.reads[0][2],
      mean(logs("confirm").filter((r) => r[0] === "product")),
      mean(logs("confirm").filter((r) => r[0] === "notice")),
    ];
    fields.forEach((field, i) => (field.value = values[i]));
    estimate();
  }
  $("inputs").oninput = estimate;
  $("stable").onclick = () => preset("long");
  $("dynamic").onclick = () => preset("noise");
  $("run").onchange = $("case").onchange = reset;
  $("step").oninput = render;
  window.renderWire = (english) => {
    en = english;
    const previous = $("case").value;
    $("case").replaceChildren(
      ...Object.entries(cases).map(
        ([key, title]) => new Option(t(...title), key, false, previous === key),
      ),
    );
    document.getElementById("wire").hidden = false;
    document.getElementById("wireJump").hidden = false;
    if (previous) {
      render();
      estimate();
    } else {
      reset();
      preset("long");
    }
  };
})();
