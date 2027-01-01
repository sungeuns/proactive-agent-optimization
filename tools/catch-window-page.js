"use strict";
const $ = (id) => document.getElementById(id);
const lab = JSON.parse($("lab").textContent),
  fmt = (n) => n.toLocaleString("ko-KR");
const el = (tag, t) => {
  const item = document.createElement(tag);
  item.textContent = t;
  return item;
};
function set(id, t) {
  $(id).textContent = t;
}
const modes = { regular: "regular", biggest: "biggest", best: "json" };
let picked = [];
function board(times) {
  picked = times.slice();
  const selected = times.slice().sort((a, b) => a - b);
  for (const [id, m] of Object.entries(modes))
    $(id).setAttribute(
      "aria-pressed",
      String(String(selected) === String(lab.methods[m])),
    );
  const grid = $("board");
  if (!grid.children.length) {
    grid.append(el("small", "순서"));
    for (let i = 0; i < 8; i++) {
      const button = el("button", i + 1);
      button.setAttribute("aria-label", i + 1 + "번째 방문 시각");
      button.onclick = () => {
        if (!picked.includes(i)) board([picked[1], i]);
      };
      grid.append(button);
    }
  }
  while (grid.children.length > 9) grid.lastChild.remove();
  for (let i = 0; i < 8; i++)
    grid.children[i + 1].setAttribute(
      "aria-pressed",
      String(times.includes(i)),
    );
  let total = 0;
  lab.ranges.forEach(([lo, hi], index) => {
    const sku = lab.demo.rows[index].sku;
    const match = selected.find((i) => lo <= i && i <= hi);
    total += Number(match !== undefined);
    const label = el("b", sku);
    label.setAttribute(
      "aria-label",
      sku +
        " " +
        (lo + 1) +
        "~" +
        (hi + 1) +
        "번째, " +
        (match === undefined ? "미발견" : match + 1 + "번째에 발견"),
    );
    grid.append(label);
    for (let i = 0; i < 8; i++) {
      const bit = el("div", match === i ? "✓" : "");
      bit.className =
        "cell " +
        (match === i
          ? "hit"
          : lo <= i && i <= hi
            ? match === undefined
              ? "miss"
              : "open"
            : times.includes(i)
              ? "line"
              : "");
      bit.setAttribute("aria-hidden", "true");
      grid.append(bit);
    }
  });
  set("metric", "상품 6개 중 " + total + "개 확인");
  set(
    "note",
    selected.map((t) => t + 1).join("번째와 ") +
      "번째에 방문하면 " +
      (total === 6
        ? "모든 할인을 찾을 수 있습니다."
        : 6 - total + "개를 놓칩니다."),
  );
}
for (const [id, mode] of Object.entries(modes))
  $(id).onclick = () => board(lab.methods[mode]);
for (const [key, label] of Object.entries({
  regular: "고정 간격",
  biggest: "최다 겹침 우선",
  html: "HTML 전체 일정",
  json: "JSON 전체 일정",
})) {
  const row = el("tr", "");
  row.append(
    el("td", label),
    el("td", lab.methods[key].map((t) => t + 1).join(" · ")),
    el("td", Object.keys(lab.live.positions[key]).length + "/6"),
  );
  $("actual").append(row);
}
set(
  "observation",
  "WooCommerce의 예약 할인 6건에 각 방법을 적용했습니다. 별도 장바구니로 확인한 배송비 포함 합계가 가상 화면에 " +
    lab.live.ms.map(fmt).join("~") +
    "ms 동안 표시됐습니다. 고객의 열람 여부는 알 수 없습니다.",
);
function results() {
  const cell = lab.jitter[$("scenario").value];
  $("results").replaceChildren();
  for (const [k, label] of Object.entries({
    exact: "공지 시각 그대로",
    lag: "한 칸 지연까지 고려",
    range: "앞뒤 두 칸 고려",
  })) {
    const card = el("div", "");
    card.append(el("span", label), el("b", fmt(cell[k])));
    $("results").append(card);
  }
  set(
    "trade",
    "총 23,040개 가운데 같은 간격으로 확인하면 " +
      fmt(cell.regular) +
      "개, 시작과 종료를 사후에 알고 최선의 두 시각을 고르면 " +
      fmt(cell.oracle) +
      "개를 찾습니다.",
  );
}
$("scenario").onchange = results;

function solve(masks, k) {
  const n = masks.length;
  const count = (m) => {
    let c = 0;
    while (m) {
      m &= m - 1n;
      c++;
    }
    return c;
  };
  const scores = masks.map((m, i) =>
    masks.slice(0, i).map((p) => count(m & ~p)),
  );
  const better = (a, b) => {
    if (!b || a.value !== b.value) return !b || a.value > b.value;
    if (a.path.length !== b.path.length) return a.path.length < b.path.length;
    for (let i = 0; i < a.path.length; i++)
      if (a.path[i] !== b.path[i]) return a.path[i] < b.path[i];
    return false;
  };
  let best = { value: 0, path: [] },
    states = masks.map((m, i) => ({ value: count(m), path: [i] }));
  for (let r = 1; r <= k; r++) {
    for (const state of states) if (state && better(state, best)) best = state;
    if (r === k) break;
    const next = Array(n).fill(null);
    for (let j = r; j < n; j++)
      for (let l = r - 1; l < j; l++) {
        const previous = states[l];
        const value = previous.value + scores[j][l];
        if (next[j] && next[j].value > value) continue;
        const trial = { value, path: previous.path.concat(j) };
        if (better(trial, next[j])) next[j] = trial;
      }
    states = next;
  }
  const hits = (path) => count(path.reduce((x, t) => x | masks[t], 0n));
  return {
    ...best,
    regular: hits(
      Array.from({ length: k }, (_, i) => Math.floor((n * (i + 0.5)) / k)),
    ),
  };
}
function fail(msg) {
  throw Error(msg);
}
function parse(raw) {
  const msg =
    "예시처럼 상품 코드 순으로 정렬한 JSON 배열을 사용하세요. 상품마다 시작과 종료를 UTC 밀리초로 한 번만 적어 주세요.";
  let rows;
  try {
    rows = JSON.parse(raw);
  } catch {
    fail(msg);
  }
  if (
    !Array.isArray(rows) ||
    !rows.length ||
    rows.length > 256 ||
    raw.replace(/[ \r\n\t]/g, "") !== JSON.stringify(rows)
  )
    fail(msg);
  const stamp = (v) => Number.isSafeInteger(v) && v > 0 && v <= 4102444800000;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (
      !r ||
      typeof r.sku !== "string" ||
      !/^[A-Za-z0-9_.-]{1,64}$/.test(r.sku) ||
      Object.keys(r).length !== 3 ||
      !stamp(r.start_ms) ||
      !stamp(r.end_ms) ||
      r.start_ms >= r.end_ms ||
      (i > 0 && rows[i - 1].sku >= r.sku)
    )
      fail(msg);
  }
  return rows;
}
const date = (t) =>
  new Date(t + 9 * 3600000)
    .toISOString()
    .replace("T", " ")
    .slice(0, -1)
    .replace(/\.000$/, "");
let source = lab.demo.rows,
  version = 0,
  review = null;
function hide(msg) {
  set("err", msg);
  $("review").hidden = true;
  review = null;
}
function preview() {
  if (!source) return;
  hide("");
  const start = Math.min(...source.map((r) => r.start_ms)) + 2000;
  const until = Math.max(...source.map((r) => r.end_ms));
  const step = Number($("spacing").value),
    n = Math.ceil((until - start) / step);
  if (n < 1) return hide("첫 방문을 준비할 2초가 부족합니다.");
  if (n > 192)
    return hide(
      "허용 시각이 192개를 넘습니다. 접속 간격을 늘리거나 확인할 상품을 줄여 보세요.",
    );
  const slots = Array.from({ length: n }, (_, i) => start + i * step);
  const k = Math.min(Number($("limit").value), n);
  const masks = slots.map((t) =>
    source.reduce(
      (m, r, i) =>
        r.start_ms + 1000 <= t && t + 5500 < r.end_ms
          ? m | (1n << BigInt(i))
          : m,
      0n,
    ),
  );
  const actual = solve(masks, k);
  set(
    "answer",
    source.length +
      "개 중 " +
      actual.value +
      "개 확인 가능 · 방문 " +
      actual.path.length +
      "회",
  );
  set(
    "baseline",
    "같은 시간 범위에서 간격을 고르게 나눠 " +
      k +
      "회 방문하면 " +
      actual.regular +
      "개를 찾습니다. 모든 시각은 한국 표준시입니다.",
  );
  $("times").replaceChildren();
  let seen = 0n;
  for (const i of actual.path) {
    const names = source
      .filter((_, j) => Boolean(masks[i] & ~seen & (1n << BigInt(j))))
      .map((r) => r.sku);
    $("times").append(el("li", date(slots[i]) + " · " + names.join(", ")));
    seen |= masks[i];
  }
  if (!actual.path.length)
    $("times").append(el("li", "표시 여유가 충분한 시각이 없습니다."));
  review = {
    rows: source,
    policy: {
      ...lab.demo.policy,
      consent: false,
      skus: source.map((r) => r.sku),
      until_ms: until,
      visits: k,
      slots_ms: slots,
    },
  };
  $("review").hidden = false;
}
for (let i = 1; i <= 16; i++)
  $("limit").append(new Option(i + "회", String(i)));
$("limit").value = "2";
$("spacing").onchange = $("limit").onchange = preview;
$("sample").onclick = () => {
  version++;
  $("local").value = "";
  source = lab.demo.rows;
  $("spacing").value = "8000";
  $("limit").value = "2";
  preview();
};
$("local").onchange = async () => {
  const id = ++version,
    file = $("local").files[0];
  source = null;
  hide("");
  if (!file) return;
  try {
    if (file.size > 131072) fail("128 KiB 이하의 JSON 파일을 사용하세요.");
    const raw = await file.text();
    if (id !== version) return;
    source = parse(raw);
    preview();
  } catch (err) {
    if (id === version) hide(err.message);
  }
};
function save(bytes, name, type = "application/json") {
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(new Blob([bytes], { type }));
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
$("get-sample").onclick = () =>
  save(JSON.stringify(lab.demo.rows) + "\n", "windows.json");
$("save").onclick = () => {
  if (review) save(JSON.stringify(review) + "\n", "review.json");
};
for (const [key, id, name, type] of [
  ["kit", "bundle", "OfferWatch-CheckPlan.zip", "application/zip"],
  ["guide", "manual", "START.ko.md", "text/markdown"],
]) {
  $(key).onclick = () =>
    save(
      Uint8Array.from(atob($(id).textContent), (c) => c.charCodeAt(0)),
      name,
      type,
    );
}
board(lab.methods.regular);
results();
preview();

function twoVisits(announced, priority, maxGap) {
  const options = [];
  for (let a = 0; a < 7; a++)
    for (let b = a + 1; b < 8; b++) {
      const runs = [a, b - a - 1, 7 - b];
      const worst = Math.max(...runs);
      if (worst > maxGap) continue;
      const known = announced.filter(
        ([l, r]) => (l <= a && a <= r) || (l <= b && b <= r),
      ).length;
      const first = announced.filter(([l]) => l === a || l === b).length;
      const cost = runs.reduce((s, x) => s + x * x, 0);
      const score = [
        -known,
        priority === "opening" ? -first : 0,
        worst,
        cost,
        a,
        b,
      ];
      options.push({ score, times: [a, b], known, first });
    }
  options.sort((x, y) => {
    for (let i = 0; i < x.score.length; i++)
      if (x.score[i] !== y.score[i]) return x.score[i] - y.score[i];
    return 0;
  });
  return options[0];
}

(function partialExperiment() {
  const { demo, bounds, live, methods } = lab.partial;
  const { skus, slots_ms: slots } = demo.policy;
  const announced = new Set();
  const buttons = skus.map((sku) => {
    const button = el("button", "");
    button.onclick = () => {
      if (announced.has(sku)) announced.delete(sku);
      else announced.add(sku);
      refresh();
    };
    button.setAttribute("aria-label", sku + " 할인 예고");
    $("disclosures").append(button);
    return button;
  });
  function refresh() {
    const publicBounds = bounds.filter((_, i) => announced.has(skus[i]));
    const { times, known, first } = twoVisits(
      publicBounds,
      $("priority").value,
      Number($("maxgap").value),
    );
    let total = 0;
    buttons.forEach((button, i) => {
      const [l, r] = bounds[i],
        sku = skus[i],
        shown = announced.has(sku);
      const found = times.some((t) => l <= t && t <= r);
      total += Number(found);
      button.setAttribute("aria-pressed", String(shown));
      button.classList.toggle("lost", !found);
      const detail =
        (l === r ? l + 1 : l + 1 + "–" + (r + 1)) +
        "칸 · " +
        (found ? "확인" : "놓침");
      button.setAttribute("aria-description", detail);
      button.replaceChildren(
        el("b", sku),
        el("span", shown ? "예고" : "예고 없음"),
        el("small", detail),
      );
    });
    $("visits").replaceChildren(
      ...slots.map((_, i) => {
        const s = el("span", i + 1);
        if (times.includes(i)) s.className = "stop";
        return s;
      }),
    );
    set(
      "selection",
      times.map((t) => t + 1).join("·") + "번째 방문으로 " + total + "개 확인",
    );
    const scores = [];
    if (announced.size)
      scores.push(
        "예고 " +
          known +
          "/" +
          announced.size +
          "개 확인, 첫 기회에 " +
          first +
          "개",
      );
    if (announced.size < 6)
      scores.push(
        "예고 없음 " + (total - known) + "/" + (6 - announced.size) + "개",
      );
    set("compared", scores.join(" · "));
    const mask = skus.reduce(
      (m, sku, i) => (announced.has(sku) ? m | (1 << i) : m),
      0,
    );
    const reference = lab.partial.reference[mask];
    const hits = bounds.filter(([l, r]) =>
      reference.some((i) => l <= i && i <= r),
    ).length;
    set(
      "gap-baseline",
      "기존 예약을 유지하고 남은 방문을 채우면 " +
        reference.map((i) => i + 1).join("·") +
        "번째에 " +
        hits +
        "개를 확인합니다.",
    );
    const sweep =
      lab.partial.sweep[
        [announced.size, $("priority").value, $("maxgap").value].join("-")
      ];
    set(
      "gap-sweep",
      "예고 상품 " +
        announced.size +
        "개를 고르는 " +
        sweep.size +
        "가지 조합 중 " +
        sweep.all_six +
        "가지에서 여섯 개를 모두 찾습니다. 기존 예약을 유지할 때보다 더 찾은 경우는 " +
        sweep.better +
        "가지, 덜 찾은 경우는 " +
        sweep.worse +
        "가지입니다.",
    );
  }
  function reset(counter = false) {
    announced.clear();
    const names = counter
      ? [skus[1], skus[3], skus[4]]
      : demo.rows.map((row) => row.sku);
    names.forEach((sku) => announced.add(sku));
    $("priority").value = demo.priority;
    $("maxgap").value = demo.max_gap;
    refresh();
  }
  $("save-gap").onclick = () => {
    const rows = bounds.flatMap(([l, r], i) =>
      announced.has(skus[i])
        ? [{ sku: skus[i], start_ms: slots[l] - 2000, end_ms: slots[r] + 6000 }]
        : [],
    );
    const doc = {
      ...demo,
      rows,
      priority: $("priority").value,
      max_gap: Number($("maxgap").value),
    };
    save(JSON.stringify(doc) + "\n", "discover.json");
  };
  $("default-gap").onclick = () => reset();
  $("counter-gap").onclick = () => reset(true);
  $("priority").onchange = $("maxgap").onchange = refresh;
  reset();
  for (const [key, title] of Object.entries({
    regular: "고정 간격",
    prior: "기존 예약",
    html: "공백 조정 HTML",
    json: "공백 조정 JSON",
  })) {
    const seen = Object.keys(live.positions[key]),
      row = el("tr", "");
    row.append(
      el("td", title),
      el("td", methods[key].map((t) => t + 1).join(" · ")),
      el("td", seen.length + "/6"),
      el("td", seen.filter((s) => !announced.has(s)).length + "/3"),
    );
    $("observed-gap").append(row);
  }
  set(
    "gap-detail",
    "격리한 매장에서 첫 세 상품을 예고했습니다. 고정 간격의 출발점을 바꾸면 계산상 최대 " +
      Math.max(...live.regular_phases) +
      "개를 찾습니다. HTML과 JSON은 결과가 같았습니다. 장바구니 확인은 기존 3회에서 각 6회로 늘었습니다. 실제 기기 수신은 측정하지 않았습니다.",
  );
})();

function meter(parent, label, text, fraction, color) {
  const row = el("div", "");
  row.className = "meter-row";
  row.append(el("span", label), el("strong", text));
  const track = el("div", "");
  track.className = "meter-track";
  const fill = el("div", "");
  fill.style.width = 100 * fraction + "%";
  fill.style.backgroundColor = color;
  fill.hidden = !fraction;
  track.append(fill);
  parent.append(row, track);
}

(function checkoutChanges() {
  const { summary, values, archive, guide } = lab.closing;
  const explanations = {
    before:
      "예고한 네 상품을 이전 합계로 표시했습니다. 취소, 조기 종료, 단가 변경을 모두 놓쳤습니다.",
    price:
      "가격을 다시 읽으면 취소와 금액 변경을 걸러냅니다. 4번 상품의 가격은 그대로라서 앞당겨진 마감을 알 수 없었습니다.",
    visible:
      "가격 옆에 초 단위 마감을 적으면, 예고가 없었던 상품도 검산 결과와 대조할 수 있었습니다.",
    jsonld:
      "이 매장의 기본 상품 정보에 초 단위 마감이 있었습니다. 마감을 글자로 적은 경우와 표시 결과가 같았습니다.",
  };
  const names = {
    no_discount: "기존 합계 폐기",
    no_time: "마감 미상",
    too_late: "시간 부족",
    price_changed: "합계 변경",
  };
  function draw(mode) {
    const { good, bad } = summary.report[mode];
    const missed = summary.eligible.length - good.length;
    set(
      "end-score",
      "정확한 표시 " +
        good.length +
        "/3 · 오표시 " +
        bad.length +
        " · 누락 " +
        missed,
    );
    for (const k of Object.keys(explanations))
      $("end-" + k).setAttribute("aria-pressed", String(k === mode));
    $("end-list").replaceChildren(
      ...values.map((r) => {
        const block = el("article", ""),
          ok = good.includes(r.sku),
          wrong = bad.includes(r.sku);
        const hit = ok || wrong;
        const change = r.shortened
          ? "2초 뒤 종료"
          : r.now === 124000
            ? "할인 취소"
            : r.was !== r.now
              ? fmt(r.now) + "원으로 변경"
              : r.old
                ? "예고 유지"
                : "예고 없음";
        const label = hit
          ? ok
            ? "✓ 정확"
            : "! 오표시"
          : summary.eligible.includes(r.sku)
            ? "누락"
            : "보류";
        block.className = ok ? "caught" : wrong ? "error" : "";
        block.append(
          el("b", r.sku + " · " + label),
          el("span", change),
          el("small", hit ? fmt(r.was) + "원 표시" : names[r.states[mode]]),
        );
        return block;
      }),
    );
    set("end-note", explanations[mode]);
  }
  for (const k of Object.keys(explanations))
    $("end-" + k).onclick = () => draw(k);
  const fares = lab.closing.fare;
  const evidence = el("details", "");
  const correct = (key) =>
    fares.screens.reduce((n, run) => n + run.score[key].exact, 0);
  const count = fares.screens.length * 6;
  const calls = (mode, key) =>
    fmt(fares.visits.reduce((n, row) => n + row[mode][key], 0));
  const peak = Math.max(...fares.visits.map((row) => row.partial.peak_age_ms));
  function downloads(key, name) {
    const actions = el("div", "");
    actions.className = "actions";
    for (const [suffix, title] of [
      ["kit", name],
      ["guide", "연동 안내서"],
    ]) {
      const button = el("button", title + " ↓");
      button.id = key + "-" + suffix;
      actions.append(button);
    }
    return actions;
  }
  evidence.append(
    el("summary", "실제 장바구니 시험 결과와 검사기 받기"),
    el(
      "p",
      `임시 매장에 상품 6개를 두고 무료배송 기준을 한 번은 낮추고 한 번은 높였습니다. 격리 화면에서 가격과 마감만 확인하면 ${count}건 중 ${correct("price")}건, 배송비 변경분까지 검산하면 ${correct("partial")}건, 전부 검산하면 ${correct("full")}건에 정확한 합계가 표시됐습니다. 실제 고객에게 보낸 알림은 없습니다.`,
    ),
    el(
      "p",
      `견적 유효시간은 1초입니다. 100개를 한 번에 확인하면 금액이 같아도 견적이 만료될 수 있어 10개씩 나눠 각각 판단했습니다. 7가지 조건에서 두 방식 모두 ${calls("partial", "matched")}건이 대조 카트와 일치했습니다. 가장 오래된 선별 검산 견적은 ${peak}밀리초였습니다.`,
    ),
    el(
      "p",
      `전수 확인에서 선별 확인으로 바꾸면 추가 카트는 ${calls("full", "extra")}회에서 ${calls("partial", "extra")}회, 첫 조회와 목록까지 포함한 전체 호출은 ${calls("full", "rest")}회에서 ${calls("partial", "rest")}회로 줄었습니다. 100개가 동시에 유효하다는 보장은 없습니다.`,
    ),
    el("code", "python3 -I -B CheckEnd.pyz fare-demo"),
    downloads("fare", "배송비 검사기"),
  );
  $("fare").append(evidence);
  $("echo").append(downloads("echo", "응답 검사기"));
  for (const [id, data, name, type] of [
    ["echo-kit", archive, "CheckEnd.pyz", "application/zip"],
    ["echo-guide", lab.closing.echo.guide, "ECHO.ko.md", "text/markdown"],
    ["fare-kit", archive, "CheckEnd.pyz", "application/zip"],
    ["fare-guide", fares.guide, "FARE.ko.md", "text/markdown"],
    ["end-kit", archive, "CheckEnd.pyz", "application/zip"],
    ["end-guide", guide, "END.ko.md", "text/markdown"],
    ["notice-kit", archive, "CheckEnd.pyz", "application/zip"],
    ["notice-guide", lab.closing.bulk_guide, "NOTICE.ko.md", "text/markdown"],
    ["pool-kit", archive, "CheckEnd.pyz", "application/zip"],
    ["pool-guide", lab.closing.pool.guide, "POOL.ko.md", "text/markdown"],
  ]) {
    $(id).onclick = () =>
      save(
        Uint8Array.from(atob(data), (c) => c.charCodeAt(0)),
        name,
        type,
      );
  }
  draw("price");
})();

(function cachedLists() {
  const { runs } = lab.closing.echo;
  const modes = $("echo-modes");
  const results = $("echo-results");
  const choices = [
    [
      "blind",
      "200 응답 믿기",
      "응답 상태가 200이어도 이전 목록일 수 있습니다. 배송비가 바뀐 상품에 예전 합계를 표시했습니다.",
    ],
    [
      "hold",
      "불일치 시 보류",
      "목록의 확인값이 이번 요청과 달라 전부 보류했습니다. 잘못된 금액을 피했지만 맞는 합계도 보여 주지 못했습니다.",
    ],
    [
      "recover",
      "한 번 복구",
      "확인값이 다르면 허용된 원본에서 한 번 더 읽고 배송비가 바뀐 상품만 다시 검산했습니다. 확인값만으로는 데이터가 최신인지 알 수 없습니다.",
    ],
    [
      "origin",
      "처음부터 원본",
      "매장의 현재 목록을 바로 읽고 모든 장바구니를 다시 확인했습니다. 한 번 복구한 방식과 같은 원본과 장바구니 결과를 썼습니다.",
    ],
  ];
  for (const [key, label, note] of choices) {
    const button = el("button", label);
    button.id = "echo-" + key;
    button.onclick = () => {
      for (const b of modes.children)
        b.setAttribute("aria-pressed", String(b === button));
      results.replaceChildren();
      const total = runs.length * 6;
      for (const [field, title, color] of [
        ["exact", "정확한 합계", "#00705e"],
        ["wrong", "잘못된 합계", "#ac4a19"],
        ["held", "표시 보류", "#657571"],
      ]) {
        const n = runs.reduce((sum, row) => sum + row[key][field], 0);
        meter(results, title, n + "/" + total + "건", n / total, color);
      }
      const info = el("p", note);
      info.className = "caption";
      results.append(info);
    };
    modes.append(button);
  }
  $("echo-blind").click();
})();

(function shippingThreshold() {
  const won = (value) => fmt(value) + "원";
  function control(id, title) {
    const label = el("label", title);
    const select = el("select", "");
    select.id = id;
    label.append(select);
    $("fare-form").append(label);
    return select;
  }
  const size = control("fare-size", "상품 수와 가격 간격");
  size.add(new Option("6개 · 1,000원씩", "6"));
  size.add(new Option("100개 · 100원씩", "100"));
  const threshold = control("fare-threshold", "새 무료배송 기준");
  const map = $("fare-map");
  const table = $("fare-table");
  const header = table.createTHead().insertRow();
  for (const name of ["확인 방법", "추가", "처음 포함", "틀린 합계"]) {
    const heading = el("th", name);
    heading.scope = "col";
    header.append(heading);
  }
  const body = table.createTBody();
  function draw() {
    const n = Number(size.value);
    const limit = Number(threshold.value);
    const step = n === 6 ? 1000 : 100;
    const total = (price, minimum) => price + (price < minimum ? 4000 : 0);
    const bills = Array.from({ length: n }, (_, i) => {
      const price = 95000 - i * step;
      const before = total(price, 96000);
      const now = total(price, limit);
      return { price, before, now, changed: before !== now };
    });
    const changed = bills.filter((r) => r.changed);
    const count = changed.length;
    set(
      "fare-summary",
      `영수증 ${n}장 중 ${count}장 재확인 · 처음 포함 ${n + count}회`,
    );
    map.style.gridTemplateColumns = "repeat(" + (n === 6 ? 6 : 20) + ",1fr)";
    map.replaceChildren(
      ...bills.map((bill) => {
        const cell = el("div", "");
        cell.className = "meter-track" + (bill.changed ? " changed" : "");
        cell.style.backgroundColor = bill.changed ? "#006c5d" : "#d1dcd7";
        cell.title = `${won(bill.price)} 상품 · ${won(bill.before)} → ${won(bill.now)}`;
        return cell;
      }),
    );
    const range = `${won(bills[0].price)}부터 ${won(bills.at(-1).price)}까지 한 칸이 영수증 한 장입니다. `;
    const sample = changed.at(-1);
    set(
      "fare-example",
      range +
        (sample
          ? `초록색은 배송비가 빠진 상품입니다. 예를 들어 ${won(sample.price)} 상품은 지금 ${won(sample.now)}인데, 상품가만 다시 보면 예전 배송비가 남아 ${won(sample.before)}으로 표시됩니다.`
          : "무료배송 기준이 같아 모든 합계가 그대로입니다."),
    );
    body.replaceChildren();
    for (const [label, checks, errors] of [
      ["상품가만", 0, count],
      ["변경분만", count, 0],
      ["전부", n, 0],
    ]) {
      const row = body.insertRow();
      if (label === "변경분만") row.className = "selected";
      const title = el("th", label);
      title.scope = "row";
      row.append(
        title,
        el("td", checks + "회"),
        el("td", n + checks + "회"),
        el("td", errors + "건"),
      );
    }
  }
  function reset() {
    const small = size.value === "6";
    const levels = small
      ? [96000, 95000, 94000, 93000, 92000, 91000, 90000]
      : [96000, 95000, 94100, 85100];
    threshold.replaceChildren(
      ...levels.map((price) => new Option(won(price) + " 이상", String(price))),
    );
    threshold.value = small ? "93000" : "94100";
    draw();
  }
  size.onchange = reset;
  threshold.onchange = draw;
  reset();
})();

(() => {
  const { bulk, bulk_checks: trials } = lab.closing;
  const group = $("notice-size"),
    metric = $("notice-metric");
  const best = trials[0];
  set(
    "notice-checks",
    "여섯 상품을 쓴 별도 화면 시험 " +
      trials.length +
      "회에서 매번 " +
      best.good.length +
      "개를 정확히 표시했고 오표시는 " +
      best.bad.length +
      "개였습니다. 실제 고객의 수신은 측정하지 않았습니다.",
  );
  let count = "100";
  for (const n of Object.keys(bulk)) {
    const b = el("button", n + "개");
    b.id = "notice-n" + n;
    b.onclick = () => {
      count = n;
      draw();
    };
    group.append(b);
  }
  function draw() {
    for (const b of group.children)
      b.setAttribute("aria-pressed", String(b.id === "notice-n" + count));
    const k = metric.value;
    const { A, B, C } = bulk[count];
    const scale = Math.max(A[k], B[k], C[k]);
    const duration = k.endsWith("_us");
    const unit = (n) => (duration ? fmt(n / 1000) + " ms" : fmt(n) + " B");
    const ratio = Math.max(A[k], C[k]) / Math.min(A[k], C[k]);
    set(
      "notice-title",
      count +
        "개 · " +
        (C[k] < A[k] ? "마감 목록이 " : "개별 조회가 ") +
        ratio.toFixed(2) +
        "분의 1",
    );
    const bars = $("notice-bars");
    bars.replaceChildren();
    for (const [label, row, color] of [
      ["개별 가격과 마감 × " + count, A, "#7a887e"],
      ["마감 포함 목록 × 1", C, "#087364"],
      ["기본 목록 × 1 · 마감 없음", B, "#b77626"],
    ]) {
      meter(bars, label, unit(row[k]), row[k] / scale, color);
    }
    const advice =
      count === "1"
        ? "한 개라면 상품 페이지에 마감이 있는지 먼저 확인하세요. 이 실험에서는 개별 조회가 가장 빨랐습니다."
        : "여러 상품의 마감이 필요할 때는 공개 목록에서 한꺼번에 확인할 수 있습니다.";
    set(
      "notice-advice",
      advice +
        " 기존 목록에 시작·종료 시각을 추가하면 압축 본문은 " +
        fmt(C.gzip - B.gzip) +
        " B 늘어납니다.",
    );
    set(
      "notice-extra",
      "격리 WooCommerce 3회 중앙값입니다. 개별 조회는 가격 HTML과 JSON-LD만 순차 생성했습니다. 네트워크와 장바구니는 제외했습니다. 확장을 켜면 마감 필드를 요청하지 않은 경우에도 100개 기준 PHP CPU 시간이 약 2.9% 늘었습니다.",
    );
  }
  metric.onchange = draw;
  draw();
})();

(() => {
  const group = $("pool-size"),
    test = $("pool-test"),
    pool = lab.closing.pool;
  let count = 100;
  const labels = {
    solo: "각자 조회",
    0: "바로 합침",
    180: "최대 180ms",
    500: "최대 500ms",
    n8: "8개 모이면",
    n10: "10개 모이면",
    n12: "12개 모이면",
    fixed: "10개 고정",
    remaining: "남은 수 반영",
  };
  for (const n of [1, 10, 11, 21, 99, 100]) {
    const button = el("button", n + "개");
    button.id = "pool-n" + n;
    button.onclick = () => {
      count = n;
      draw();
    };
    group.append(button);
  }
  function span(rows, key, d = 1) {
    const values = rows.map((row) => row[key] / d);
    const unit = (t) => (d === 1 ? fmt(t) : t.toFixed(2));
    const a = unit(Math.min(...values)),
      b = unit(Math.max(...values));
    return a === b ? a : a + "–" + b;
  }
  function draw() {
    const wave = test.value === "waves";
    const tail = test.value === "rounds";
    const sizes = tail ? [10, 11, 21, 99, 100] : [1, 10, 100];
    if (!sizes.includes(count)) count = tail ? 11 : 100;
    group.style.gridTemplateColumns =
      "repeat(" + sizes.length + ",minmax(0,1fr))";
    for (const b of group.children)
      b.hidden = !sizes.includes(Number(b.id.slice(6)));
    const rows = pool[test.value].filter((r) => r.n === count);
    const modes = [...new Set(rows.map((r) => String(r.mode)))];
    const selected = tail ? "remaining" : wave ? "n10" : "180",
      base = tail ? "fixed" : wave ? "180" : "solo";
    const subset = (k) => rows.filter((r) => String(r.mode) === k);
    for (const b of group.children)
      b.setAttribute("aria-pressed", String(b.id === "pool-n" + count));
    const main = subset(selected);
    const table = $("pool-body");
    table.replaceChildren();
    for (const key of modes) {
      const row = el("tr", "");
      const title = el("th", labels[key]);
      title.scope = "row";
      row.append(title);
      if (key === selected) row.className = "selected";
      const records = subset(key);
      row.append(
        el("td", span(records, "reads")),
        el("td", span(records, "rest")),
        el("td", span(records, "elapsed", 1000)),
      );
      table.append(row);
    }
    set(
      "pool-summary",
      tail
        ? "완료 시간 " +
            span(subset(base), "elapsed", 1000) +
            "초 → " +
            span(main, "elapsed", 1000) +
            "초"
        : labels[base] +
            " → " +
            labels[selected] +
            " · 마감 " +
            span(subset(base), "reads") +
            "회 → " +
            span(main, "reads") +
            "회",
    );
    set(
      "pool-note",
      "격리 매장 두 번의 범위입니다. 전체 작업은 첫 목록 1회와 비서당 장바구니 3회, 마감 조회를 합한 수입니다. 선택한 조건의 기한 내 일치 건수는 " +
        span(main, "matches") +
        "/" +
        count +
        "입니다.",
    );
    const info = tail
      ? "기본은 10개입니다. 남은 비서가 그보다 적으면 마지막 비서까지 준비되는 즉시 출발할 수 있습니다."
      : wave
        ? "최대 500ms까지 기다리되 기준 인원이 먼저 모이면 바로 출발합니다. 비서 수가 적으면 기준을 해당 인원으로 낮춥니다."
        : "대기가 길수록 마감 조회를 합치기 쉽지만 전체 완료가 늦어질 수 있습니다.";
    const proof = pool.checks[0];
    set(
      "pool-explain",
      info +
        " 별도 화면 시험에서는 진행 중인 조회에 나중 요청을 합치면 " +
        proof.join_running.bad.length +
        "건을 잘못 표시했습니다. 새로 묶어 읽으면 오표시는 " +
        proof.new_group.bad.length +
        "건이었습니다.",
    );
  }
  test.onchange = () => {
    if (test.value === "rounds") count = 11;
    draw();
  };
  draw();
})();
