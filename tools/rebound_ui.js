"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("evidence").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
  const make = (tag, txt, css) => {
    const el = document.createElement(tag);
    if (txt !== undefined) el.textContent = txt;
    if (css) el.className = css;
    return el;
  };
  const prices = {
    store: [data.price, 7, 1],
    higher: [[10100, 9999, 10100, 10000, 10025, 10000], 2, 1],
    double: [[10300, 9900, 9900, 9900, 10200], 2, 2],
    once: [[10200, 10000, 10200, 10050], 2, 1],
  };
  let exportable = null;
  const seq = (n) => n + 1 + "회차";
  function fillSelect(control, first, last, at) {
    const choices = [];
    for (let i = first; i <= last; i++)
      choices.push(new Option(i === 0 ? "중단 없음" : i + (first ? "회차" : "회"), i));
    control.replaceChildren(...choices);
    control.value = String(Math.min(last, Math.max(first, at)));
  }
  function series(id = "series") {
    const tokens = $(id)
      .value.split(",")
      .map((s) => s.trim());
    if (tokens.length > 12 || tokens.some((t) => !/^(-|0|[1-9][0-9]{0,11})$/.test(t))) return null;
    return tokens.map((t) => (t === "-" ? null : Number(t)));
  }
  function references() {
    const refs = series("anchors") || [];
    const amounts = [...new Set(refs.filter((x) => x !== null))];
    $("reference").replaceChildren(
      ...amounts.map((v) => new Option(fmt(v) + "원", String(v))),
      new Option("확인 불가", "unknown"),
    );
  }
  function discount(list, budget, win) {
    const refs = series("anchors");
    if (!refs) {
      $("seller").textContent = "등록 전 총액을 정수 또는 - 로 1~12개 입력하세요.";
      $("device").textContent = "";
      return;
    }
    const program = $("program").value;
    const standard = Rebound.schedule(list, 2);
    const seller = OfferWatchDrop.schedule(list, refs, program);
    const rounds = seller.length ? seller.map(seq).join(", ") : "없음";
    $("seller").textContent =
      "매장 발행 · 일반 " +
      standard.length +
      "건 → 할인 구독 " +
      seller.length +
      "건. 발행 회차는 " +
      rounds;
    const ref = $("reference").value;
    const anchor = ref === "unknown" ? null : Number(ref);
    const chosen = OfferWatchDrop.choose(refs, program, anchor, budget);
    const found = win(chosen === "all" ? standard : seller);
    const route =
      chosen === "all"
        ? anchor === null
          ? "기준가를 확인할 수 없어 일반 공지를 씁니다."
          : "예산이 할인 조건을 벗어나 일반 공지를 씁니다."
        : "기기의 예산이 할인 조건에 맞아 할인 공지를 씁니다.";
    $("device").textContent =
      route +
      " " +
      (found === undefined
        ? "기기가 켜진 동안 예산에 맞는 공지를 받지 못합니다."
        : seq(found) + "에 " + fmt(list[found]) + "원을 확인합니다.");
  }
  function load() {
    const key = $("example").value;
    $("own").hidden = key !== "local";
    if (key !== "local") {
      const [history, start, gap] = prices[key];
      $("series").value = history.join(", ");
      fillSelect($("start"), 1, history.length, start);
      fillSelect($("gap"), 0, history.length - start + 1, gap);
    }
    calculate();
  }
  function calculate() {
    exportable = null;
    $("live").hidden = true;
    $("download").disabled = true;
    const list = series();
    const raw = $("budget").value;
    $("error").hidden = false;
    if (!list || !/^(0|[1-9][0-9]{0,11})$/.test(raw)) {
      $("seller").textContent = "위의 가격표와 예산을 먼저 확인하세요.";
      $("device").textContent = "";
      $("error").textContent =
        "총액과 예산은 12자리 이내의 정수로 적어 주세요. 가격표에는 1~12개 값을 넣을 수 있습니다.";
      return;
    }
    const budget = Number(raw);
    fillSelect($("start"), 1, list.length, +$("start").value);
    const t = +$("start").value - 1;
    fillSelect($("gap"), 0, list.length - t, +$("gap").value);
    const length = +$("gap").value,
      span = +$("span").value;
    const down = (i) => i >= t && i < t + length;
    const valid = (i) => list[i] !== null && list[i] <= budget;
    const ids = list.map((_, i) => i).filter((i) => list[i] !== null);
    const first = ids.find((i) => valid(i));
    const possible = ids.find((i) => valid(i) && !down(i));
    const signal = ReboundWindow.schedule(list, span);
    const choices = [
      ["새 최저가만", Rebound.schedule(list, 1)],
      ["두 기회 남기기", Rebound.schedule(list, 2)],
      ["연속 " + span + "회 중단 대비", signal],
      ["관측할 때마다", ids],
    ];
    $("prices").replaceChildren();
    for (const [i, v] of list.entries()) {
      const muted = down(i);
      const tile = make(
        "li",
        undefined,
        muted ? "down" : i === possible ? "win" : valid(i) ? "ok" : "",
      );
      tile.append(
        make("span", seq(i)),
        make("b", v === null ? "미관측" : fmt(v) + "원"),
        make(
          "small",
          muted
            ? "기기 꺼짐"
            : v === null
              ? "총액 없음"
              : i === possible
                ? "첫 수신 가능"
                : valid(i)
                  ? "예산 이내"
                  : "예산 초과",
        ),
      );
      $("prices").append(tile);
    }
    const win = (s) => s.find((i) => valid(i) && !down(i));
    discount(list, budget, win);
    const a = win(choices[0][1]),
      b = win(choices[1][1]);
    $("headline").textContent =
      first === undefined
        ? "예산 이내의 관측이 없습니다"
        : possible === undefined
          ? "기기가 켜진 동안 기회가 없습니다"
          : seq(possible) + "에 " + fmt(list[possible]) + "원을 확인할 수 있습니다";
    $("subline").textContent =
      first === undefined
        ? "예산을 올리거나 다른 가격표를 골라 보세요."
        : possible === undefined
          ? "새 가격이 확인될 때까지 이전 할인 금액은 표시하지 않습니다."
          : a !== possible && b === possible
            ? "새 최저가만 알리면 이 회차를 놓칩니다. 두 기회를 남기면 기기가 읽을 수 있습니다."
            : a === possible
              ? "새 최저가만 보내도 이 시점에 도달합니다."
              : "첫 두 기회를 모두 놓칠 수 있습니다. 예상 중단 길이별 결과를 확인하세요.";
    $("rules").replaceChildren();
    for (const [name, indices] of choices) {
      const row = make("div", undefined, "plan");
      const hit = win(indices);
      const result = hit === undefined ? "예산 내 수신 없음" : seq(hit) + "에 확인";
      const ticks = make("div", undefined, "ticks");
      for (let i = 0; i < list.length; i++) {
        const sent = indices.includes(i);
        const one = make(
          "span",
          sent ? (i === hit ? "✓" : down(i) ? "×" : "●") : "·",
          !sent ? "idle" : i === hit ? "hit" : down(i) ? "lost" : "",
        );
        one.title =
          seq(i) +
          " " +
          (!sent ? "발송 없음" : down(i) ? "중단 중 발송" : i === hit ? "확인 가능" : "발송");
        one.setAttribute("aria-label", one.title);
        ticks.append(one);
      }
      const title = make("div", undefined, "line");
      title.append(make("b", name), make("span", indices.length + "건 발행"));
      row.append(title, ticks, make("strong", result, hit === undefined ? "quiet" : "value"));
      $("rules").append(row);
    }
    exportable = {
      rounds: list.length,
      maxConsecutiveGap: span,
      emitRounds: signal.map((i) => i + 1),
    };
    $("outnote").textContent =
      (length > span ? "실제 중단이 대비한 길이를 넘었습니다. " : "") +
      "파일은 1부터 시작하는 공지 회차와 대비 조건만 담습니다. 가격, 예산과 기기의 실제 중단 시점은 저장하지 않습니다.";
    $("download").disabled = false;
    $("error").hidden = true;
    $("live").hidden = false;
  }
  $("reset").onclick = () => {
    $("example").value = "store";
    $("budget").value = "10000";
    $("span").value = "2";
    $("program").value = "strict";
    $("anchors").value = $("anchors").defaultValue;
    references();
    load();
  };
  $("download").onclick = () => {
    if (!exportable) return;
    const a = make("a");
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(exportable)], { type: "application/json" }),
    );
    a.download = "offerwatch-rounds.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  $("example").onchange = load;
  $("reference").onchange = $("program").onchange = calculate;
  $("anchors").oninput = () => {
    references();
    calculate();
  };
  for (const id of ["gap", "start", "budget", "series", "span"]) $(id).oninput = calculate;
  function bar(root, label, num, max, note) {
    const row = make("div", undefined, "bar");
    const title = make("div", undefined, "line");
    title.append(make("span", label), make("b", fmt(num) + " / " + fmt(max)));
    const track = make("div", undefined, "track"),
      part = make("div");
    part.style.width = (max ? (100 * num) / max : 0) + "%";
    track.append(part);
    row.append(title, track);
    if (note) row.append(make("small", note));
    $(root).append(row);
  }
  function real() {
    const pick = $("stop").value;
    const rows = pick === "all" ? Object.values(data.shops) : [data.shops[pick]];
    const sum = (fn) => rows.reduce((n, r) => n + fn(r), 0);
    const n = sum((r) => r.lost),
      m = sum((r) => r.another);
    $("missed").textContent =
      "첫 기회에 멈춘 " +
      n +
      "건 중 " +
      m +
      "건에 다음 기회가 있었습니다. " +
      (n - m) +
      "건은 첫 할인으로 끝났습니다.";
    $("real").replaceChildren();
    for (const [k, t] of [
      ["low", "새 최저가만"],
      ["pull", "새 최저가와 복귀 직후 조회"],
      ["two", "두 기회 · JSON"],
      ["html", "두 기회 · HTML"],
      ["all", "매회 공지"],
    ])
      bar(
        "real",
        t,
        sum((r) => r.counts[k]),
        m,
      );
    $("fast").textContent =
      "첫 할인이 끝나기 전에 다시 시작한 별도 실험에서는 " +
      n +
      "건 중 " +
      sum((r) => r.counts.fast) +
      "건을 첫 기회에 표시했습니다.";
  }
  function replay() {
    const { eligible, series } = data.archive[$("period").value];
    const mode = $("loss").value;
    const missed = mode === "first";
    const n = missed ? series["1"].skips[0][0] : eligible;
    $("population").textContent = missed
      ? "첫 기회가 있던 " +
        fmt(eligible) +
        "건 중 " +
        fmt(n) +
        "건에 다음 기회가 있었습니다. 첫 공지를 반드시 잃는 조건입니다."
      : "첫 기회가 있던 " +
        fmt(eligible) +
        "건 중 처음에 전달되는 기대값은 모든 방식에서 " +
        fmt(n * (1 - Number(mode) / 100)) +
        "건입니다.";
    $("replay").replaceChildren();
    for (const [k, title] of [
      ["1", "새 최저가만"],
      ["2", "두 기회"],
      ["3", "세 기회"],
      ["68", "매회 공지"],
    ]) {
      const cell = series[k];
      const total = missed
        ? cell.skips[0][2]
        : cell.hist.reduce((sum, a, i) => sum + a * (1 - (Number(mode) / 100) ** i), 0);
      bar("replay", title, total, n, fmt(cell.attempts) + "회 전송 시도");
    }
  }
  $("stop").onchange = real;
  function expenses() {
    const { poll, two, drop, five, all_drop, items, days } = data.cost;
    const setup = $("setup").value;
    $("surcharge").hidden = setup !== "manual";
    $("costs").replaceChildren();
    if (setup === "manual" && !/^(0|[1-9][0-9]{0,8})$/.test($("more").value)) {
      $("cutoff").textContent = "추가 요청을 9자리 이내 정수로 입력하세요.";
      return;
    }
    const extra = { ready: 0, items, days, manual: Number($("more").value) }[setup];
    const threshold = Math.floor(poll / 10) - drop;
    $("cutoff").textContent =
      "하락 구독에 추가 " +
      fmt(extra) +
      "회 반영 · 두 기회를 남길 때 직접 조회 요청의 " +
      ((100 * (drop + extra)) / poll).toLocaleString("ko-KR", { maximumFractionDigits: 2 }) +
      "%입니다. 10분의 1 이내를 유지하는 추가 비용 한도는 " +
      fmt(threshold) +
      "회입니다. " +
      (extra > threshold ? "한도를 넘었습니다." : "한도 이내입니다.");
    const rows = [
      ["조건 없이 두 기회", two],
      ["할인 후보 전부 공지", all_drop + extra],
      ["할인 후보 중 첫 두 기회", drop + extra],
      ["5% 이상 할인 후보 중 첫 두 기회", five + extra],
    ];
    const maximum = Math.max(...rows.map(([, n]) => n));
    $("costs").append(
      make("small", "직접 조회 " + fmt(poll) + "회 · 가장 긴 막대가 " + fmt(maximum) + "회입니다."),
    );
    for (const [title, n] of rows) {
      const item = make("div", undefined, "bar");
      const row = make("div", undefined, "line");
      row.append(make("span", title), make("b", fmt(n) + "회"));
      const line = make("div", undefined, "track"),
        fill = make("div");
      fill.style.width = (n / maximum) * 100 + "%";
      line.append(fill);
      item.append(row, line);
      $("costs").append(item);
    }
  }
  $("setup").onchange = $("more").oninput = expenses;
  $("period").onchange = $("loss").onchange = replay;
  references();
  load();
  real();
  replay();
  expenses();
})();
