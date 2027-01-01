"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text = "") => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  };
  let en = new URLSearchParams(location.search).get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const fmt = (n) => n.toLocaleString("en-US");
  const ms = (n) => fmt(n) + "ms";
  const labels = [...document.querySelectorAll("[data-en]")].map((node) => [
    node,
    node.textContent,
  ]);
  const fields = [
    ["send", "발송 대기", "Send delay", 1200],
    ["queue", "처리 대기", "Queue delay", 1200],
    ["check", "가격 확인 소요", "Recheck duration", 900],
    ["screen", "화면 표시 대기", "Screen delay", 900],
    ["cutoff", "내 신호 기준", "My threshold", 4000],
  ];
  const presets = {
    queue: [100, 560, 120, 80, 800, true],
    store: [1100, 100, 120, 80, 800, true],
    slow: [100, 200, 300, 80, 800, true],
    single: [100, 100, 120, 80, 2000, false],
  };
  const modifiers = ["withdraw", "sold", "over"];
  for (const [id, , , limit] of fields) {
    const row = el("div", "slider");
    const label = el("label", "field");
    label.htmlFor = id;
    const output = el("output", "value");
    output.id = id + "-value";
    output.setAttribute("for", id);
    output.setAttribute("aria-live", "off");
    const input = el("input", "range");
    Object.assign(input, { type: "range", min: 0, max: limit, step: 10, id });
    row.append(label, output, input);
    $("sliders").append(row);
  }
  const minimum = 550;
  const visible = 300;
  function evaluate(offers, options, accept) {
    const picked = offers.find(accept);
    if (!picked) return { state: "skip" };
    const at = picked.hint + options.check;
    const current = offers.find((sale) => sale.start <= at && at < sale.end);
    const display = at + options.screen;
    let state = "alert";
    if (options.withdraw) state = "withdraw";
    else if (!current) state = "expired";
    else if (options.sold) state = "sold";
    else if (options.over) state = "over";
    else if (current.end - at <= minimum) state = "short";
    else if (display + visible > current.end) state = "late";
    return { picked, current, at, display, state };
  }

  function chart(offers, result) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "22");
    function draw(type, props) {
      const node = document.createElementNS(ns, type);
      for (const [key, val] of Object.entries(props))
        node.setAttribute(key, val);
      svg.append(node);
    }
    const x = (at) => at / 60 + "%";
    draw("rect", { width: "100%", y: 8, height: 7, rx: 3, fill: "#e9ecf1" });
    for (const { start, end } of offers)
      draw("rect", {
        x: x(start),
        y: 8,
        width: x(end - start),
        height: 7,
        rx: 3,
        fill: "#b4c6ff",
      });
    for (let s = 1; s < 6; s++)
      draw("rect", {
        x: x(s * 1000),
        y: 7,
        width: 1,
        height: 9,
        fill: "#fafaf7",
      });
    if (result.picked) {
      draw("line", {
        x1: x(result.picked.hint),
        x2: x(result.picked.hint),
        y1: 2,
        y2: 21,
        stroke: "#244cde",
        "stroke-width": 3,
      });
      if (result.state === "alert")
        draw("rect", {
          x: x(result.display),
          width: x(visible),
          y: 6,
          height: 11,
          rx: 3,
          fill: "#217748",
        });
      draw("circle", {
        cx: x(result.at),
        cy: 11,
        r: 5,
        fill: "#141b30",
        stroke: "white",
        "stroke-width": 1.5,
      });
    }
    return svg;
  }
  function describe(result) {
    const { state, picked, current, at, display } = result;
    if (!picked) return t("선택한 신호 없음", "No hint selected");
    const cause = {
      alert: t("표시 시작 ", "Visible at ") + ms(display),
      expired: t("진행 중인 할인 없음", "No active sale"),
      short:
        t("마감까지 ", "Only ") +
        ms(current ? current.end - at : 0) +
        t(" 남음", " left"),
      late: t("300ms 표시 시간 부족", "Too late for 300ms"),
      withdraw: t("동의 철회", "Permission withdrawn"),
      sold: t("품절", "Sold out"),
      over: t("한도 1원 초과", "₩1 over budget"),
    }[state];
    return (
      t(picked.name + " 신호 ", "Hint " + picked.name + " ") +
      ms(picked.hint) +
      " → " +
      t("확인 ", "Check ") +
      ms(at) +
      " · " +
      cause
    );
  }
  function insight([raw, filtered, dated, custom], options) {
    if (modifiers.some((id) => options[id]))
      return t(
        "최종 확인 조건이 바뀌었습니다. 마감이 남아 있어도 가격, 재고와 동의가 모두 맞아야 알릴 수 있습니다.",
        "The final terms changed. Even with time left, an alert needs the right price, stock and permission.",
      );
    if (raw.state === "alert") {
      if (custom.state === "skip")
        return t(
          "기준이 너무 높습니다. 첫 신호로 알릴 수 있었지만 내 기준으로는 한 번도 확인하지 않습니다.",
          "Your threshold is too high. The first hint leads to a timely alert, but your rule skips every hint.",
        );
      if (raw.current !== raw.picked)
        return t(
          "A를 보고 늦게 확인한 덕에 B가 잡혔습니다. 이때 확인한 것은 새 할인입니다.",
          "A late check prompted by A happens to catch B. It confirms the new sale.",
        );
      return t(
        "처음부터 확인해도 제때 표시할 수 있습니다. 한 번뿐인 할인이라면 너무 높은 기준 때문에 기회를 놓칠 수 있습니다.",
        "Checking immediately works. When there is only one sale, a high threshold can lose it.",
      );
    }
    if (filtered.state === "alert")
      return t(
        "이미 끝난 A를 매장이 보내지 않아 B에 확인을 쓸 수 있습니다. 발송 이후 지연은 이 방식으로 걸러지지 않습니다.",
        "The store omits expired sale A, saving the check for B. Filtering at send time cannot account for later delays.",
      );
    if (dated.state === "alert")
      return t(
        "A는 보낼 때 유효했지만 처리할 때 얼마 남지 않았습니다. 비서가 마감을 읽어야 B까지 기다릴 수 있습니다.",
        "A was valid at send time but too close to expiry on receipt. Reading its end time saves the check for B.",
      );
    if (custom.state === "alert")
      return t(
        "신호를 처리할 때는 550ms가 넘게 남아도 확인과 표시까지는 더 걸립니다. 내 기준이 B에 쓸 기회를 지켰습니다.",
        "More than 550ms remained at the hint, but checking and displaying needed longer. Your threshold saves the check for B.",
      );
    return t(
      "이 조건에서는 제때 표시할 수 없습니다. 처리 대기나 가격 확인 시간을 줄여 다시 비교해 보세요.",
      "No rule delivers on time here. Try a shorter queue or a faster recheck.",
    );
  }
  function render() {
    const options = { second: $("second").checked };
    for (const [id] of fields) {
      const value = Number($(id).value);
      options[id] = value;
      $(id + "-value").value = fmt(value);
      $(id).setAttribute("aria-valuetext", ms(value));
    }
    for (const id of modifiers) options[id] = $(id).checked;
    const processed = new Date(
      Date.UTC(2027, 0, 1, 3) + options.send + options.queue,
    ).toISOString();
    $("checkPage").textContent =
      `python3 -I -B -S offerwatch_margin.py --sku CL-01 --at ${processed} --margin-ms ${options.cutoff} < product.html`;
    for (const b of document.querySelectorAll("[data-case]")) {
      const values = [...fields.map(([id]) => options[id]), options.second];
      const active =
        presets[b.dataset.case].every((v, i) => values[i] === v) &&
        !modifiers.some((id) => options[id]);
      b.setAttribute("aria-pressed", String(active));
    }
    const offers = [{ name: "A", start: 0, end: 1000 }];
    if (options.second) offers.push({ name: "B", start: 2000, end: 6000 });
    for (const sale of offers) {
      sale.sent = sale.start + options.send;
      sale.hint = sale.sent + options.queue;
    }
    for (const [id, at] of [
      ["at-send", offers[0].sent],
      ["at-hint", offers[0].hint],
      ["at-check", offers[0].hint + options.check],
    ]) {
      const left = offers[0].end - at;
      $(id).textContent = left > 0 ? fmt(left) : t("종료", "Ended");
      $(id).classList.toggle("short", left <= minimum);
    }
    const needed =
      options.check + Math.max(minimum + 1, options.screen + visible);
    $("minimum").textContent = t(
      "첫 신호를 고를 때 적어도 " +
        ms(needed) +
        "가 남아야 같은 할인을 제때 표시할 수 있습니다.",
      "At least " +
        ms(needed) +
        " must remain at the hint to show that same sale in time.",
    );
    $("scale").replaceChildren();
    for (let i = 0; i <= 6; i++) {
      const segment = el("span", "", i + t("초", "s"));
      if (i === 0 || (i === 2 && options.second))
        segment.append(el("b", "", i === 0 ? "A" : "B"));
      $("scale").append(segment);
    }
    const rules = [
      [t("가격만 제공", "Price only"), () => true],
      [
        t("매장이 발송 전 확인", "Store filters at send"),
        (s) => s.sent < s.end,
      ],
      [
        t("기기 기준", "On device") + " > 550ms",
        (s) => s.end - s.hint > minimum,
      ],
      [
        t("내 기준", "My threshold") + " > " + ms(options.cutoff),
        (s) => s.end - s.hint > options.cutoff,
      ],
    ];
    const results = rules.map(([, accept]) =>
      evaluate(offers, options, accept),
    );
    $("decisions").replaceChildren();
    results.forEach((result, i) => {
      const row = el("li", "rule");
      row.dataset.state = result.state;
      row.dataset.hint = result.picked?.name ?? "";
      row.dataset.confirmed =
        result.state === "alert" ? result.current.name : "";
      const head = el("div", "section-head");
      const verdict =
        result.state === "alert"
          ? result.current.name + t(" 표시", " shown")
          : result.state === "skip"
            ? t("건너뜀", "Skipped")
            : t("표시 안 함", "No alert");
      head.append(el("strong", "", rules[i][0]), el("span", "status", verdict));
      row.append(
        head,
        chart(offers, result),
        el("p", "trace", describe(result)),
      );
      $("decisions").append(row);
    });
    $("insight").textContent = insight(results, options);
  }
  function language() {
    for (const [node, original] of labels)
      node.textContent = t(original, node.dataset.en);
    for (const [id, ko, english] of fields)
      $(id).labels[0].textContent = t(ko, english);
    document.documentElement.lang = t("ko", "en");
    document.title =
      t("마감 1초 전, 지금 확인할까요?", "One second left. Check now?") +
      " — OfferWatch";
    $("language").lang = t("en", "ko");
    $("language").textContent = t("EN", "KO");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("scenarios").setAttribute(
      "aria-label",
      t("상황 선택", "Choose a scenario"),
    );
    $("home").href = "./index.html" + t("", "?lang=en");
    $("lab").href = $("home").href + "#evidence";
  }
  function loadPreset(name) {
    const values = presets[name];
    fields.forEach(([id], i) => ($(id).value = values[i]));
    $("second").checked = values.at(-1);
    for (const id of modifiers) $(id).checked = false;
    render();
  }
  $("language").onclick = () => {
    en = !en;
    language();
    render();
  };
  $("reset").onclick = () => loadPreset("queue");
  for (const b of document.querySelectorAll("[data-case]"))
    b.onclick = () => loadPreset(b.dataset.case);
  document.querySelector(".options").addEventListener("input", render);
  language();
  loadPreset("queue");
})();
