"use strict";
const $ = (id) => document.getElementById(id),
  num = (v) => v.toLocaleString("ko-KR", { maximumFractionDigits: 1 });
function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function row(id, k, label, desc, main, foot, width, hot = false) {
  const r = el("div", undefined, hot ? "entry hot" : "entry"),
    a = el("div"),
    b = el("div");
  r.dataset.key = k;
  a.append(el("b", label), el("small", desc));
  b.append(el("b", main), el("small", foot));
  let center = width;
  if (typeof width === "number") {
    center = el("div", undefined, "track");
    const bar = el("i");
    bar.style.width = 100 * width + "%";
    center.append(bar);
  }
  r.append(a, center, b);
  $(id).append(r);
}
const labels = {
  native: "기존 상품 HTML",
  line: "HTML에 합계 추가",
  json: "총액 JSON · 선별",
  broadcast: "총액 JSON · 전체",
};
function timesFor(r, slack) {
  const cells = el("div", undefined, "dots");
  const times = [0, 1].flatMap((i) =>
    ["one", "two"].map((j) => r.members[j].display[i]),
  );
  let hits = 0;
  for (const v of times) {
    const available = Array.isArray(v),
      ok = available && v[1] >= slack;
    hits += Number(ok);
    const dot = el("i", undefined, ok ? "hit" : available ? "late" : "");
    const alt = available
      ? "마감까지 " + (v[1] / 1000).toFixed(2) + "초"
      : v === "?"
        ? "판정 보류"
        : "미표시";
    dot.title = alt;
    dot.setAttribute("role", "img");
    dot.setAttribute("aria-label", alt);
    cells.append(dot);
  }
  const min = Math.min(...times.filter(Array.isArray).map((x) => x[1]));
  return { cells, hits, min };
}
function trial() {
  const d = records.trial[Number($("length").value)],
    slack = 1000 * Number($("slack").value);
  $("screens").replaceChildren();
  $("bodies").replaceChildren();
  const max = Math.max(...Object.values(d).map((r) => r.body + r.pages));
  for (const [k, r] of Object.entries(d)) {
    const { cells, hits, min } = timesFor(r, slack);
    row(
      "screens",
      k,
      labels[k],
      "카트 " + r.carts + "회 · 개별 처리 " + r.calls + "회",
      hits + " / 4건 충족",
      "표시 후 최소 " + (min / 1000).toFixed(2) + "초",
      cells,
      k === "json",
    );
    row(
      "bodies",
      k,
      labels[k],
      "HTML " + num(r.pages) + " B",
      num(r.body + r.pages) + " B",
      "공지·회신 " + num(r.body) + " B",
      (r.body + r.pages) / max,
      k === "json",
    );
  }
  $("screenNote").textContent =
    "마감 전 표시는 기존 HTML " +
    d.native.hits +
    "건, 합계 한 줄 " +
    d.line.hits +
    "건, 총액 JSON " +
    d.json.hits +
    "건입니다. 한도가 1원 낮은 기기에는 어느 방식도 알리지 않았습니다.";
}
function historyCost() {
  const d = records.history[$("store").value][$("participation").value],
    rate = Number($("rate").value) / 100;
  $("rateLabel").textContent = rate.toFixed(2);
  $("summary").replaceChildren();
  const common = 3 * d.carts,
    direct = d.personal + common,
    shared = d.shared + d.personal * rate + common,
    posting = d.known_pack + d.personal * rate + common,
    cutoff = d.personal ? 1 - d.shared / d.personal : 0;
  for (const [text, value] of [
    ["감시 수", num(d.watches) + "건"],
    [
      "판매자 발송 차이",
      d.shared ? (d.personal / d.shared).toFixed(2) + "배" : "비교 불가",
    ],
    [
      "중계 후 전체 비용",
      shared === direct
        ? "동일"
        : num(Math.abs(shared - direct)) +
          (shared > direct ? " 증가" : " 감소"),
    ],
  ]) {
    const box = el("div");
    box.append(el("small", text), el("strong", value));
    $("summary").append(box);
  }
  const top = Math.max(direct, shared, posting);
  $("routes").replaceChildren();
  for (const [k, label, sends, cost] of [
    ["direct", "기기별 직접 발송", d.personal, direct],
    ["shared", "관심 상품만 중계", d.shared, shared],
    ["public", "등록 상품 일괄 게시", d.known_pack, posting],
  ]) {
    row(
      "routes",
      k,
      label,
      "판매자 발송 " + num(sends) + "건",
      num(cost),
      "기기 중계 " + num(k === "direct" ? 0 : d.personal) + "건",
      top ? cost / top : 0,
      cost === Math.min(direct, shared, posting),
    );
  }
  if (!d.unique) {
    $("trade").textContent =
      "해당 감시에서 가격 변경이 관측되지 않아 발송 비율을 계산할 수 없습니다. 등록 시 카트 요청 " +
      num(common) +
      "건은 남습니다. 관측이 없던 상품이나 시점의 가격 변화는 알 수 없습니다.";
    return;
  }
  $("trade").textContent =
    "공통 카트 요청 " +
    num(common) +
    "건을 포함합니다. 같은 상품만 합치면 " +
    (d.individual / d.unique).toFixed(2) +
    "배 차이입니다. " +
    (cutoff > 0
      ? "관심 상품만 중계하는 방식이 직접 발송보다 저렴하려면 기기 전달 단가가 약 " +
        cutoff.toFixed(3) +
        " 미만이어야 합니다."
      : "관심 상품을 모아도 직접 발송보다 저렴하지 않습니다.");
}
for (const [i, item] of records.scale.entries())
  $("seats").add(
    new Option(
      num(item.members) + "명 중 " + num(item.eligible) + "명",
      String(i),
    ),
  );
$("seats").value = "4";
function loadWork() {
  const d = records.scale[Number($("seats").value)],
    unit = $("unit").value,
    arms = d.arms,
    max = Math.max(...Object.values(arms).map((v) => v[unit]));
  $("work").replaceChildren();
  for (const [k, label] of [
    ["native", "변경만 전달"],
    ["broadcast", "총액 · 전체 처리"],
    ["routed", "총액 · 선별 처리"],
  ]) {
    const v = arms[k];
    row(
      "work",
      k,
      label,
      "카트 " + num(v.carts) + "회",
      num(v[unit]) + "회",
      "알림 결정 " + num(v.alerts) + "건",
      v[unit] / max,
      k === "routed",
    );
  }
  $("scaleNote").textContent =
    "공개 공지 다섯 건에 개인 상태를 " +
    num(arms.routed.decisions) +
    "번 봅니다. 총액을 전체에 넘기거나 먼저 선별해도 카트 요청은 " +
    num(arms.routed.requests) +
    "건으로 같습니다. 처리 호출 수 차이가 그대로 시간 절감으로 이어지지는 않습니다.";
}
for (const [j, label] of [
  [3, "일괄 · 첫째"],
  [4, "5초 분산 · 첫째"],
  [7, "5초 분산 · 둘째"],
  [8, "일괄 · 둘째"],
  [9, "기한 확인 · 둘째"],
  [12, "기한 확인 · 재시험"],
]) {
  const r = records.capacity[j];
  row(
    "capacity",
    j,
    label,
    "요청 " + r.calls + "건",
    r.verified[2] + " / 100명",
    "미착수 " + r.not_started + "건",
    r.verified[2] / 100,
    r.not_started > 0,
  );
}
for (const [k, label] of Object.entries({
  live: "일반 실시간",
  shared: "공유 구독",
  latest: "최신 한 건",
  session: "세션 유지",
  pair: "최근 두 건",
  four: "최근 네 건",
})) {
  const r = records.bridge[k];
  row(
    "broker",
    k,
    label,
    num(r.mqtt_bytes) + " B",
    r.second + " / 100대",
    "종료 제때 수신 " + r.timely + "대",
    r.second / 100,
    k === "session",
  );
}
for (const id of ["length", "slack"]) $(id).onchange = trial;
for (const id of ["store", "participation"]) $(id).onchange = historyCost;
$("rate").oninput = historyCost;
for (const id of ["seats", "unit"]) $(id).onchange = loadWork;
function download(name, kit) {
  const link = el("a");
  link.download = name;
  link.href = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(kit), (c) => c.charCodeAt(0))], {
      type: "application/zip",
    }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}
trial();
historyCost();
loadWork();

$("download").onclick = () => download("OfferWatch-Stream.zip", records.kit);
$("sprintDownload").onclick = () =>
  download("OfferWatch-Sprint.zip", records.sprint.kit);
function sprintScreen() {
  const collection = records.sprint.screen[Number($("sprintLength").value)],
    suffix = $("sprintLag").value,
    slack = 1000 * Number($("sprintSlack").value);
  $("sprintScreens").replaceChildren();
  for (const [mode, label] of [
    ["fresh", "매번 새 카트"],
    ["reuse", "전용 카트 · 재계산"],
  ]) {
    const r = collection[mode + suffix];
    const { cells, hits, min } = timesFor(r, slack);
    row(
      "sprintScreens",
      mode,
      label,
      "등록 포함 요청 " + r.requests + "건",
      hits + " / 4건 충족",
      Number.isFinite(min)
        ? "전체 표시 중 최소 " + (min / 1000).toFixed(2) + "초 남음"
        : "정확한 표시 없음",
      cells,
      mode === "reuse",
    );
  }
  const cold = collection["fresh" + suffix],
    warm = collection["reuse" + suffix];
  $("tail").textContent =
    "가격 원복을 적용한 뒤에도 화면에 남은 알림은 새 카트 " +
    cold.after_applied +
    "건, 재계산 " +
    warm.after_applied +
    "건입니다. 최초 표시와 별도로 셌습니다. 한도가 1원 낮은 세 번째 기기까지 각 방식에서 총 9번 확인했습니다.";
}
for (const key of ["sprintLength", "sprintLag", "sprintSlack"])
  $(key).onchange = sprintScreen;
sprintScreen();
const { load, race, shop, fuel } = records.sprint;
for (const [key, label] of [
  ["fresh", "매번 새 카트"],
  ["old", "기존 카트만 조회"],
  ["reuse", "기존 카트 · 재계산"],
]) {
  const r = load[key];
  row(
    "sprintLoad",
    key,
    label,
    "총 요청 " + num(r.calls) + "건",
    num(r.hits) + " / 400건",
    r.runs.join(" · ") + "건",
    r.hits / 400,
    key === "reuse",
  );
  const val =
    key === "fresh" ? race.actual : race.reads[key === "old" ? 0 : 2].values;
  row(
    "sprintRace",
    key,
    label,
    "배송료 " + num(val[1]) + "원",
    num(val[3]) + "원",
    key === "fresh"
      ? "기준 합계"
      : "불일치 " + r.wrong + " / " + r.pairs + "건",
    0,
    key === "reuse",
  );
}
$("sprintHistory").textContent =
  "프랑스 경유 가격 이력으로 감시를 모의했을 때 " +
  num(fuel.checks) +
  "번의 확인 중 120초 안에 재사용할 기회는 " +
  fuel.uses_120 +
  "번뿐이었습니다. 화장품 이력에서 최초 한도 초과 관측 때 준비한 " +
  num(shop.first_prepare) +
  "건 중 첫 적격 관측까지 120초 내였던 것은 " +
  shop.first_120 +
  "건입니다. 평소에는 할인 전용 카트를 미리 만들 이유가 약합니다.";

function preparation() {
  const n = Number($("sprintCount").value),
    shared = $("sprintSetup").value === "both",
    fresh = 3 * n + (shared ? 300 : 0),
    again = 300 + n,
    delta = fresh - again;
  $("repeatCount").textContent = num(n) + "회";
  $("sprintCost").replaceChildren();
  for (const [name, v] of [
    ["매번 새 카트", num(fresh) + "건"],
    ["전용 카트 · 재계산", num(again) + "건"],
    [
      "재계산 시 요청 변화",
      delta === 0
        ? "같음"
        : num(Math.abs(delta)) + (delta > 0 ? "건 감소" : "건 증가"),
    ],
  ]) {
    const item = el("div");
    item.append(el("small", name), el("strong", v));
    $("sprintCost").append(item);
  }
  $("sprintChoice").textContent = shared
    ? "이미 필요한 최초 확인에 각각 300건을 씁니다. 이후 한 번 확인할 때마다 두 요청을 아낍니다."
    : "새 카트 방식이 다른 경로에서 이미 기준 가격을 확인했다고 가정한 비교입니다. 전용 카트 100개를 더 준비하면 먼저 300건이 듭니다. 150회에서 요청 수가 같고 151회부터 줄어듭니다.";
}
$("sprintSetup").onchange = preparation;
$("sprintCount").oninput = preparation;
preparation();

const cut = records.cutoff;
$("cutoffDownload").onclick = () => download("OfferWatch-Cutoff.zip", cut.kit);
function cutoffTrial() {
  const scene = $("cutCase").value,
    limit = $("cutLimit").value,
    metric = $("cutScore").value,
    group = cut.cases[scene],
    max = limit === "once" ? 1 : 2,
    duration = metric === "visible" ? "visible_ms" : "left_ms",
    threshold = metric === "timely" ? 1 : 3000;
  $("cutStory").textContent = {
    extension:
      "첫 행사 종료를 10초 늦췄습니다. 연장 공지는 원래 종료 시각이 지난 뒤에 도착했습니다.",
    late: "첫 공지는 마감 2.3초 전에 전달했습니다. 두 번째 공지는 행사 초반에 전달했습니다.",
    early:
      "새 행사를 알린 뒤 첫 행사의 취소 공지가 뒤늦게 왔습니다. 새 행사도 예정보다 6초 일찍 끝났습니다.",
  }[scene];
  $("cutTable").replaceChildren();
  for (const [key, name] of [
    ["plain", "총액 HTML"],
    ["time", "총액 + 종료"],
    ["html", "행사 ID 포함 HTML"],
    ["json", "행사 ID 포함 JSON"],
    ["cart", "카트에서만 ID 확인"],
  ]) {
    const item = group[key + "_" + limit],
      cells = el("div", undefined, "dots");
    for (const sale of [1, 2]) {
      const samples = item.episodes.filter(
          (x) => x.sale === sale && !x.unknown,
        ),
        ms = Math.max(...samples.map((x) => x[duration]));
      const label = !samples.length ? "—" : (ms / 1000).toFixed(2) + "초";
      const cell = el(
        "i",
        label,
        !samples.length ? "" : ms >= threshold ? "hit" : "late",
      );
      const title =
        sale +
        "번 행사 · " +
        (!samples.length
          ? "미표시"
          : samples
              .map(
                (e) =>
                  "남은 " +
                  num(e.left_ms) +
                  "ms 중 " +
                  num(e.visible_ms) +
                  "ms 관측",
              )
              .join(" / "));
      cell.setAttribute("role", "img");
      cell.setAttribute("aria-label", title);
      cell.title = title;
      cells.append(cell);
    }
    const tail = Math.max(0, ...item.episodes.map((x) => x.after_ms));
    row(
      "cutTable",
      key,
      name,
      "개인 요청 " + item.requests + "건 · 중복 " + item.repeated + "건",
      item[metric] + " / " + max + "건",
      tail ? "원복 후 " + num(tail) + "ms" : "원복 후 관측 없음",
      cells,
      key === "html" || key === "json",
    );
  }
  $("cutResult").textContent = (
    max === 1
      ? {
          extension:
            "모두 첫 행사에서 한 번 알렸습니다. 연장과 다음 행사에는 알림 기회가 남지 않았습니다.",
          late: "총액만 공개하고 개인 카트에서 마감을 읽어도 다음 행사에 알릴 수 있습니다. 다만 첫 행사를 걸러내는 데 카트 조회가 한 번 더 들었습니다.",
          early:
            "첫 행사에서 한 번 알렸습니다. 새 행사에 알리지 않는 조건이므로 뒤늦은 취소의 영향은 두 번 허용했을 때 살펴보세요.",
        }
      : {
          extension:
            "종료만 받은 기기는 연장을 두 번째 기회로 썼습니다. 카트에서만 행사 ID를 읽은 기기는 연장을 구분하는 데 조회 한 번을 더 썼습니다.",
          late: "총액만 읽은 기기는 이전 행사의 종료를 놓쳐 같은 가격의 재개를 구별하지 못했습니다. 총액에 종료를 더하면 늦은 첫 공지를 거를 수 있었습니다.",
          early:
            "취소 공지에 행사 ID가 빠지면 새 행사까지 닫혔습니다. ‘첫 표시 때 3초’와 ‘화면에 3초’로 바꾸면 차이가 보입니다. ID를 받은 기기에도 원복 뒤 잠시 가격이 남았습니다.",
        }
  )[scene];
}
for (const key of ["cutCase", "cutLimit", "cutScore"])
  $(key).onchange = cutoffTrial;
cutoffTrial();
const keep = (key) =>
    Object.values(cut.retained).reduce((s, row) => s + row[key], 0),
  allPrices = Object.values(cut.prices).reduce((a, b) => a + b, 0);
$("cutEvidence").textContent =
  "Bareket에서 같은 금액으로 다시 관측한 " +
  num(allPrices) +
  "쌍 중 " +
  num(cut.prices.extension) +
  "쌍은 같은 조건의 연장이었습니다. Chromium에서 예전 객체를 늦게 닫은 뒤 새 알림이 남은 횟수는 태그 재사용 " +
  keep("held") +
  "/12, 행사별 태그 " +
  keep("unique2") +
  "/12였습니다. 이는 브라우저 등록 기록입니다. 별도 WooCommerce 시험에서는 조회 중 가격 변경을 유도하자 ID와 마감을 대조해도 무효 사례 24건 중 " +
  cut.races.window.wrong +
  "건을 잘못 허용했습니다.";
function closingTrial() {
  const field = $("cutAnchor").value,
    fmt = (n) => (n > 0 ? "+" : "") + num(n);
  $("cutClose").replaceChildren();
  for (const [key, title, hint] of [
    ["advance", "변경 예정 0.5초 전", "판매자가 미리 공지"],
    ["saved", "저장 완료 직후", "장바구니 확인 전"],
    ["confirmed", "카트 확인 직후", "독립 카트로 원복 확인"],
    ["delay", "확인 뒤 1.5초 지연", "전달 대기"],
    ["lost", "취소 공지 유실", "기기 자체 만료"],
  ]) {
    const times = cut.closing[key].map((x) => x[field]).sort((a, b) => a - b);
    const bar = el("div", undefined, "deviation");
    const fill = el("i");
    fill.style.left = 20 + Math.min(0, times[2]) / 60 + "%";
    fill.style.width = Math.abs(times[2]) / 60 + "%";
    bar.append(fill);
    row(
      "cutClose",
      key,
      title,
      hint,
      fmt(times[2]) + " ms",
      fmt(times[0]) + " ~ " + fmt(times.at(-1)),
      bar,
      key === "saved",
    );
  }
  $("cutPrecision").textContent =
    "세로선이 기준 시각입니다. 왼쪽은 그 전, 오른쪽은 그 뒤입니다. 조건별 5회, 표본 간격은 최대 " +
    Math.max(
      ...Object.values(cut.closing)
        .flat()
        .map((x) => x.gap),
    ) +
    "ms입니다. 마지막으로 가격을 본 시각과 화면이 사라진 시각에는 차이가 있을 수 있습니다.";
}
$("cutAnchor").onchange = closingTrial;
closingTrial();

function lagTest() {
  const data = cut.parallel[$("cutLag").value];
  const samples = (key) => data[key].map((x) => x.blank).sort((a, b) => a - b);
  const direct = samples("saved"),
    waited = samples("confirmed"),
    diff = waited[2] - direct[2];
  const wrap = $("cutLagStats");
  wrap.replaceChildren();
  for (const [k, t] of [
    ["저장 직후 전송", num(direct[2]) + " ms"],
    ["카트 확인 뒤 전송", num(waited[2]) + " ms"],
    [
      "중앙값의 비",
      direct[2] > 0 ? (waited[2] / direct[2]).toFixed(1) + "배" : "비교 불가",
    ],
  ]) {
    const cell = el("div");
    cell.append(el("small", k), el("strong", t));
    wrap.append(cell);
  }
  $("cutLagNote").textContent =
    "각 5회, 중앙값 차이 " +
    num(diff) +
    "ms입니다. 저장 직후 전송은 " +
    direct[0] +
    "~" +
    direct[4] +
    "ms, 카트 확인 뒤 전송은 " +
    waited[0] +
    "~" +
    waited[4] +
    "ms였습니다. 앞서 표시한 가격의 회수만 측정했습니다. 알림 성공률이나 매출에 이 배수를 적용할 수 없습니다.";
}
$("cutLag").onchange = lagTest;
lagTest();
