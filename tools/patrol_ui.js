"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const set = (id, text) => ($(id).textContent = text);
  const fmt = (x) => x.toLocaleString("ko-KR");
  const cash = (x) =>
    us
      ? "$" +
        (x / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : fmt(x) + "원";
  const kind = {
    unknown: "미상 포함 · 비교 제외",
    never: "끝까지 예산 초과 또는 비활성",
    start: "처음부터 가능",
    shipping: "배송비만 하락",
    unit: "단가만 하락",
    both: "단가와 배송비 모두 변경",
    listed: "미판매 뒤 진입",
  };
  const label = (id) => (mode === "lab" ? "X" + (33 + id) : "행 " + id);
  let mode = "lab",
    us = false,
    trace = null,
    feed = null,
    files = [],
    session = 0,
    view = null,
    offset = 0,
    selected = 1,
    source = "";
  function btn(text, fn) {
    const b = document.createElement("button");
    b.className = "mini";
    b.textContent = text;
    b.onclick = fn;
    return b;
  }
  function add(id, values, active = false) {
    const tr = $(id).insertRow();
    if (active) tr.className = "focus";
    for (const v of values) tr.insertCell().textContent = typeof v === "number" ? fmt(v) : v;
  }
  function swap(id) {
    mode = id;
    for (const el of document.querySelectorAll("[data-mode]"))
      el.setAttribute("aria-pressed", String(el.dataset.mode === id));
    clear();
  }
  function clear() {
    session++;
    view = feed = trace = null;
    files = [];
    $("files").value = "";
    $("sourceFiles").hidden = mode !== "input";
    $("public").hidden = mode !== "panel";
    $("work").hidden = true;
    $("shopWrap").hidden = mode !== "lab";
    set("status", "");
    $("ordered").replaceChildren();
    $("read").disabled = true;
    $("lines").replaceChildren();
    $("inspect").replaceChildren();
    $("compare").replaceChildren();
    for (const k of [
      "lead",
      "reason",
      "nFirst",
      "nFee",
      "detail",
      "range",
      "source",
      "meaning",
      "lag",
      "note",
    ])
      set(k, "");
    $("budget").value = "";
    StampUI.clear();
    RungUI.clear();
    if (mode === "rung") return RungUI.show();
    if (mode === "return") return StampUI.show();
    if (mode === "panel") return panel();
    if (mode === "lab") {
      trace = Evidence.stores[$("shop").selectedIndex];
      return ready(false, "시험 매장");
    }
    const jsonl = $("format").value === "feed";
    $("mock").hidden = !jsonl;
    $("files").multiple = jsonl;
    set(
      "feedNote",
      jsonl
        ? "발행 순서대로 원본 JSONL 2~32개를 선택하세요. 파일당 4 MiB, 합계 16 MiB, 동일한 단품 2,000개까지 비교합니다. 순서가 다르면 아래에서 바꾸세요."
        : "판매자 명령 watch가 만든 patrol-1 JSON 한 개를 선택하세요. 두 구역의 시간순 금액만 읽습니다. 개별 상품 원본은 지원하지 않습니다.",
    );
  }
  function queue() {
    const list = $("ordered");
    list.replaceChildren();
    const jsonl = $("format").value === "feed";
    $("read").disabled = jsonl ? files.length < 2 : files.length !== 1;
    files.forEach((file, i) => {
      const li = document.createElement("li");
      li.className = "row";
      const description = document.createElement("span");
      description.textContent = i + 1 + ". " + file.name;
      li.append(description);
      if (i)
        li.append(
          btn("앞으로", () => {
            [files[i], files[i - 1]] = [files[i - 1], files[i]];
            queue();
          }),
        );
      li.append(
        btn("빼기", () => {
          files.splice(i, 1);
          queue();
        }),
      );
      list.append(li);
    });
  }
  $("files").onchange = () => {
    const added = [...$("files").files];
    if (!added.length) return;
    const saved = files;
    clear();
    const jsonl = $("format").value === "feed";
    const next = jsonl ? [...saved, ...added] : added;
    if (
      next.length > (jsonl ? 32 : 1) ||
      next.some((x) => x.size === 0 || x.size > 4194304) ||
      next.reduce((a, f) => a + f.size, 0) > 16777216
    ) {
      set("status", "파일 수와 크기를 확인해 다시 선택하세요.");
      return;
    }
    files = next;
    queue();
  };
  $("read").onclick = async () => {
    const batch = files.slice(),
      token = ++session,
      jsonl = $("format").value === "feed";
    $("read").disabled = true;
    $("ordered").replaceChildren();
    files = [];
    try {
      const decoder = new TextDecoder("utf-8", { fatal: true });
      const values = [];
      for (const f of batch) {
        values.push(decoder.decode(await f.arrayBuffer()));
        if (session !== token) return;
      }
      if (jsonl) feed = PatrolFeed.parse(values);
      else trace = Patrol.parseTrace(values[0]);
      ready(jsonl, jsonl ? "보관 피드" : "내 관측");
    } catch (error) {
      if (token !== session) return;
      clear();
      set(
        "status",
        jsonl && /^파일 [0-9]+ · [0-9]+행 · /.test(error.message)
          ? error.message
          : "검사를 보류했습니다. UTF-8 인코딩과 파일 형식, 시점 순서를 확인하세요.",
      );
    }
  };
  function ready(usd, name) {
    us = usd;
    source = name;
    $("work").hidden = false;
    $("areaWrap").hidden = us;
    set("moneyLabel", us ? "배송 포함 한도 · USD" : "배송 포함 한도 · 원");
    $("budget").value = us ? "20.00" : "10000";
    update();
  }
  function update() {
    const value = $("budget").value;
    set("status", "");
    $("results").hidden = true;
    StampUI.invalidate();
    RungUI.invalidate();
    view = null;
    const budget = Number(value.replace(".", ""));
    if (
      !(us ? /^(0|[1-9][0-9]{0,9})\.[0-9]{2}$/ : /^[1-9][0-9]{0,11}$/).test(value) ||
      budget <= 0
    ) {
      set(
        "status",
        us
          ? "0보다 큰 달러 금액을 소수점 두 자리까지 입력하세요. 예를 들어 20.00입니다."
          : "한도를 1원 이상, 쉼표 없는 정수로 입력하세요.",
      );
      return;
    }
    const frames = us ? feed.frames : Patrol.project(trace, $("area").value);
    view = Signs.measure(frames, budget);
    if (mode === "input") StampUI.attach(frames, budget, us, source);
    const s = view.summary;
    $("results").hidden = false;
    if (mode === "input") RungUI.attach(frames, budget, us, source);
    set(
      "lead",
      !s.known
        ? "비교할 자료가 부족합니다"
        : s.tally.shipping
          ? "단가만 보면 첫 기회를 놓칩니다"
          : "배송비만으로 새로 진입한 상품은 없습니다",
    );
    set(
      "reason",
      s.steps + "회 관측 · " + s.size + "개 상품 · 미상으로 제외 " + s.tally.unknown + "개",
    );
    set("nFirst", s.known ? s.firsts + " / " + s.known : "—");
    set("nFee", s.known ? s.tally.shipping + "개" : "—");
    set("source", source + " · " + s.steps + "회");
    set(
      "note",
      us
        ? "전체 관측에서 배송비 미기재 " +
            feed.counts.missingFee +
            "건, 재고 미상 " +
            feed.counts.unknown +
            "건입니다. 한 번이라도 미상이면 그 상품은 전체 비교에서 제외합니다."
        : "전체 " +
            s.known +
            "개 중 처음부터 가능 " +
            s.tally.start +
            "개, 이후 첫 진입 " +
            (s.firsts - s.tally.start) +
            "개입니다. 예산을 벗어났다가 돌아온 " +
            s.repeat +
            "회는 다시 세지 않았습니다.",
    );
    $("compare").replaceChildren();
    for (const [title, key] of [
      ["단가 기준 한 번", "once"],
      ["단가 변경마다", "changes"],
      ["사후 최적 " + (s.best.step + 1) + "회차", "best"],
      ["배송 변경 표시", "flag"],
      ["배송 포함 총액", "complete"],
    ]) {
      const v = s[key];
      add("compare", [title, v.timely, v.found, v.checks], key === "complete");
    }
    set(
      "meaning",
      "총액을 먼저 알면 개인 조회 " +
        s.complete.checks +
        "회로 " +
        s.firsts +
        "개를 찾을 수 있습니다. 배송료 변경 여부만 받으면 " +
        s.flag.checks +
        "회가 필요합니다. 모두 기록을 다시 계산한 값입니다.",
    );
    const hits = s.cadence[2].map((t) => t.found);
    set(
      "lag",
      "두 회차에 한 번만 읽으면 시작 위치에 따라 " +
        (hits[0] === hits[1] ? hits[0] : Math.min(...hits) + "~" + Math.max(...hits)) +
        "개를 찾습니다. 한도와 관계없이 배송비만으로 처음 진입할 수 있는 금액대가 있는 상품은 " +
        s.anyBudget +
        "개입니다.",
    );
    const menu = $("inspect");
    menu.replaceChildren();
    for (const r of view.items)
      menu.add(
        new Option(
          label(r.id) +
            " · " +
            (r.first >= 0 ? r.first + 1 + "회" : r.kind === "unknown" ? "미상" : "진입 없음"),
          String(r.id),
        ),
      );
    pick(
      (
        view.items.find((r) => r.kind === "shipping") ??
        view.items.find((r) => r.first >= 0) ??
        view.items[0]
      ).id,
    );
  }
  function pick(id) {
    selected = id;
    offset = Math.floor((id - 1) / 8) * 8;
    $("inspect").value = String(id);
    const row = view.items[id - 1];
    const words = [label(id), kind[row.kind]];
    if (row.first >= 0) {
      const t = row.first,
        [p, f] = row.track[t];
      words.push(
        t +
          1 +
          "회차에 상품가 " +
          cash(p) +
          " · 배송비 " +
          cash(f) +
          " · 합계 " +
          cash(p + f) +
          "입니다.",
      );
      if (row.band) {
        words.push(
          "직전 배송비는 " +
            cash(row.track[t - 1][1]) +
            "입니다. 이 회차에 처음 들어오는 한도는 " +
            cash(row.band[0]) +
            "~" +
            cash(row.band[1]) +
            "입니다.",
        );
      }
    }
    if (row.bands?.length && !row.band)
      words.push(
        "배송비 변경으로 처음 진입할 수 있는 별도 한도 예시 " +
          cash(row.bands[0][1]) +
          "~" +
          cash(row.bands[0][2]) +
          " · " +
          (row.bands[0][0] + 1) +
          "회차",
      );
    set("detail", words.join(" · "));
    draw();
  }
  function draw() {
    const lines = $("lines");
    lines.replaceChildren();
    const n = view.items.length;
    $("prev").disabled = offset === 0;
    $("next").disabled = offset + 8 >= n;
    const chunk = Math.ceil(view.summary.steps / 40);
    set(
      "range",
      offset +
        1 +
        "–" +
        Math.min(offset + 8, n) +
        " / " +
        n +
        (chunk > 1 ? " · " + chunk + "회씩 묶음" : ""),
    );
    for (const r of view.items.slice(offset, offset + 8)) {
      const line = document.createElement("div");
      line.className = "strip";
      line.setAttribute("aria-current", String(r.id === selected));
      const link = btn(label(r.id), () => pick(r.id));
      line.append(link);
      const cells = document.createElement("div");
      cells.className = "cells";
      const alt = r.first >= 0 ? r.first + 1 + "회차 진입" : kind[r.kind];
      link.setAttribute("aria-label", label(r.id) + " " + alt);
      for (let i = 0; i < r.track.length; i += chunk) {
        const slice = r.track.slice(i, i + chunk),
          block = document.createElement("b");
        const hasFirst = r.first >= i && r.first < i + chunk;
        const cls = hasFirst
          ? "first"
          : slice.some((q) => q === "?" || q?.[1] === null)
            ? "unknown"
            : slice.some((q) => q && q[0] + q[1] <= view.budget)
              ? "hit"
              : slice.every((q) => !q)
                ? "out"
                : "";
        block.className = cls;
        block.title =
          i +
          1 +
          (chunk > 1 ? "–" + (i + slice.length) : "") +
          "회 · " +
          { first: "첫 진입", unknown: "미상", hit: "예산 이내", out: "비활성", "": "초과" }[cls];
        cells.append(block);
      }
      line.append(cells);
      lines.append(line);
    }
  }
  $("save").onclick = () => {
    if (!view) return;
    const payload = {
      version: "patrol-report-1",
      format: us ? "usd" : $("area").value,
      source,
      budgetMinor: view.budget,
      counts: us ? feed.counts : undefined,
      ...view.summary,
    };
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }),
    );
    a.download = "offerwatch-patrol.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  function panel() {
    const data = Evidence.panels[$("year").selectedIndex],
      pct = $("discount").value.slice(0, -1),
      x = data[pct],
      h = +$("hour").value;
    const s = x.schedule["24"];
    set("pubTitle", "배송 포함 " + pct + "% 이상 인하");
    set("pubNote", fmt(data.counts.complete) + "개 상품·판매자·날짜 조합");
    set("pubHits", fmt(x.hits) + "건");
    set("pubFee", ((100 * x.shipping) / x.hits).toFixed(1) + "%");
    const bars = $("schedule");
    bars.replaceChildren();
    s.forEach((y, t) => {
      const b = btn("", () => {
        $("hour").value = String(t);
        panel();
        bars.children[t].focus({ preventScroll: true });
      });
      b.style.height = (100 * y) / x.hits + "%";
      b.title = t + "시 · " + fmt(y) + "건";
      b.setAttribute("aria-label", b.title);
      b.setAttribute("aria-pressed", String(t === h));
      bars.append(b);
    });
    set(
      "answer",
      h +
        "시대에 " +
        fmt(s[h]) +
        "건 발견 · " +
        ((100 * s[h]) / x.hits).toFixed(1) +
        "%. 가장 많이 찾은 시간대는 " +
        s.indexOf(Math.max(...s)) +
        "시입니다.",
    );
    $("publicTable").replaceChildren();
    for (const [title, found, cost] of [
      ["매 시간", x.hits, x.hourlyChecks],
      ["단가 변경", x.changeHits, x.changeChecks],
      ["직전 배송료", x.previousHits, x.previousChecks],
      ["배송 변경 표시", x.markHits, x.markChecks],
      ["배송 포함 총액", x.hits, x.hits],
    ])
      add("publicTable", [title, found, cost], title === "배송 변경 표시");
    set(
      "cost",
      "변경 표시를 받으면 단가 변경 방식보다 조회가 " +
        (100 * (1 - x.markChecks / x.changeChecks)).toFixed(1) +
        "% 줄고 " +
        fmt(x.hits - x.changeHits) +
        "건을 더 찾습니다. 신호가 모두 도착한다고 가정했습니다.",
    );
  }
  for (const el of document.querySelectorAll("[data-mode]"))
    el.onclick = () => swap(el.dataset.mode);
  $("shop").onchange = clear;
  $("area").onchange = update;
  $("format").onchange = clear;
  $("clear").onclick = clear;
  $("budget").oninput = update;
  $("reset").onclick = () => ready(us, source);
  $("prev").onclick = () => pick(offset - 7);
  $("next").onclick = () => pick(offset + 9);
  $("inspect").onchange = () => pick(+$("inspect").value);
  $("year").onchange = $("discount").onchange = $("hour").oninput = panel;
  $("mock").onclick = () => {
    clear();
    feed = PatrolFeed.parse(Evidence.demo);
    ready(true, "가상 예시");
  };
  const initial = () =>
    swap(location.hash === "#rung" ? "rung" : location.hash === "#return" ? "return" : "lab");
  window.addEventListener("hashchange", initial);
  initial();
})();
