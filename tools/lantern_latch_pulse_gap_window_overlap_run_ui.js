(() => {
  "use strict";
  const api = globalThis.OfferWatchRun;
  const panels = __PANELS__;
  const kit = "__KIT__";
  const $ = (id) => document.getElementById(id);
  const text = (id, s) => {
    $(id).textContent = s;
  };
  const fmt = (n) => n.toLocaleString("ko-KR");
  const demo = [
    99000,
    null,
    99000,
    99000,
    101000,
    99000,
    99000,
    120000,
    null,
    98000,
    98000,
    120000,
    100000,
    99000,
    110000,
    99000,
  ];
  const sample =
    "hour,sku,total\n" +
    demo
      .map(
        (v, t) =>
          t +
          ",BOOK," +
          (v ?? "") +
          "\n" +
          t +
          ",PEN," +
          ([2, 5, 10].includes(t) ? 110000 : 94000) +
          "\n",
      )
      .join("");
  const example = api.parse(sample);
  let generation = 0,
    custom = null,
    pending = false;
  function clear() {
    $("result").hidden = true;
    $("error").hidden = true;
    $("graph").replaceChildren();
    text("series", "");
    text("story", "");
    text("error", "");
  }
  function fail(msg) {
    clear();
    text("error", msg);
    $("error").hidden = false;
  }
  function plot(prices, cap, delay) {
    const svg = $("graph");
    svg.replaceChildren();
    const w = Math.max(180, svg.getBoundingClientRect().width);
    const add = (tag, attrs, content) => {
      const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [name, value] of Object.entries(attrs))
        el.setAttribute(name, String(value));
      if (content) el.textContent = content;
      svg.append(el);
      return el;
    };
    const money = prices.filter((n) => n !== null);
    const hi = Math.max(cap, ...money),
      lo = Math.min(cap, ...money);
    const x = (i) => 10 + (i * (w - 20)) / (prices.length - 1);
    const y = (p) => (hi === lo ? 90 : 25 + (125 * (hi - p)) / (hi - lo));
    const line = (a, b, c, d, ink, width, dash = "") =>
      add("line", {
        x1: a,
        y1: b,
        x2: c,
        y2: d,
        stroke: ink,
        "stroke-width": width,
        "stroke-dasharray": dash || "none",
      });
    line(5, y(cap), w - 5, y(cap), "#b34e1d", 1.5, "5 4");
    add(
      "text",
      { x: 7, y: y(cap) - 9, fill: "#913609", "font-size": 12 },
      "한도 " + fmt(cap) + "원",
    );
    const radius = Math.min(
      5.2,
      Math.max(1.3, ((w - 20) / prices.length) * 0.23),
    );
    prices.forEach((p, i) => {
      const a = x(i),
        b = p === null ? 169 : y(p),
        seen = i >= 1 && (i - 1) % delay === 0,
        ink = seen ? "#006653" : "#66827c";
      if (p === null) {
        line(a - radius, b - radius, a + radius, b + radius, "#99401a", 1.7);
        line(a - radius, b + radius, a + radius, b - radius, "#99401a", 1.7);
        return;
      }
      if (i && prices[i - 1] !== null)
        line(x(i - 1), y(prices[i - 1]), a, b, "#87a59e", 1.7);
      const point = add("circle", {
        cx: a,
        cy: b,
        r: radius,
        stroke: ink,
        "stroke-width": 1.6,
        fill: seen ? ink : "white",
      });
      const title = document.createElementNS(svg.namespaceURI, "title");
      title.textContent =
        i + "시간 · " + fmt(p) + "원" + (seen ? " · 방문" : "");
      point.append(title);
    });
  }
  function story(prices, delay, cap, r) {
    const m = r.methods,
      hit = m.run_waiting.hits.find((t) => !m.html_waiting.hits.includes(t));
    const gap = m.html_waiting.visits.find(
      (t) => !m.html_waiting.hits.includes(t),
    );
    if (hit !== undefined) {
      let h = hit - 1;
      while (h > 0 && prices[h] !== null && prices[h] <= cap) h--;
      return (
        hit -
        delay +
        "시간째 " +
        fmt(prices[hit - delay]) +
        "원 → " +
        h +
        "시간째 " +
        fmt(prices[h]) +
        "원 → " +
        hit +
        "시간째 " +
        fmt(prices[hit]) +
        "원. 비서는 중간의 한도 초과를 보지 못해 현재가만 읽으면 이 할인을 놓칩니다."
      );
    }
    if (gap !== undefined)
      return (
        gap +
        "시간째 가격은 한도 이내지만 직전 방문 뒤 관측이 끊겼습니다. 한도 안으로 내려온 시점을 확인할 수 없습니다."
      );
    if (!r.target)
      return "이 한도로 확인된 하락이 없습니다. 첫 가격이 이미 한도 이내인 경우는 새 할인으로 세지 않습니다.";
    return (
      "한도 안으로 내려온 시점은 " +
      r.events.join("·") +
      "시간째입니다. 이 조건에서는 가격 이력을 추가해도 더 찾는 기회가 없습니다."
    );
  }
  function show() {
    clear();
    if (pending) return;
    const year = $("source").value,
      delay = Number($("delay").value);
    const past = year === "2014" || year === "2015";
    let r, prices, cap;
    if (past) {
      const panel = panels[year];
      const row = panel.delays[delay];
      r = { ...row.totals, methods: row.methods };
      text(
        "context",
        year +
          "년 판매자·상품 " +
          fmt(panel.watches) +
          "개 · 같은 주 168시간 · 기준 총액보다 5% 낮은 한도. 두 기간 모두 28일간의 관측 빈도로 거르지 않았습니다.",
      );
    } else {
      const book = year === "demo" ? example : custom;
      if (!book) return fail("새 CSV를 선택하거나 예시로 초기화하세요.");
      text(
        "context",
        (year === "demo" ? "가상 가격표" : "내 기기에서 읽은 가격표") +
          " · " +
          book.hours +
          "시간 · 상품 " +
          fmt(book.skus.length) +
          "개 · 외부 전송 없음",
      );
      if (!/^[1-9][0-9]{0,11}$/.test($("cap").value))
        return fail("한도는 쉼표 없이 1~12자리 양의 정수로 입력하세요.");
      cap = Number($("cap").value);
      prices = book.prices.get($("item").value);
      r = api.evaluate(prices, cap, delay);
    }
    const m = r.methods;
    for (const [key, a] of Object.entries(m)) text(key, fmt(a.valid));
    const base = m.html_waiting.valid,
      improved = m.run_waiting.valid,
      gain = improved - base;
    const wait = improved - m.run_opening.valid;
    text("extra", fmt(gain));
    text("gainLabel", gain ? "더 발견" : "추가 · 두 방식 동일");
    text("target", fmt(r.target));
    text("reachable", fmt(r.reachable));
    text("unproven", fmt(m.html_waiting.unproven));
    text(
      "advice",
      "가격 이력을 쓰는 비서가 첫 가격까지 기다리면 시작 때만 등록했을 때보다 " +
        fmt(wait) +
        "건 더 찾습니다. 두 효과에 같은 기회가 포함될 수 있어 단순 합산하지 않습니다.",
    );
    text(
      "limit",
      !r.target
        ? "이 조건에서 관측된 기회가 없습니다."
        : base === 0
          ? "현재가 기준이 0건이어서 배수를 계산하지 않습니다."
          : "같은 등록 조건의 현재가 대비 " +
            (improved / base).toFixed(2) +
            "배입니다. 기한 내 표시 여부는 별도 검증이 필요합니다.",
    );
    const before = m.html_waiting.reviews,
      after = m.run_waiting.reviews;
    const openingGain = m.run_opening.valid - m.html_opening.valid;
    const waitingGain = base - m.html_opening.valid;
    let title = "이 기록에서는 두 변화로 더 찾은 기회가 없습니다.";
    if (!r.target) title = "다른 한도나 관측 기간으로 다시 확인하세요.";
    else if (openingGain > waitingGain)
      title = "현재가만 제공 중이면 가격 이력부터 시험하세요.";
    else if (waitingGain > openingGain)
      title = "처음 가격이 없는 상품의 대기 등록부터 시험하세요.";
    else if (openingGain > 0 || gain > 0)
      title = "가격 이력과 등록 대기를 함께 시험하세요.";
    else if (r.target > r.reachable)
      title = "방문 사이에 끝난 할인부터 확인하세요.";
    text("impactTitle", title);
    text(
      "workload",
      "현재가로 시작할 때만 등록하는 경우와 비교하면 이력만 추가할 때 " +
        fmt(openingGain) +
        "건, 대기만 허용할 때 " +
        fmt(waitingGain) +
        "건 더 찾습니다. 첫 가격까지 기다리는 비서가 이력을 읽으면 근거 확인 전 검토 요청은 " +
        fmt(before) +
        "건에서 " +
        fmt(after) +
        "건이 됩니다.",
    );
    text(
      "ceiling",
      "다음 방문 때 확인할 수 없는 기회 " +
        fmt(r.target - r.reachable) +
        "건 · 방문 때 유효해도 이력과 대기로 놓친 기회 " +
        fmt(r.reachable - improved) +
        "건." +
        (base
          ? " 방문 때 남은 기회를 모두 찾아도 같은 대기 조건의 현재가 대비 최대 약 " +
            (r.reachable / base).toFixed(2) +
            "배입니다."
          : ""),
    );
    $("trace").hidden = past;
    $("result").hidden = false;
    if (!past) {
      text("series", $("item").value);
      text("end", prices.length - 1 + "시간");
      text("story", story(prices, delay, cap, r));
      plot(prices, cap, delay);
    }
  }
  function select() {
    generation++;
    pending = false;
    const v = $("source").value;
    const data = v === "demo" ? example : v === "private" ? custom : null;
    $("item").replaceChildren(
      ...(data
        ? data.skus.map((s) => new Option(s, s))
        : [new Option("전체", "")]),
    );
    $("item").disabled = $("cap").disabled = !data;
    if (data) $("cap").value = "100000";
    else $("cap").value = "기준가의 95%";
    show();
  }
  function reset() {
    custom = null;
    $("csv").value = "";
    $("private").disabled = true;
    $("source").value = "demo";
    $("delay").value = "2";
    select();
  }
  async function load() {
    const file = $("csv").files[0];
    if (!file) return;
    const seq = ++generation;
    pending = true;
    clear();
    custom = null;
    $("private").disabled = true;
    $("source").value = "private";
    $("item").replaceChildren();
    $("item").disabled = $("cap").disabled = true;
    text("context", "이 기기에서 파일을 읽고 있습니다.");
    try {
      if (file.size > 8 * 1024 * 1024) throw new Error();
      const raw = await file.arrayBuffer();
      if (seq !== generation) return;
      custom = api.parse(
        new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw),
      );
      $("private").disabled = false;
      select();
    } catch {
      if (seq !== generation) return;
      pending = false;
      text("context", "읽지 못한 자료는 비교에 쓰지 않습니다.");
      fail(
        "CSV를 확인하세요. 열 이름과 시간 순서, 중복 상품, 가격과 파일 크기를 확인한 뒤 다시 선택하세요.",
      );
    } finally {
      if ($("csv").files[0] === file) $("csv").value = "";
    }
  }
  function save(name, data, type) {
    const url = URL.createObjectURL(new Blob([data], { type }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 15000);
  }
  $("kit").onclick = () =>
    save(
      "OfferWatch-Run.zip",
      Uint8Array.from(atob(kit), (s) => s.charCodeAt(0)),
      "application/zip",
    );
  $("sample").onclick = () => save("example.csv", sample, "text/csv");
  $("example").onclick = reset;
  $("csv").onchange = load;
  $("source").onchange = select;
  $("delay").onchange = $("item").onchange = $("cap").oninput = show;
  let frame;
  window.addEventListener("resize", () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      if (!$("result").hidden && !$("trace").hidden) {
        const current = $("source").value === "demo" ? example : custom;
        plot(
          current.prices.get($("item").value),
          Number($("cap").value),
          Number($("delay").value),
        );
      }
    });
  });
  reset();
})();
