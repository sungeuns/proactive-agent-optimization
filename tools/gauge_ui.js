"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const fmt = (x) => x.toLocaleString("ko-KR");
  const mk = (name, word, cls) => {
    const el = document.createElement(name);
    if (word !== undefined) el.textContent = word;
    if (cls) el.className = cls;
    return el;
  };
  const shops = JSON.parse($("screen").textContent);
  const labels = {
    slots: "상품가 HTML · 분산 확인",
    every: "상품가 HTML · 매번 확인",
    sample: "권역별 표본 2개",
    memory: "메모리 총액 · HTML",
    table: "API 총액 · HTML",
    json: "API 총액 · JSON",
  };
  const sum = (a, k, i) => a.reduce((n, s) => n + s[k][i], 0);
  function score() {
    const data = $("shop").value === "all" ? shops : [shops[+$("shop").value]];
    const metric = +$("metric").value;
    const n = data.length * 48;
    $("scores").replaceChildren();
    for (const [k, label] of Object.entries(labels)) {
      const line = mk("div", undefined, "row " + k),
        track = mk("div", undefined, "track"),
        fill = mk("div");
      const v = sum(data, k, metric);
      fill.style.width = (100 * v) / n + "%";
      track.append(fill);
      line.append(
        mk("span", label),
        track,
        mk("b", v + " / " + n),
        mk("small", "개인 " + fmt(sum(data, k, 0)) + "회"),
      );
      $("scores").append(line);
    }
    $("explain").textContent =
      (metric === 2
        ? "첫 기회를 기준으로 합니다. "
        : "처음 놓쳤어도 다음에 다시 예산에 들면 셉니다. ") +
      "같은 총액 상한을 담은 HTML과 JSON의 성공 건수는 같았습니다. 1인당 한 번만 확인한 경우와 매번 추가 확인을 허용한 경우를 구분해 보세요.";
  }
  function model() {
    const n = +$("people").value;
    const p = sum(shops, "every", 0),
      q = sum(shops, "json", 0);
    const seller = 2 * 12 * 48 * 2;
    const min = Math.floor(seller / (p - q)) + 1;
    $("num").textContent = n + "명";
    $("alone").textContent = fmt(p * n) + "회";
    $("shared").textContent = fmt(seller + q * n) + "회";
    $("cross").textContent =
      "매장이 " +
      fmt(seller) +
      "건을 준비하고 개인이 " +
      fmt(q * n) +
      "건을 확인합니다. 이 조건에서는 상품당 " +
      min +
      "명부터 함께 쓴 쪽의 전체 조회가 줄어듭니다.";
  }
  const [totals, measured] = JSON.parse($("boundaries").textContent);
  const even = Array.from({ length: 16 }, (_, i) => 9940 + Math.floor(((2 * i + 1) * 101) / 32));
  $("evenList").textContent = even.map((v) => fmt(v) + "원").join(" · ");
  function boundaries() {
    const b = +$("cap").value;
    const cuts = [9999, 10000, 10001];
    const upper = (x) => Math.ceil(x / 500) * 500;
    const opt = {
      rounded: ["500원 단위 올림", upper],
      paired: ["정각과 1원 아래", (x) => Math.min(upper(x), upper(x + 1) - 1)],
      bands: ["세 기준", (x) => cuts.find((k) => x <= k) ?? Infinity],
    };
    const entries = totals.filter(([initial, values]) => initial > b && values.some((x) => x <= b));
    const available = even.filter((k) => k <= b).at(-1);
    const found = entries.filter(([, values]) => values.find((x) => x <= b) <= available).length;
    $("spread").textContent =
      "기존 기록으로 계산한 첫 기회는 " +
      found +
      " / " +
      entries.length +
      "건입니다. " +
      (available === undefined
        ? "이 예산 이하의 공개 기준이 없습니다."
        : "예산 이하에서 가장 가까운 기준은 " + fmt(available) + "원입니다.");
    $("capWon").textContent = fmt(b) + "원";
    $("caps").replaceChildren();
    $("method").textContent = measured[b] ? "새 카트와 화면 측정" : "기존 금액으로 계산";
    for (const el of document.querySelectorAll(".choices button"))
      el.setAttribute("aria-pressed", String(+el.value === b));
    for (const [key, [label, up]] of Object.entries(opt)) {
      const n = measured[b]
        ? measured[b][key]
        : entries.filter(([, values]) => up(values.find((x) => x <= b)) <= b).length;
      const row = mk("div", undefined, "row"),
        track = mk("div", undefined, "track"),
        bar = mk("div");
      bar.style.width = (entries.length ? (100 * n) / entries.length : 0) + "%";
      track.append(bar);
      row.append(mk("span", label), track, mk("b", n + " / " + entries.length));
      $("caps").append(row);
    }
    $("description").textContent =
      "시작할 때 예산을 초과했다가 처음 예산에 든 상품이 " +
      entries.length +
      "개입니다. " +
      (measured[b]
        ? "첫 회차에 500ms 이상 정확한 금액이 보인 수입니다."
        : "보관한 금액에 각 규칙을 적용해 첫 기회에 확인할 수 있는 수를 셌습니다. 실제 화면은 측정하지 않았습니다.");
  }
  $("cap").oninput = boundaries;
  for (const v of document.querySelectorAll(".choices button"))
    v.onclick = () => {
      $("cap").value = v.value;
      boundaries();
    };
  boundaries();

  const timeline = JSON.parse($("timed").textContent);
  const totalCarts = (key) => timeline.reduce((sum, [c]) => sum + (c[key] ?? 0), 0);
  const direct = totalCarts("direct");
  const byName = {
    direct: "상품가 · 매번 확인",
    full: "전수 · 세 기준",
    group: "묶음 · 세 기준 JSON",
    markup: "묶음 · 세 기준 HTML",
    wide: "묶음 · 16개 기준",
  };
  function timing() {
    const elapsed = +$("elapsed").value;
    $("atText").textContent = fmt(elapsed) + "ms";
    $("basisScores").replaceChildren();
    for (const [name, title] of Object.entries(byName)) {
      const value = timeline
        .flatMap(([, items]) => items)
        .filter(([method, t]) => name === method && t <= elapsed).length;
      const cost =
        totalCarts(name) + (name === "direct" ? 0 : totalCarts(name === "full" ? "all" : "select"));
      const row = mk("div", undefined, "row"),
        track = mk("div", undefined, "track"),
        bar = mk("div");
      bar.style.width = (100 * value) / 96 + "%";
      track.append(bar);
      row.append(
        mk("span", title),
        track,
        mk("b", value + " / 96"),
        mk("small", "총 " + fmt(cost) + "회"),
      );
      $("basisScores").append(row);
    }
  }
  function coverage() {
    const n = +$("unknown").value;
    const sorted = timeline.map(([c]) => c.all - c.select).sort((a, b) => a - b);
    const base = totalCarts("select") + totalCarts("group");
    const lo = sorted.slice(0, n).reduce((acc, v) => acc + v, base);
    const hi = sorted
      .reverse()
      .slice(0, n)
      .reduce((acc, v) => acc + v, base);
    $("unknownText").textContent = n + " / 24회";
    $("basisDirect").textContent = fmt(direct) + "회";
    $("basisSum").textContent = (lo === hi ? fmt(lo) : fmt(lo) + "~" + fmt(hi)) + "회";
    $("basisExplain").textContent =
      "개인 확인 " +
      totalCarts("group") +
      "회를 포함한 예상치입니다. " +
      (hi < direct
        ? "이 경우에는 묶어서 확인하는 쪽이 더 적은 카트를 엽니다."
        : lo > direct
          ? "이 경우에는 개인이 매번 확인하는 쪽이 더 적은 카트를 엽니다."
          : "어느 회차인지에 따라 더 유리한 방법이 달라집니다.");
  }
  $("elapsed").oninput = timing;
  $("unknown").oninput = coverage;
  timing();
  coverage();
  let exceptions = null;
  function audit(raw, budget) {
    const result = Basis.inspect(raw, budget);
    const r = result.report;
    exceptions = result.exceptions;
    $("exportGroups").disabled = !exceptions.rows.length;
    $("groupDetail").textContent =
      "두 표본으로 놓친 총액 오류 " + fmt(exceptions.rows.length) + "건";
    if (exceptions.rows.length) {
      const [t, z, i, c, a, b, reason] =
        exceptions.rows.find((row) => row[6] === "missed") ?? exceptions.rows[0];
      $("groupExample").textContent =
        t +
        "회차 " +
        z +
        "권역에서 배송 등급 " +
        c +
        "의 " +
        a +
        "번과 " +
        b +
        "번을 확인했지만 " +
        i +
        "번 상품의 " +
        (reason === "missed"
          ? "예산 진입을 놓쳤습니다."
          : reason === "false"
            ? "예산 진입을 잘못 예상했습니다."
            : "총액이 예상과 달랐습니다.");
    }
    $("groupSummary").textContent =
      "권역과 배송 등급으로 나눈 " +
      fmt(r.groups) +
      "개 묶음에서 총액 변화가 서로 달랐던 묶음은 " +
      fmt(r.divergent) +
      "개입니다. 기준 회차의 전수 조회 " +
      fmt(r.baseline) +
      "건을 포함합니다.";
    for (const [key, title] of [
      ["one", "첫 상품 한 개"],
      ["guard", "두 상품과 추가 확인"],
      ["api", "전체 확인"],
    ]) {
      const p = r.policies[key];
      const el = mk("div", undefined, "policy"),
        top = mk("div", undefined, "line");
      top.append(mk("b", title), mk("span", "총 " + fmt(p.checks) + "회"));
      el.append(
        top,
        mk(
          "small",
          "예산 진입 누락 " +
            fmt(p.entriesMissed) +
            "건 · 잘못된 진입 " +
            fmt(p.falseEntries) +
            "건 · 총액 오류 " +
            fmt(p.mismatches) +
            "건",
        ),
      );
      $("groupChecks").append(el);
    }
  }
  const modes = JSON.parse($("transport").textContent);
  function delivery() {
    const { hist, fixed, direct, events, eligible } = modes[$("cadence").value];
    const lost = +$("loss").value / 100,
      retry = $("retry").value,
      method = $("rule").value;
    const failure = retry === "independent" ? lost * lost : lost;
    const expected = (key) => hist[key].reduce((sum, n, i) => sum + n * failure ** i, 0);
    const notices = expected(method);
    const first = eligible * (1 - failure);
    const hits = hist[method + "_hits"].reduce((a, b) => a + b, 0) - expected(method + "_hits");
    const total =
      fixed +
      3 * hits +
      notices * ((retry === "none" ? 1 : 1 + lost) + (1 - failure) * Number($("receipt").value));
    const pretty = (x) => x.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
    const relative = (n) => ((n * first) / (total * eligible)).toFixed(2);
    $("lossText").textContent = $("loss").value + "%";
    $("onTime").textContent = pretty(first) + " / " + fmt(eligible);
    $("ever").textContent = pretty(hits) + " / " + fmt(eligible);
    $("requests").textContent =
      "총 " +
      fmt(Math.round(total)) +
      "요청으로 첫 기회 한 건을 잡는 데 평균 " +
      pretty(total / first) +
      "요청이 듭니다.";
    $("comparison").textContent =
      "현재 방법의 첫 기회당 요청 수를 1로 두면 정기 확인은 " +
      relative(direct) +
      "배, 요금 구간별 최저가 공지는 " +
      relative(events) +
      "배입니다. 두 비교 방식은 각각 " +
      fmt(direct) +
      "회와 " +
      fmt(events) +
      "회로 " +
      fmt(eligible) +
      "건을 잡는다고 가정합니다.";
  }
  for (const id of ["cadence", "rule", "retry", "receipt", "loss"]) $(id).oninput = delivery;
  delivery();
  const policies = {
    one: "권역당 한 개",
    byClass: "배송 등급별 한 개",
    sweep: "상품별 점검",
    api: "실제 카트 전수",
  };
  let local = null,
    turn = 0,
    access = null;
  function reset(message) {
    access = null;
    exceptions = null;
    $("exportGroups").disabled = true;
    $("groupDetail").textContent = $("groupExample").textContent = "";
    $("results").hidden = true;
    for (const k of ["summary", "diff", "policies", "preview", "groupSummary", "groupChecks"])
      $(k).replaceChildren();
    $("error").textContent = message;
    $("error").hidden = !message;
  }
  function calculate() {
    reset("");
    const src = $("source").value;
    const raw = src === "local" ? local : $(src).textContent;
    if (!raw) {
      reset("비교 기록을 다시 선택하세요.");
      return;
    }
    try {
      const amount = $("budget").valueAsNumber;
      const r = Gauge.analyze(raw, amount);
      audit(raw, amount);
      const { items, entries, zones, frames, cases, changes } = r;
      $("summary").textContent =
        fmt(cases) +
        "건을 비교했습니다. 총액 변경 " +
        fmt(changes) +
        "건 중 " +
        fmt(entries) +
        "건이 새로 예산 안에 들었습니다.";
      for (const [key, label] of Object.entries(policies)) {
        const p = r.policies[key];
        const block = mk("div", undefined, "policy");
        const top = mk("div", undefined, "line");
        top.append(
          mk("b", label),
          mk(
            "span",
            entries
              ? "예산 진입 " + fmt(p.entriesFound) + " / " + fmt(entries) + "건"
              : "예산 진입 없음",
          ),
        );
        const track = mk("div", undefined, "track");
        const fill = mk("div");
        fill.style.width = 100 * (p.entryRate ?? 0) + "%";
        track.append(fill);
        block.append(
          top,
          track,
          mk(
            "small",
            "점검 " +
              fmt(p.probes) +
              "건 · 변경 누락 " +
              fmt(p.missed) +
              "건 · 불필요한 후보 " +
              fmt(p.extra) +
              "건",
          ),
        );
        $("policies").append(block);
      }
      const input = JSON.parse(raw).frames;
      const rows = [];
      for (let t = 0; t < frames; t++)
        for (let z = 0; z < zones; z++)
          for (let i = 0; i < items; i++) {
            const [actual, predicted] = input[t][z][i];
            if (actual !== predicted) rows.push([t + 1, z + 1, i + 1, predicted, actual]);
          }
      $("diff").textContent =
        "기준 회차 " +
        fmt(r.baselineMismatches) +
        "건, 이후 회차 " +
        fmt(r.methodMismatches) +
        "건이 달랐습니다. " +
        (rows.length
          ? "저장 파일에는 회차, 권역과 상품의 순번 및 두 총액이 포함됩니다."
          : "다른 상품이나 다음 회차의 가격까지 보장하지 않습니다.");
      if (rows.length) {
        const table = mk("table"),
          head = mk("thead"),
          tr = mk("tr"),
          body = mk("tbody");
        const caption = mk(
          "caption",
          "처음 " + Math.min(5, rows.length) + "건 · 순번은 1부터 시작",
        );
        for (const name of ["회차", "권역", "상품", "점검액", "실제액"]) tr.append(mk("th", name));
        head.append(tr);
        for (const r of rows.slice(0, 5)) {
          const line = mk("tr");
          r.forEach((v, i) => line.append(mk("td", i < 3 ? v : fmt(v) + "원")));
          body.append(line);
        }
        table.append(caption, head, body);
        $("preview").append(table);
      }
      access = rows;
      $("export").disabled = !rows.length;
      $("results").hidden = false;
    } catch {
      reset(
        "0원 이상 정수 예산과 매장 기록 형식을 확인하세요. 읽을 수 없는 기록은 사용하지 않습니다.",
      );
    }
  }
  $("exportGroups").onclick = () => {
    if (!exceptions?.rows.length) return;
    const link = mk("a");
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(exceptions)], { type: "application/json" }),
    );
    link.download = "offerwatch-group-exceptions.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  $("template").onclick = () => {
    const blob = new Blob([Gauge.toCSV($("small").textContent)], {
      type: "text/csv;charset=utf-8",
    });
    const link = mk("a");
    link.href = URL.createObjectURL(blob);
    link.download = "offerwatch-example.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  $("export").onclick = () => {
    if (!access?.length) return;
    const blob = new Blob(
      [
        JSON.stringify({
          columns: ["frame", "zone", "item", "estimatedKRW", "actualKRW"],
          rows: access,
        }),
      ],
      { type: "application/json" },
    );
    const link = mk("a");
    link.href = URL.createObjectURL(blob);
    link.download = "offerwatch-differences.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  $("file").onchange = async () => {
    const file = $("file").files[0];
    if (!file) return;
    const id = ++turn;
    local = null;
    $("file").value = "";
    $("source").options[2].disabled = false;
    $("source").value = "local";
    reset("");
    try {
      if (!file.size || file.size > 8000000 || !/[.](json|csv)$/i.test(file.name)) throw Error();
      const input = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        await file.arrayBuffer(),
      );
      if (id !== turn) return;
      const raw = /[.]csv$/i.test(file.name) ? Gauge.fromCSV(input) : input;
      Gauge.analyze(raw, 0);
      local = raw;
      calculate();
    } catch {
      if (id === turn) reset("파일 크기, CSV 또는 JSON 형식과 비어 있는 값이 있는지 확인하세요.");
    }
  };
  $("load").onclick = () => $("file").click();
  $("source").onchange = () => {
    ++turn;
    if ($("source").value !== "local") {
      local = null;
      $("source").options[2].disabled = true;
    }
    calculate();
  };
  $("budget").oninput = calculate;
  $("shop").onchange = score;
  $("metric").onchange = score;
  $("people").oninput = model;
  score();
  model();
  calculate();
})();
