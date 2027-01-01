"use strict";
(() => {
  const { read, publish, csv } = OfferWatchCross;
  const id = (s) => document.getElementById(s);
  const set = (k, t) => {
    id(k).textContent = t;
  };
  const fmt = (n) => n.toLocaleString("en-US");
  const show = (code, on) => {
    id(code).hidden = !on;
  };
  const val = (key) => id(key).value;
  const option = (k, value) => {
    id(k).value = String(value);
  };
  const demo = [
    [0, 99000],
    [850, 96000],
    [1360, 102000],
    [1430, 99000],
    [1475, 98000],
  ];
  const template =
    "minute,total\n" + demo.map((r) => r.join(",")).join("\n") + "\n";
  let imported = null,
    serial = 0,
    graph = null;
  const input = (key) => {
    if (!/^(0|-?[1-9][0-9]*)$/.test(val(key))) throw Error();
    const n = Number(val(key));
    if (!Number.isSafeInteger(n) || Math.abs(n) > 1e12) throw Error();
    return n;
  };
  function save(filename, data, type) {
    const link = document.createElement("a");
    const src = URL.createObjectURL(new Blob([data], { type }));
    link.href = src;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(src), 2000);
  }
  function clear() {
    show("results", false);
    graph = null;
    id("graph").replaceChildren();
    id("changes").replaceChildren();
    set("json", "");
    set("markup", "");
    for (const k of [
      "current",
      "peak",
      "verdict",
      "detail",
      "frozen",
      "begin",
      "finish",
      "source",
    ])
      set(k, "");
    show("err", false);
  }
  function error(detail) {
    clear();
    set("err", detail);
    show("err", true);
  }
  function series() {
    const key = val("case");
    if (key === "custom") return imported;
    if (key === "demo")
      return {
        rows: demo,
        wake: 1440,
        cap: 100000,
        delay: 0,
        unit: "원",
        scope: "DEMO:KRW",
        source: "원화 예시 · 배송비 포함 · 등록 24시간 뒤 복귀",
      };
    const s = market.examples[key];
    return {
      ...s,
      unit: "",
      scope: "QLD:ULP:tenth-cent",
      source:
        "호주 퀸즐랜드 일반 휘발유 · " +
        s.date +
        " 복귀 · 1단위는 리터당 0.1호주센트",
    };
  }
  function resetCustom() {
    serial++;
    imported = null;
    option("file", "");
    option("csv", "");
    option("wake", 1440);
    id("agree").checked = false;
  }
  function choose() {
    clear();
    resetCustom();
    id("records").open = false;
    const local = val("case") === "custom";
    show("custom", local);
    const s = series();
    set("unit", s && s.unit ? "(" + s.unit + ")" : "(정수)");
    option("limit", s ? s.cap : 100000);
    option("delay", s ? s.delay : 0);
    if (local) {
      option("csv", template);
      return;
    }
    render();
  }
  function plot() {
    const el = id("graph");
    const width = Math.floor(el.getBoundingClientRect().width),
      height = Math.floor(el.getBoundingClientRect().height);
    if (!graph || width < 2) return;
    const { rows, cap, now } = graph;
    el.replaceChildren();
    el.setAttribute("viewBox", [0, 0, width, height].join(" "));
    const first = Math.max(0, now - 360);
    let start = 0;
    while (start + 1 < rows.length && rows[start + 1][0] <= first) start++;
    const slice = rows.slice(start);
    slice[0] = [first, slice[0][1]];
    const amounts = slice.map((r) => r[1]);
    const min = Math.min(...amounts, cap),
      max = Math.max(...amounts, cap);
    const x = (t) => 3 + ((width - 6) * (t - first)) / (now - first);
    const y = (p) =>
      max === min
        ? height / 2
        : height - 20 - ((height - 40) * (p - min)) / (max - min);
    function draw(tag, attrs) {
      const mark = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [k, v] of Object.entries(attrs))
        mark.setAttribute(k, String(v));
      el.append(mark);
    }
    draw("rect", {
      x: x(now - 180),
      width: x(now) - x(now - 180),
      y: 5,
      height: height - 10,
      fill: "#e2f6ef",
      rx: 5,
    });
    for (const a of [min, max])
      draw("line", {
        x1: x(first),
        x2: x(now),
        y1: y(a),
        y2: y(a),
        stroke: "#d1e0ed",
      });
    let path = "M " + x(first) + " " + y(slice[0][1]);
    for (const [t, p] of slice.slice(1)) path += " H " + x(t) + " V " + y(p);
    draw("path", {
      d: path + " H " + x(now),
      stroke: "#007261",
      "stroke-width": 3,
      "stroke-linejoin": "round",
      fill: "none",
    });
    draw("line", {
      x1: x(first),
      x2: x(now),
      y1: y(cap),
      y2: y(cap),
      stroke: "#bd592c",
      "stroke-dasharray": "6 4",
      "stroke-width": 2,
    });
    if (slice.length < 65)
      for (const [t, p] of slice.slice(1))
        draw("circle", { cx: x(t), cy: y(p), r: 3, fill: "#007261" });
    const total = amounts.at(-1);
    draw("circle", { cx: x(now) - 2, cy: y(total), r: 5, fill: "#006355" });
    el.setAttribute(
      "aria-label",
      "판단 전 " +
        (now - first) +
        "분 총액이 " +
        fmt(amounts[0]) +
        "에서 " +
        fmt(total) +
        "로 변했습니다. 내 한도 " +
        fmt(cap),
    );
    set("begin", now - first + "분 전");
    set("finish", "판단 시점 · 등록 후 " + fmt(now) + "분");
  }
  function render() {
    clear();
    const s = series();
    if (!s) return;
    try {
      const { rows, wake, scope, source, unit } = s;
      const cap = input("limit"),
        delay = input("delay"),
        now = wake + delay;
      const raw = rows.filter((r) => r[0] <= now);
      const get = (t) =>
        publish(
          scope,
          raw.filter((r) => r[0] <= t),
          t,
        );
      const before = get(wake),
        packet = get(now);
      const action = read(packet, scope, 0, cap, now);
      const early = read(before, scope, 0, cap, wake);
      const active = action === "review";
      let entry = null;
      for (let j = 1; j < raw.length; j++) {
        const [t, v] = raw[j];
        if (v > cap) entry = null;
        else if (raw[j - 1][1] > cap) entry = t;
      }
      if (active !== (entry !== null && now - entry < 180)) throw Error();
      const price = (p) => fmt(p) + unit;
      set("source", source);
      set("current", price(packet.total));
      set("peak", price(packet.high));
      id("story").toggleAttribute("data-quiet", !active);
      set("verdict", active ? "검토 후보" : "보류");
      const why = active
        ? "현재가는 한도 이하이고 최근 3시간 안에 한도를 넘었던 기록이 있습니다."
        : packet.total > cap
          ? "지금 가격이 한도를 넘습니다."
          : "최근 3시간 내내 한도 안입니다. 새 진입이 없습니다.";
      set(
        "detail",
        why +
          (entry === null
            ? ""
            : " 원본상 마지막 진입은 " + fmt(now - entry) + "분 전입니다."),
      );
      const changed = early !== action || before.total !== packet.total;
      id("frozen").toggleAttribute("data-change", changed && delay > 0);
      const result = (a, p) =>
        (a === "review" ? "검토 후보" : "보류") + " (" + price(p.total) + ")";
      set(
        "frozen",
        delay === 0
          ? "복귀하자마자 판단했습니다. 위의 판단 시점을 바꾸면 기다리는 동안 놓친 변화도 볼 수 있습니다."
          : "복귀 때 " +
              result(early, before) +
              " → " +
              delay +
              "분 뒤 " +
              result(action, packet) +
              ". " +
              (changed
                ? "예전 응답을 계속 쓰면 이 변화를 놓칩니다."
                : "결과가 유지됐습니다. 시각이 지난 응답은 새로 확인했습니다."),
      );
      for (const [t, p] of raw.slice(-50)) {
        const li = document.createElement("li");
        li.textContent =
          (t === 0 ? "등록" : fmt(now - t) + "분 전") + " · " + price(p);
        id("changes").append(li);
      }
      if (raw.length > 50) {
        const li = document.createElement("li");
        li.textContent =
          "최근 50행만 표시했습니다. 계산에는 전체를 사용했습니다.";
        id("changes").prepend(li);
      }
      set("json", JSON.stringify(packet, null, 2));
      set("markup", OfferWatchCross.html(packet));
      show("results", true);
      graph = { rows: raw, cap, now };
      plot();
    } catch {
      error("한도와 가격표를 확인하세요. 한도는 ±1조 이내 정수로 입력합니다.");
    }
  }
  function study() {
    const a = market.data[val("fuel")],
      t = a.grid[val("cut")][val("lag")];
    set(
      "headline",
      fmt(a.n) +
        "회 중 검토가 필요한 기회는 " +
        fmt(t.eligible) +
        "건이었습니다.",
    );
    id("scores").replaceChildren();
    for (const [label, key] of [
      ["현재가", "seen"],
      ["직전 가격까지", "pair"],
      ["3시간 최고가", "high"],
      ["전체 이력", "full"],
      ["판단 직전 최고가", "late_high"],
    ]) {
      const tr = document.createElement("tr");
      const [ok, extra, wrong] = t.outcomes[key];
      for (const [i, v] of [
        label,
        ok,
        extra,
        wrong,
        t.eligible - ok - wrong,
      ].entries()) {
        const td = document.createElement(i ? "td" : "th");
        td.textContent = i ? fmt(v) : v;
        if (!i) td.scope = "row";
        tr.append(td);
      }
      id("scores").append(tr);
    }
    set(
      "border",
      "공시 시각을 그대로 사용했습니다. 모든 진입이 공시보다 30분 이르다고 가정해 150분 미만만 남기면 " +
        fmt(t.eligible - t.border) +
        "건입니다. 아직 공시되지 않은 변경은 알 수 없습니다.",
    );
  }
  function dirty() {
    imported = null;
    id("agree").checked = false;
    clear();
  }
  id("csv").oninput = () => {
    serial++;
    option("file", "");
    dirty();
  };
  id("wake").oninput = dirty;
  id("agree").onchange = () => {
    imported = null;
    clear();
  };
  id("file").onchange = async () => {
    const ticket = ++serial;
    dirty();
    option("csv", "");
    const f = id("file").files[0];
    if (!f) return;
    try {
      if (f.size > 1000000) throw Error();
      const rows = new TextDecoder("utf-8", { fatal: true }).decode(
        await f.arrayBuffer(),
      );
      if (ticket === serial) {
        dirty();
        option("csv", rows);
      }
    } catch {
      if (ticket === serial) error("1MB 이하의 UTF-8 CSV 파일을 사용하세요.");
    }
  };
  id("apply").onclick = () => {
    if (!id("agree").checked) {
      error("분석할 수 있는 조건인지 확인한 뒤 체크하세요.");
      return;
    }
    try {
      const wake = input("wake");
      if (wake < 180 || wake > 525600) throw Error();
      const text = val("csv");
      if (new TextEncoder().encode(text).length > 1000000) throw Error();
      const rows = csv(text, wake + 60);
      imported = {
        rows,
        wake,
        unit: "",
        source:
          fmt(rows.length) +
          "개 행 · 같은 상품의 등록 후 " +
          fmt(wake) +
          "분에 복귀 · 외부 전송 없음",
        scope: "SAMPLE:UNIT",
      };
      render();
    } catch {
      imported = null;
      error(
        "첫 줄은 minute,total, 첫 데이터의 시간은 0이어야 합니다. 같은 시각을 중복하지 말고 시간순으로 정수만 입력하세요. 복귀는 180~525,600분, 마지막 행은 복귀 60분 뒤까지입니다. 최대 5만 행, 1MB입니다.",
      );
    }
  };
  id("case").onchange = choose;
  id("limit").oninput = render;
  id("delay").onchange = render;
  for (const k of ["lag", "cut", "fuel"]) id(k).onchange = study;
  id("reset").onclick = () => {
    option("case", "demo");
    choose();
  };
  id("download").onclick = () => {
    if (graph)
      save(
        "price-window.json",
        id("json").textContent + "\n",
        "application/json",
      );
  };
  id("htmlfile").onclick = () => {
    if (graph)
      save(
        "price-window.html",
        '<meta charset="utf-8">\n' + id("markup").textContent + "\n",
        "text/html",
      );
  };
  id("reader").onclick = () =>
    save(
      "catch-cross.js",
      Uint8Array.from(atob(market.js), (c) => c.charCodeAt(0)),
      "text/javascript",
    );
  id("template").onclick = () =>
    save("price-example.csv", template, "text/csv");
  new ResizeObserver(plot).observe(id("graph"));
  choose();
  study();
})();
