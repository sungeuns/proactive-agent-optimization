"use strict";
const scenarios = {
  mass: "256대 × 4개 · 드문 변경",
  sparse: "16대 × 8개 · 드문 변경",
  overlap: "16대 × 8개 · 같은 관심",
  quiet: "변경 없는 매장",
  steady: "매번 한 상품 변경",
  dense: "매번 256개 변경",
  omitted: "매장 미발행 · 긴 인하",
  omitted_short: "매장 미발행 · 짧은 인하",
  gap: "기기 단절 · 긴 인하",
  gap_short: "기기 단절 · 짧은 인하",
  single: "1대 × 8개",
  four: "4대 × 8개",
  thirty_two: "32대 × 8개",
  crowd: "128대 × 8개",
  half: "128대 × 4개",
  narrow: "16대 × 1개",
  wide: "16대 × 32개",
};
const methods = {
  batch: "관심 상품 일괄",
  saved: "기존 개인 목록",
  catalog: "전체 가격표",
  revision: "매장 변경 번호",
  ids: "변경 상품 번호",
  prices: "변경 상품과 가격",
  public: "전체표 등록 후 변경가",
  audit: "변경가 + 4차마다 점검",
};
const labels = {
  page: "매번 직접 확인",
  store: "매장 변경 여부",
  last: "마지막 변경만",
  range: "두 건과 순번",
  scan: "두 건과 원본 대조",
};
const reasons = {
  normal: ["관심 쿠폰만 변경", "모든 경로에서 할인 기회를 알렸습니다."],
  hidden: [
    "관심 쿠폰 뒤에 다른 쿠폰 변경",
    "마지막에 바뀐 행사만 보면 그 직전의 관심 쿠폰이 가려집니다.",
  ],
  overflow: [
    "관심 쿠폰 뒤에 두 번 더 변경",
    "관심 쿠폰이 두 건의 목록 밖으로 밀렸습니다. 순번 공백을 발견하면 원본을 확인합니다.",
  ],
  silent: [
    "할인은 열렸지만 변경 미발행",
    "번호가 건너뛰지 않아도 실제 매장에는 할인이 생겼습니다. 매장이 두 쿠폰을 원본과 대조하면 누락을 보완할 수 있습니다.",
  ],
  partial: [
    "한 행사만 누락 · 다른 행사는 발행",
    "매장이 관심 쿠폰 변경을 기록하지 않고 다른 행사만 알렸습니다. 순번 자체는 온전해 보입니다.",
  ],
  reset: [
    "매장 기록 초기화",
    "같은 발행 기간이라는 보장이 없으므로 현재 조건을 다시 확인합니다.",
  ],
  missing: [
    "공용 안내 수신 실패",
    "안내가 없어서 현재 조건을 다시 확인했습니다.",
  ],
  stale: [
    "과거 안내가 다시 도착",
    "2초 넘게 지난 예전 안내를 확인하고 원본을 다시 읽었습니다. 이 시간 제한은 실험용입니다.",
  ],
  short: [
    "두 확인 사이에 끝난 할인",
    "실제 카트에는 잠시 적용됐습니다. 다음 확인 때 끝났으므로 알리지 않았고 한 건을 놓쳤습니다.",
  ],
  quiet: [
    "변경 없음",
    "변경이 없을 때 공용 안내를 각 기기가 매번 읽으면 전송량이 더 커질 수 있습니다.",
  ],
  unchanged: [
    "같은 조건 재저장",
    "쿠폰을 다시 저장해도 적용 수량이 바뀌지 않으면 공용 변경 번호를 올리지 않았습니다.",
  ],
  other: [
    "다른 행사만 바뀜",
    "매장에 변화가 있었지만 관심 행사에는 없었습니다.",
  ],
  noisy: [
    "무관한 행사로 목록 초과",
    "목록이 잘리면 누락 여부를 알 수 없어 보완 조회가 필요합니다. 관련 없는 변경도 비용을 만듭니다.",
  ],
  revoked: [
    "사용자가 허가 철회",
    "철회 전 등록과 첫 확인만 포함합니다. 허가가 사라진 뒤에는 개인 매장 조회와 알림이 없었습니다.",
  ],
};
function check(v) {
  if (!v) throw new Error("Invalid public fixture");
}
function catalog(text) {
  check(typeof text === "string" && text.length <= 120000);
  const lines = text
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "")
    .split("\n");
  check(
    lines.shift() === "offer,units,discount_krw,shipping_krw,active" &&
      lines.length > 0 &&
      lines.length <= 2000,
  );
  const rows = new Map();
  for (const line of lines) {
    const cells = line.split(",");
    const [name, units, discount, fee, active] = cells;
    check(
      cells.length === 5 &&
        !rows.has(name) &&
        /^[a-z][a-z0-9-]{0,23}$/.test(name),
    );
    check(/^(all|[1-9][0-9]{0,2})$/.test(units) && /^[01]$/.test(active));
    check([discount, fee].every((v) => /^(0|[1-9][0-9]{0,8})$/.test(v)));
    rows.set(name, line);
  }
  return rows;
}
function compare(a, b, log, watch, capacity) {
  const old = catalog(a),
    fresh = catalog(b);
  check(
    old.size === fresh.size &&
      old.has(watch) &&
      typeof capacity === "string" &&
      /^[1-9][0-9]?$/.test(capacity) &&
      +capacity <= 64,
  );
  check(typeof log === "string" && log.length <= 250000);
  const events = log ? log.split(",") : [];
  check(events.length <= 10000 && events.every((k) => old.has(k)));
  const named = new Set(events),
    repair = [];
  for (const [key, row] of old) {
    check(fresh.has(key));
    if (fresh.get(key) !== row && !named.has(key)) repair.push(key);
  }
  const all = events.concat(repair.sort());
  const head = all.length,
    tail = all
      .slice(-Number(capacity))
      .map((k, i, x) => [head - x.length + i + 1, k]);
  const at = 1798400000000;
  const html =
    "<p>매장 demo · 기간 one · 순번 " +
    head +
    " · 확인 " +
    at +
    "ms</p>\n<ul>" +
    tail.map(([n, k]) => "<li>" + n + "번 변경 " + k + "</li>").join("") +
    "</ul>";
  const json = JSON.stringify({ store: "demo", epoch: "one", head, at, tail });
  const needs = (entries) =>
    entries.length > +capacity || entries.includes(watch);
  return {
    repair,
    html,
    json,
    was: needs(events),
    now: needs(all),
    gap: head > +capacity,
  };
}
function pick(records) {
  const eligible = Object.keys(records).filter(
    (k) =>
      records[k].on_time === records[k].expected && records[k].mismatch === 0,
  );
  return (
    eligible.sort((a, b) => records[a].both_bytes - records[b].both_bytes)[0] ||
    null
  );
}
if (typeof module !== "undefined")
  module.exports = {
    pick,
    catalog,
    compare,
    reasons,
    scenarios,
    methods,
    labels,
  };
if (typeof document !== "undefined") {
  const data = window.sparseRecords;
  const el = (id) => document.getElementById(id);
  const n = (value) => value.toLocaleString("ko-KR");
  function write(id, text) {
    el(id).textContent = text;
  }
  function add(parent, tag, text = "", cls = "") {
    const x = document.createElement(tag);
    x.textContent = text;
    x.className = cls;
    parent.appendChild(x);
    return x;
  }
  function options(id, items, value, fn) {
    for (const [key, text] of Object.entries(items))
      add(el(id), "option", Array.isArray(text) ? text[0] : text).value = key;
    el(id).value = value;
    el(id).onchange = fn;
  }
  function report() {
    const d = data.network[el("case").value],
      a = d[el("base").value],
      b = d[el("next").value];
    write("metrics", "");
    for (const [key, title] of [
      ["origin_bytes", "매장 원본"],
      ["edge_bytes", "기기 합계"],
      ["both_bytes", "두 구간 전체"],
    ]) {
      const node = add(el("metrics"), "div", "", "stat");
      add(node, "small", title);
      add(node, "div", (a[key] / b[key]).toFixed(2) + "배", "num");
      add(node, "p", n(a[key]) + " → " + n(b[key]) + " B");
    }
    const winner = pick(d);
    el("outcome").className =
      "summary" + (b.expected > b.on_time ? " warn" : "");
    write(
      "outcome",
      b.expected
        ? "인하가 생긴 시점에 확인한 수는 " +
            b.expected +
            "건 중 기존 " +
            a.on_time +
            "건, 비교 " +
            b.on_time +
            "건입니다. 비교 방식의 나중 확인은 " +
            b.late +
            "건, 끝까지 놓친 건 " +
            b.missed +
            "건입니다."
        : "이번 조건에서는 가격이 내려간 상품이 없습니다. 통신량만 비교하세요.",
    );
    write(
      "decision",
      winner
        ? "모든 인하를 즉시 확인한 방식 중 두 구간 합계가 가장 작은 경로는 ‘" +
            methods[winner] +
            "’입니다."
        : "이 조건에서는 모든 인하를 즉시 확인한 방식이 없습니다.",
    );
    if (!b.expected && winner)
      write(
        "decision",
        "변경 없는 조건에서 두 구간 합계가 가장 작은 경로는 ‘" +
          methods[winner] +
          "’입니다.",
      );
    write("methods", "");
    for (const [key, title] of Object.entries(methods)) {
      const x = d[key],
        row = add(el("methods"), "tr", "", key === winner ? "pick" : "");
      add(row, "td", title);
      add(row, "td", x.expected ? x.on_time + "/" + x.expected : "—");
      add(row, "td", n(x.origin));
      add(row, "td", n(x.both_bytes));
    }
  }
  function screens() {
    const key = el("event").value,
      d = data.carts[key];
    write("screens", "");
    for (const [path, label] of Object.entries(labels)) {
      const x = d[path],
        row = add(el("screens"), "tr");
      const opportunity = Object.keys(reasons).indexOf(key) < 9;
      add(row, "td", label);
      add(
        row,
        "td",
        x.shown ? "표시" : opportunity ? "놓침" : "침묵",
        x.shown ? "good" : opportunity ? "miss" : "",
      );
      add(row, "td", x.http);
      add(row, "td", x.contacts);
    }
    write("explain", reasons[key][1]);
  }
  options("case", scenarios, "mass", report);
  options("base", methods, "batch", report);
  options("next", methods, "public", report);
  options("event", reasons, "partial", screens);
  report();
  screens();
  const inputs = ["before", "after", "observed", "watch", "capacity"];
  function hide() {
    el("checked").hidden = true;
    el("error").hidden = true;
    for (const name of ["repair", "html", "json"]) write(name, "");
  }
  function evaluate() {
    hide();
    let x;
    try {
      x = compare(...inputs.map((id) => el(id).value));
    } catch {
      write(
        "error",
        "두 CSV에 같은 별칭을 한 번씩 포함해 주세요. 예시의 열 이름과 입력 범위, 발행 별칭, 관심 행사, 보관 수(1~64)를 확인하세요.",
      );
      el("error").hidden = false;
      return;
    }
    write("html", x.html);
    write("json", x.json);
    write(
      "repair",
      "공개 변경 " +
        x.repair.length +
        "건 보완 · 이벤트만 보면 " +
        (x.was ? "재확인" : "생략") +
        ", 원본 대조 후 " +
        (x.now ? "재확인" : "생략") +
        ". " +
        (x.gap
          ? "목록 보관 범위를 넘어 원본을 확인합니다."
          : "관심 여부는 공개 안내에 담기지 않습니다."),
    );
    el("checked").hidden = false;
  }
  for (const id of inputs) el(id).oninput = hide;
  el("clear").onclick = () => {
    hide();
    for (const id of inputs) el(id).value = "";
    el("before").focus();
  };
  el("restore").onclick = () => {
    inputs.forEach((id, i) => (el(id).value = data.sample[i]));
    evaluate();
  };
  el("run").onclick = evaluate;
  el("restore").onclick();
}
