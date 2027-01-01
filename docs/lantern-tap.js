"use strict";

const keys = ["all", "current", "boundary", "pair", "every"];
const titles = [
  "모든 변경 읽기",
  "하락 때 현재값",
  "한도 일치도 활용",
  "하락 전후 합계",
  "예산 안 하락마다",
];
const fmt = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
const won = (n) => fmt(n) + "원";
const causes = {
  start: "가입",
  signal: "매장 저장 신호",
  timer: "예정 종료 타이머",
};
function assess(trace, i, budget) {
  const row = trace[i],
    before = i ? trace[i - 1].total : null;
  let last = i - 1;
  while (last > 0 && !trace[last].drop) last--;
  const known = i ? trace[last].total : null;
  const eligible = row.total <= budget;
  const drop = row.drop && eligible;
  const entry = drop && before > budget;
  const simple = drop && known > budget;
  const certain = simple || (drop && row.total === budget);
  return { known, before, entry, check: [entry, simple, certain, entry, drop] };
}
function summary(trace) {
  return {
    entries: trace.filter((r) => r.live).length,
    drops: trace.filter((r) => r.drop).length,
    steps: trace.length,
  };
}
function counts(trace, metric) {
  return keys.map((k) =>
    trace.reduce((sum, row) => sum + row.lanes[k][metric], 0),
  );
}
function costs(panel, span, watches, mode, events, join) {
  const label = span + "/visible/" + watches;
  return ["1", "2"].map((run) => {
    const { cost, sessions } = panel.source[run].groups[label];
    const v = (name) => cost[mode + "_" + name];
    const extra = events === "extended";
    const rows =
      v("drop") +
      (extra
        ? ["flags", "back", "gone", "new"].reduce((n, k) => n + v(k), 0)
        : 0) +
      (join ? v("initial") : 0);
    const messages =
      v(extra ? "messages" : "bursts") + (join ? v("channels") : 0);
    const direct = Number(watches) * (Number(span) + Number(join)) * sessions;
    return {
      year: 2013 + Number(run),
      sessions,
      rows,
      messages,
      direct,
      outside: 100 * (1 - cost.item_drop / v("drop")),
    };
  });
}
function factor(direct, cost) {
  if (!cost) return "수신 없음";
  if (cost === direct) return "동일";
  return (
    (Math.max(direct, cost) / Math.min(direct, cost)).toFixed(2) +
    "배 " +
    (cost < direct ? "적음" : "많음")
  );
}
function start({ trace, panel }) {
  const el = (id) => document.getElementById(id);
  function add(parent, name, text = "", cls = "") {
    const node = document.createElement(name);
    node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  }
  const presets = {
    again: 5,
    inside: 2,
    free: 11,
    exact: 17,
    timer: trace.length - 1,
  };
  let index = presets.again;
  function choose(i, reset = false) {
    index = i;
    if (reset) el("budget").value = "100000";
    const cap = Number(el("budget").value),
      row = trace[i];
    const { known, before, entry, check } = assess(trace, i, cap);
    const [, simple, certain] = check;
    const cause = causes[row.cause];
    const title = !i
      ? "등록 가격을 기억합니다."
      : !row.drop
        ? "하락 신호를 보내지 않았습니다."
        : row.total > cap
          ? "가격이 내렸지만 예산 밖입니다."
          : entry
            ? "새 기회입니다."
            : "기존 할인이 이어졌습니다.";
    const reason = !i
      ? "첫 합계를 기기에 저장합니다. 첫날부터 예산 안이어도 새 기회로 세지 않습니다."
      : row.cause === "timer"
        ? "예정한 할인 종료 시각에 매장이 가격을 다시 확인했습니다. 합계가 올라 이번에는 하락 신호가 없습니다."
        : !row.drop
          ? row.status === "same"
            ? "상품가와 운임이 모두 그대로여서 새 판을 만들지 않았습니다."
            : row.total === before
              ? "상품가와 운임이 달라졌지만 합계가 같습니다."
              : "합계가 올랐습니다. 매장은 바뀐 가격을 기억하고 기기는 다음 하락까지 기다립니다."
          : row.total > cap
            ? "이 합계는 선택한 예산보다 " + won(row.total - cap) + " 높습니다."
            : !entry
              ? "직전 합계도 예산 안이었습니다. 더 싸질 때마다 알리면 이 구간에서 중복될 수 있습니다."
              : simple
                ? "기기가 마지막으로 받은 합계도 예산 밖이어서 이번 하락만으로 새 기회임을 알 수 있습니다."
                : certain
                  ? "내려온 금액이 예산과 같습니다. 하락 직전 합계는 반드시 한도보다 높았으므로 현재값만으로도 새 진입을 확인할 수 있습니다."
                  : "기기가 마지막으로 받은 금액은 예산 안이었지만 매장에서는 합계가 한도를 " +
                    won(before - cap) +
                    " 넘었습니다. 하락 직전 금액을 함께 받으면 이번 진입을 구별할 수 있습니다.";
    el("quotes").replaceChildren();
    function quote(label, value, note, cls = "") {
      const box = add(el("quotes"), "div", "", cls);
      add(box, "span", label);
      add(box, "strong", value == null ? "—" : won(value));
      add(box, "small", note);
    }
    quote("기기 기억", known, i ? "마지막으로 받은 합계" : "등록 전");
    quote(
      "매장 직전",
      before,
      i ? (before > cap ? "예산 초과" : "예산 안") : "이전 기록 없음",
      entry && !simple ? "hidden-price" : "",
    );
    quote(
      "지금 합계",
      row.total,
      !i ? "등록" : row.drop ? "하락 신호 도착" : "하락 신호 없음",
    );
    el("headline").textContent = title;
    el("reason").textContent = reason;
    el("scope").textContent =
      (cap === 100000
        ? "실측 예산 10만 원"
        : "가정한 예산 " + won(cap) + " · 아래 실측은 10만 원으로 고정") +
      "　·　" +
      cause;
    for (const [id, n] of Object.entries(presets))
      el(id).setAttribute("aria-pressed", String(i === n));
    Array.from(el("strip").children).forEach((b, j) =>
      b.setAttribute("aria-pressed", String(i === j)),
    );
    el("visit").textContent =
      (!i ? "등록" : i + "번째 확인") +
      "　·　" +
      cause +
      "　·　" +
      row.rev +
      "판";
    el("price").textContent =
      "상품가 " +
      won(row.unit) +
      " + 배송비 " +
      won(row.fee) +
      " = " +
      won(row.total);
    el("detail").replaceChildren();
    keys.forEach((key, n) => {
      const a = row.lanes[key];
      const card = add(
        el("detail"),
        "div",
        "",
        "card" + (a.duplicate || (row.live && !a.shown) ? " lost" : ""),
      );
      add(card, "b", titles[n]);
      add(
        card,
        "span",
        a.duplicate
          ? "중복 표시"
          : a.shown
            ? "새 기회 표시"
            : row.live
              ? "놓침"
              : a.read
                ? "표시 없음"
                : "수신 없음",
      );
      if (a.first != null)
        add(
          card,
          "small",
          fmt(a.first) + "ms 후 표시 · " + fmt(a.visible) + "ms 유지",
        );
      add(card, "small", "입력 " + fmt(a.bytes) + " B · 카트 " + a.cart + "회");
    });
  }
  trace.forEach((row, i) => {
    const b = add(
      el("strip"),
      "button",
      i ? String(i) : "첫",
      row.live ? "offer" : row.drop ? "drop" : "",
    );
    b.setAttribute(
      "aria-label",
      i
        ? i +
            "번째 확인 · " +
            (row.live ? "새 기회" : row.drop ? "그 외 하락" : "하락 없음")
        : "관심 등록",
    );
    b.onclick = () => choose(i);
  });
  for (const [id, i] of Object.entries(presets))
    el(id).onclick = () => choose(i, true);
  el("budget").onchange = () => choose(index);
  const { entries, drops, steps } = summary(trace);
  function draw() {
    const metric = el("metric").value;
    const values = counts(trace, metric);
    const max = metric === "shown" ? entries : Math.max(1, ...values);
    el("status").textContent =
      "등록 포함 " +
      steps +
      "번 확인하고 하락 " +
      drops +
      "번을 관측했습니다. 하락 전후 합계로 새 기회 " +
      entries +
      "건 중 " +
      counts(trace, "shown")[3] +
      "건을 제때 표시했습니다.";
    el("chart").replaceChildren();
    values.forEach((v, n) => {
      const box = add(
        el("chart"),
        "div",
        "",
        "bar " +
          (metric === "duplicate" && v ? "issue" : n === 3 ? "" : "base"),
      );
      add(box, "span", titles[n]);
      add(add(box, "div", "", "track"), "div").style.width =
        (100 * v) / max + "%";
      add(
        box,
        "strong",
        fmt(v) +
          (metric === "shown"
            ? " / " + entries
            : metric === "bytes"
              ? " B"
              : metric === "duplicate"
                ? "건"
                : "회"),
      );
    });
    el("note").textContent = {
      shown:
        "새로 예산 안에 들어온 구간마다 최초 한 번만 셌습니다. 중복 표시는 성공 수에 더하지 않았습니다.",
      duplicate:
        "예산 안에서 추가로 가격이 내렸을 때 같은 구간을 다시 표시한 수입니다.",
      read: "처음 등록한 입력을 포함합니다. 모든 변경을 읽는 대조는 가격이 오를 때도 입력을 받습니다.",
      bytes:
        "등록을 포함해 기기가 읽은 입력 본문의 길이입니다. 카트와 연결 비용은 제외했습니다.",
      cart: "표시 후보마다 새 비회원 카트에서 합계를 확인했습니다. 매장 상태 대조용 카트는 제외했습니다.",
    }[metric];
  }
  function history() {
    const mode = el("mode").value;
    const data = costs(
      panel,
      el("span").value,
      el("watches").value,
      mode,
      el("events").value,
      el("join").value === "yes",
    );
    el("estimate").replaceChildren();
    for (const { year, sessions, rows, messages, direct, outside } of data) {
      const card = add(
        el("estimate"),
        "div",
        "",
        "story" + (rows > direct ? " bad" : ""),
      );
      add(
        card,
        "b",
        year + "년 · 판매자와 등록일 조합 " + fmt(sessions) + "건",
      );
      add(card, "strong", "행 수 " + factor(direct, rows));
      add(
        card,
        "small",
        "직접 확인 " + fmt(direct) + "회 · 수신 " + fmt(rows) + "행",
      );
      add(
        card,
        "small",
        "공지 " + fmt(messages) + "건 · " + factor(direct, messages),
      );
      add(card, "small", "하락 중 관심 밖 " + outside.toFixed(1) + "%");
    }
    el("privacy").textContent = {
      all: "매장과 등록일이 같으면 어떤 상품을 고르든 같은 공지를 받습니다. 공지 한 건에 여러 상품이 들어갈 수 있습니다.",
      group4:
        "관심 상품이 걸린 묶음만 받으면 구독한 묶음이 판매자에게 드러날 수 있습니다. 마지막 묶음은 네 개보다 작을 수 있습니다.",
      item: "수신 범위가 가장 작습니다. 구독한 상품이 판매자에게 드러날 수 있습니다.",
    }[mode];
  }
  el("metric").onchange = draw;
  for (const selector of document.querySelectorAll("#config select"))
    selector.onchange = history;
  choose(index);
  draw();
  history();
}
if (typeof module !== "undefined")
  module.exports = { assess, summary, counts, costs, factor, keys };
if (typeof window !== "undefined") start(window.tapRecords);
