"use strict";
const $ = (id) => document.getElementById(id),
  fmt = (v) => v.toLocaleString("ko-KR"),
  cases = evidence.cases;
function el(tag, label, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (label !== null) e.textContent = label;
  return e;
}
function line(id, key, label, detail, middle, total, after, highlight = false) {
  const row = el("div", null, highlight ? "line best" : "line"),
    a = el("div"),
    b = el("div");
  row.dataset.key = key;
  a.append(el("b", label), el("small", detail));
  b.append(el("b", total), el("small", after));
  if (typeof middle === "number") {
    const bar = el("i");
    bar.style.width = 100 * middle + "%";
    middle = el("div", null, "track");
    middle.append(bar);
  }
  row.append(a, middle, b);
  $(id).append(row);
}
function renderCase() {
  const k = $("case").value,
    group = cases[k],
    single = $("budget").value === "1";
  const noNew = k === "steady",
    steps = ["저장", "기한 연장", "정상가", "새 할인"];
  if (k !== "full") steps[1] = "시작일 수정";
  if (noNew) steps.splice(2, 2, "기한 연장", "종료");
  else if (k !== "full") steps[2] = "공지 누락";
  const strip = $("sequence");
  strip.replaceChildren();
  steps.forEach((x, i) => {
    if (i) strip.append(el("b", "→"));
    strip.append(
      el(
        "span",
        x,
        x === "공지 누락" ? "gap" : x === "새 할인" ? "turned" : "",
      ),
    );
  });
  const labels = {
    native: ["기본 가격 HTML", "정상가 관측 뒤 할인"],
    dated: ["기본 시작일", "저장 시각과 비교"],
    eager: ["등록부터 카트", "최초 별도 확인 포함"],
    cart: ["후보마다 카트", "저장한 할인 건너뜀"],
    changed: ["변경 때만 카트", "가격·시작·종료 기준"],
    limited: ["첫 후보 카트", "저장한 할인 건너뜀"],
    html: ["전환 근거 HTML", "카트에서 대조"],
    json: ["전환 근거 JSON", "카트에서 대조"],
    one: ["전환 근거 JSON", "카트에서 대조"],
  };
  const names = single
    ? ["limited", "one"]
    : ["native", "dated", "eager", "cart", "changed", "html", "json"];
  $("table").replaceChildren();
  for (const m of names) {
    const r = group[m],
      status = r.wrong
        ? "기존 행사 오인"
        : r.valid
          ? "유효 " + (r.visible_ms / 1000).toFixed(2) + "초"
          : noNew
            ? "정상 무알림"
            : "새 행사 놓침";
    line(
      "table",
      m,
      ...labels[m],
      el("b", status, "state " + (r.wrong ? "bad" : r.valid ? "ok" : "")),
      "개인 요청 " + r.requests + "건",
      r.tail
        ? "원복 뒤 " + fmt(r.tail) + "ms"
        : r.origin
          ? "잔류 관측 없음"
          : "표시 없음",
      ["json", "html", "one"].includes(m),
    );
  }
  $("story").textContent = single
    ? noNew
      ? "새 할인이 없었습니다. 첫 후보를 확인한 기기는 카트 한 번을 썼고, 전환 근거를 받은 기기는 한 번도 쓰지 않았습니다."
      : "첫 후보는 기존 할인 정정이었습니다. 카트만 확인하면 유일한 기회를 썼습니다. 매장이 직전 정가 시각을 함께 주면 다음 할인 때 카트를 쓸 수 있었습니다."
    : {
        full: "정상가를 본 뒤라 기본 HTML로도 새 할인을 알렸습니다. 두 조건 모두 개인 요청은 3건이었습니다.",
        lost: "기본 HTML에서는 같은 할인이 이어진 것처럼 보였습니다. 시작일만 읽은 기기는 기존 행사가 정정됐을 때 이미 알림을 보냈습니다.",
        retro:
          "실제 할인은 새로 시작됐지만 상품가와 시작·종료 시각이 직전 정정과 같습니다. 공개 항목이 바뀔 때만 확인한 기기는 새 할인을 놓쳤습니다.",
        steady:
          "할인 중 시작일과 종료일만 바꿨습니다. 새로 열린 행사가 없으므로 아무 알림이 없어야 합니다.",
      }[k];
  $("controls").textContent =
    "이 회차의 최대 화면 표본 간격은 " +
    Math.max(...Object.values(group).map((r) => r.gap)) +
    "ms입니다. 한도를 1원 낮춘 기기와 철회한 기기는 모두 조용했습니다. 기본 HTML과 날짜 대조도 최종 합계는 각자의 카트에서 확인했습니다.";
}
$("mexico").textContent =
  "별도 멕시코 Steam 이력에서 정가 표기를 거친 할인 재진입 " +
  fmt(evidence.mx[0]) +
  "건을 재생했습니다. 정가 공지를 절반씩 무작위로 누락시키자 전환을 직접 확인한 수는 " +
  fmt(evidence.mx[1]) +
  "건이었습니다. 이는 과거 가격표에 적용한 모의 결과입니다.";
function cost() {
  const source = $("panel").value,
    cut = parseInt($("drop").value, 10),
    path = $("route").value;
  const keys =
    source === "all"
      ? Object.keys(evidence.prices)
      : source === "winter"
        ? ["dec", "jan", "feb"]
        : [source];
  let watches = 0,
    hits = 0,
    near = 0,
    base = 0,
    later = 0,
    blind = 0;
  for (const key of keys) {
    const p = evidence.prices[key][cut],
      r = p.cost[path];
    watches += p.n;
    hits += p.first;
    near += p.near;
    base += r.enroll;
    later += r.defer;
    blind += r.no_amount;
  }
  $("stats").replaceChildren();
  for (const [label, value] of [
    ["모의 감시", fmt(watches) + "건"],
    ["첫 하락 후보", fmt(hits) + "건"],
    [
      "등록 확인 포함 ÷ 후보만",
      later ? (base / later).toFixed(2) + "배" : "비교 불가",
    ],
  ]) {
    const box = el("div");
    box.append(el("small", label), el("strong", value));
    $("stats").append(box);
  }
  const shared = later - 3 * hits,
    maximum = Math.max(base, later, blind, 1);
  $("costs").replaceChildren();
  for (const [id, label, cost, desc] of [
    ["enroll", "등록과 후보 확인", base, "가격 공지"],
    ["defer", "후보만 확인", later, "가격 공지"],
    ["no_amount", "변경마다 확인", blind, "금액 없는 공지"],
  ]) {
    line(
      "costs",
      id,
      label,
      desc,
      cost / maximum,
      fmt(cost) + "단위",
      "개인 카트 " + fmt((cost - shared) / 3) + "회",
      id === "defer",
    );
  }
  const room = Math.floor(watches / 3) - 3 * hits;
  $("breakpoint").textContent =
    (hits
      ? "후보 중 " +
        fmt(near) +
        "건은 직전 15분 구간에도 한도 밖 가격을 확인했습니다. "
      : "첫 하락을 관측한 상품이 없어 알림 효과를 판단할 수 없습니다. ") +
    "공통 비용은 " +
    fmt(shared) +
    "단위입니다. " +
    (room < 0
      ? "공통 비용이 0이어도 등록 생략만으로 10배 절감은 어렵습니다."
      : "등록 생략으로 10배 차이가 나려면 공통 비용이 " +
        fmt(room) +
        "단위 이하여야 합니다.") +
    " 기존에 후보만 확인했다면 등록 생략에 따른 절감은 없습니다.";
}
$("records").textContent =
  "REES46의 조회 이력 " +
  fmt(evidence.records) +
  "행을 다시 계산했습니다. 10%가 등록한다고 가정하고 기준가보다 낮아진 첫 관측을 후보로 셉니다. 실제 행사나 알림 도달을 확인한 수치는 아닙니다.";
for (const key of ["case", "budget"]) $(key).onchange = renderCase;
for (const key of ["panel", "drop", "route"]) $(key).onchange = cost;
renderCase();
cost();
const samples = Object.values(evidence.closing).flat();
for (const [key, name, desc] of [
  ["wait", "다시 확인하고 실행", "카트·상품 재확인"],
  ["zip", "저장 직후 실행", "새 프로세스"],
  ["warm", "실행 중인 기기에서 처리", "같은 프로세스"],
]) {
  const r = evidence.closing[key],
    vals = r.map((q) => q.blank).sort((a, b) => a - b);
  line(
    "times",
    key,
    name,
    desc,
    vals[2] / Math.max(...samples.map((v) => v.blank)),
    vals[2] + "ms",
    vals[0] + "~" + vals.at(-1) + "ms",
    key === "warm",
  );
}
$("precision").textContent =
  "로컬 화면의 최대 표본 간격은 " +
  Math.max(...samples.map((v) => v.gap)) +
  "ms입니다. 7ms는 그보다 짧습니다. 실제 소거 시각은 표본 사이에 있고 외부 전달 시간은 포함하지 않았습니다.";
function downloadKit(name, bytes) {
  const link = el("a");
  link.download = name;
  const url = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(bytes), (x) => x.charCodeAt(0))], {
      type: "application/zip",
    }),
  );
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 8000);
}

$("download").onclick = () => downloadKit("OfferWatch-Next.zip", evidence.kit);
$("download-ledger").onclick = () =>
  downloadKit("OfferWatch-Ledger.zip", evidence.ledger.zip);
function ledgerTrial() {
  const row = evidence.ledger.cases[$("offline").value],
    intent = $("intent").value,
    allow = row.truth[intent];
  const money = (v) => fmt(v) + "원";
  $("journey").replaceChildren(
    el("span", "관심 저장"),
    ...(row.prior.length
      ? row.prior.map((history, i) =>
          el("span", i + 1 + "회차 · " + history.map(money).join(" → "), "gap"),
        )
      : [el("span", "정상가", "gap")]),
    el("span", "복귀 · 100,000원", "turned"),
  );
  $("verdict").textContent = allow
    ? "지금 한 번 알립니다."
    : "이번에는 알리지 않습니다.";
  $("reason").textContent =
    intent === "latest"
      ? "이전 행사를 놓쳐도 괜찮습니다. 방금 확인한 배송 포함 금액이 한도에 맞습니다."
      : !row.prior.length
        ? "지금이 등록 뒤 첫 회차이고 현재 금액도 예산에 맞습니다."
        : intent === "episode"
          ? "처음 열린 행사가 이미 끝났습니다. 당시 금액은 이 결정에 영향을 주지 않습니다."
          : allow
            ? "앞선 회차는 1원 차이로 예산을 넘었습니다. 이번이 처음 한도에 든 회차입니다."
            : "앞선 행사에서 이미 예산에 든 적이 있습니다. 그 행사는 끝났습니다.";
  $("ledger-table").replaceChildren();
  const choices = [
    ["html", "기본 가격 HTML", "정상가 관측 필요"],
    ["latest", "현재 행사만", "정상가에서 바뀐 시각"],
  ];
  if (intent === "price")
    choices.push(["one", "직전 한 회차", "직전 회차 최저가"]);
  if (intent !== "latest")
    choices.push([
      intent,
      "종료 이력",
      intent === "episode" ? "회차 시작 시각" : "시작 시각과 회차 최저가",
    ]);
  for (const [key, title, detail] of choices) {
    const rec = row.lanes[key],
      sent = rec.visible > 0,
      good = allow === sent;
    const text = sent
      ? allow
        ? "요청대로 표시"
        : "뒤 행사 오인"
      : allow
        ? "기회 놓침"
        : "정상 무알림";
    line(
      "ledger-table",
      key,
      title,
      detail,
      el("div", text, good ? "state ok" : "state bad"),
      "개인 요청 " + rec.requests + "건",
      sent
        ? (rec.visible / 1000).toFixed(2) + "초 · 취소 뒤 " + rec.tail + "ms"
        : "표시 없음",
      key === intent,
    );
  }
  $("ledger-note").textContent =
    intent === "latest"
      ? "이 요청에는 앞선 할인 이력이 필요 없습니다. Next로 확인할 수 있습니다."
      : "현재 정보만으로 알림을 보낸 기기도 같은 가격을 확인했습니다. 이 표에서는 선택한 요청과 회차까지 맞아야 성공입니다.";
}
function ledgerHistory() {
  const days = parseInt($("silence").value, 10),
    cut = parseInt($("ledger-drop").value, 10);
  const r = evidence.ledger.history[days][cut];
  $("ledger-stats").replaceChildren();
  for (const [label, n] of [
    ["확인 대상", r.proof_live],
    ["지금이 첫 적격 회차", r.proof_first_in_cap],
    ["앞선 기회가 끝난 상품", r.proof_prior_under],
  ]) {
    const cell = el("div");
    cell.append(el("small", label), el("strong", fmt(n) + "건"));
    $("ledger-stats").append(cell);
  }
  $("history-note").textContent =
    "재할인을 모두 막으면 " +
    fmt(r.proof_overblocked) +
    "건을 놓치고, 직전 한 회차만 보면 " +
    fmt(r.proof_one_wrong) +
    "건을 잘못 허용합니다. 이 구간에서는 최근 두 회차와 압축 이력이 모두 전체 이력과 일치했습니다. 실제 사용자나 결제·알림 기록은 없습니다.";
}
for (const k of ["intent", "offline"]) $(k).onchange = ledgerTrial;
for (const k of ["silence", "ledger-drop"]) $(k).onchange = ledgerHistory;
ledgerTrial();
ledgerHistory();

$("download-agenda").onclick = () =>
  downloadKit("OfferWatch-Agenda.zip", evidence.agenda.zip);
function scheduleTrial() {
  const k = $("appointment").value,
    choice = $("compare-when").value;
  const row = evidence.agenda.cases[k];
  const ways = {
    html: "기본 가격 HTML",
    plain: "시각 없는 상품 API",
    time: "확인 시각이 있는 HTML",
    agenda: "시각이 있는 상품 API",
    once: "첫 예고에 한 번만",
    job: "작업 완료 직후",
    both: "예고와 시작 신호 함께",
  };
  const keys =
    choice === "all"
      ? Object.keys(ways)
      : choice === "main"
        ? ["html", "agenda", "job", "both"]
        : ["html", "plain", "time", "agenda"];
  const span = (pair) => pair.join("~") + "초";
  $("agenda-road").replaceChildren(
    el("span", "처음 예약 " + span(row.initial)),
    el(
      "span",
      row.actual ? "실제 할인 " + span(row.actual) : "예약 취소",
      row.eligible ? "turned" : "gap",
    ),
    el("span", row.worker ? "시작 작업 " + row.worker + "초" : "작업 없음"),
  );
  $("agenda-rows").replaceChildren();
  for (const name of keys) {
    const v = row.methods[name],
      hit = v.visible > 0;
    const result = hit
      ? "표시 성공"
      : !row.eligible
        ? "정상 무알림"
        : v.state === "short"
          ? "표시 시간 부족"
          : "기회 놓침";
    const times = v.times.map((t) => (t / 1000).toFixed(1) + "초").join(" · ");
    line(
      "agenda-rows",
      name,
      ways[name],
      times,
      el("div", result, "state " + (hit === row.eligible ? "ok" : "bad")),
      hit ? (v.visible / 1000).toFixed(2) + "초 표시" : "표시 없음",
      "공개 " + v.public + " · 개인 " + v.private + "건",
      name === "both" || (choice === "format" && name === "agenda"),
    );
  }
  const why = {
    short:
      "8초에 다시 보면 할인 중입니다. 하지만 종료 1초 전까지 3초를 표시하려면 이미 늦습니다. 확인 시각을 함께 읽은 기기는 5초 무렵 다시 봤습니다.",
    late: "작업이 끝나기 전부터 할인가가 카트에 적용됐습니다. 기기는 8초 무렵 예약을 다시 확인하고 12초 무렵 실제 가격을 검증했습니다.",
    delay:
      "첫 예고 시각에 아직 정상가였습니다. 두 번째 기회를 남긴 기기는 수정된 시작을 읽고 16초 무렵 다시 확인했습니다.",
    early:
      "기존 예고보다 13초 일찍 시작했습니다. 작업을 관측한 호스트가 남은 확인 한 번을 앞당기면 제때 알릴 수 있습니다.",
    blind:
      "시작은 빨라졌고 작업은 끝난 뒤에야 실행됐습니다. 다음 정기 조회 때는 3초를 보여 줄 시간이 부족했습니다. 모든 방법이 놓쳤습니다.",
    wide: "시간이 넉넉해 정기 조회로도 충분했습니다. 시작 시각은 더 일찍 확인하는 데 도움이 됐습니다.",
    cancel:
      "예정 시각에는 정상가였습니다. 안내받은 시각만으로 할인이나 발송을 확정하지 않습니다.",
    above:
      "97,501원에 배송비 2,500원을 더하면 한도보다 1원 비쌉니다. 개인 카트를 열 필요가 없었습니다.",
  };
  $("agenda-why").textContent = why[k];
}
function scheduleHistory() {
  const field = $("agenda-goal").value,
    count = evidence.agenda.opportunities;
  const names = {
    even: "등간격 확인",
    store: "지점별 과거 시각",
    next_only: "다음 인하 시각",
    confirm10: "인하 10분 뒤 신호",
    sunday: "금요일과 일요일",
    hybrid: "첫 예고와 일요일",
  };
  const series = Object.entries(names).map(([key, name]) => ({
    key,
    name,
    ...evidence.agenda.prices[key],
  }));
  series.sort((a, b) => b[field] - a[field]);
  $("agenda-history").replaceChildren();
  for (const [index, r] of series.entries()) {
    line(
      "agenda-history",
      r.key,
      r.name,
      "조회 " + fmt(r.used) + "회",
      r[field] / count,
      fmt(r[field]) + "건",
      ((100 * r[field]) / count).toFixed(1) + "%",
      index === 0,
    );
  }
  $("agenda-goal-note").textContent =
    field === "minute15"
      ? "시각이 정확하면 빠르게 찾을 수 있습니다. 실제 인하 신호가 10분 뒤에 도착해도 결과가 비슷했습니다."
      : "오래 유지된 저가도 인정하면 마지막 확인을 일요일까지 남겨 두는 방식이 유리했습니다. 실제 카트나 기기 표시는 측정하지 않았습니다.";
}
function phaseTest() {
  const d = +$("length-sale").value,
    n = +$("reads-sale").value,
    shift = +$("shift-sale").value,
    delay = d * +$("signal-sale").value;
  const r = evidence.agenda.phase.find(
    (t) =>
      t.budget === n &&
      t.duration === d &&
      t.shift === shift &&
      t.delay === delay,
  );
  $("phase-stats").replaceChildren();
  for (const [name, key] of [
    ["정기 조회", "fixed"],
    ["확인 예고", "hint"],
    ["작업 신호", "job"],
    ["예고와 신호", "both"],
  ]) {
    const item = el("div");
    item.append(el("small", name), el("strong", fmt(r[key][0]) + "건"));
    $("phase-stats").append(item);
  }
  $("phase-note").textContent =
    "매번 시작 시간이 고르게 달라지고 별도 신호가 없을 때, " +
    n +
    "회 조회만으로 맞힐 수 있는 이론상 상한은 " +
    fmt(r.bound) +
    "건입니다. 이 표는 가상 시각의 계산이며 실사용 효과가 아닙니다.";
}
$("appointment").onchange = $("compare-when").onchange = scheduleTrial;
$("agenda-goal").onchange = scheduleHistory;
for (const k of ["length-sale", "shift-sale", "reads-sale", "signal-sale"])
  $(k).onchange = phaseTest;
scheduleTrial();
scheduleHistory();
phaseTest();

$("download-retime").onclick = () =>
  downloadKit("OfferWatch-Retime.zip", evidence.retime.zip);
function corrections() {
  const name = $("retime-case").value,
    scope = $("retime-count").value,
    row = evidence.retime.cases[name];
  const labels = {
    html: "기본 가격 HTML",
    both: "8초 주기와 예약",
    front: "4초 주기와 예약",
    move: "8초 주기와 수정 신호",
    grace: "수정 지연 2초 허용",
    one: "예약에 한 번",
    single: "마지막도 수정 허용",
  };
  const group = Object.keys(labels).filter(
    (k) =>
      scope === "all" || ["one", "single"].includes(k) === (scope === "one"),
  );
  $("retime-road").replaceChildren(
    el("span", row.edit + "초에 변경"),
    el("span", "수정 신호 " + (row.webhook / 1000).toFixed(2) + "초"),
    el(
      "span",
      row.actual ? "실제 할인 " + row.actual.join("~") + "초" : "할인 취소",
      row.eligible ? "turned" : "gap",
    ),
  );
  $("retime-rows").replaceChildren();
  for (const key of group) {
    const v = row.methods[key],
      success = v.visible > 0,
      ok = success === row.eligible;
    const mark = success
      ? "표시 성공"
      : !row.eligible
        ? "정상 무알림"
        : v.state === "short"
          ? "시간 부족"
          : "기회 놓침";
    const moments = v.times
      .map((t) => (t / 1000).toFixed(1) + "초")
      .join(" · ");
    line(
      "retime-rows",
      key,
      labels[key],
      moments,
      el("div", mark, "state " + (ok ? "ok" : "bad")),
      success ? (v.visible / 1000).toFixed(2) + "초 표시" : "표시 없음",
      "상품 " + v.public + " · 카트 요청 " + v.private + "건",
      scope === "one" ? key === "single" : key === "move",
    );
  }
  const notes = {
    blind:
      "수정 시각을 쓰면 첫 확인이 앞당겨집니다. 이 일정에서는 정기 확인을 처음부터 4초로 잡아도 성공했습니다.",
    shift:
      "6초에 할인으로 바뀝니다. 4초에 정가를 확인한 기기도 새 예약을 읽고 남겨 둔 조회를 사용했습니다.",
    prompt:
      "매장 시작 신호가 제때 왔습니다. 기존 예약을 따르던 기기도 확인을 앞당길 수 있었습니다.",
    lag: "수정 신호가 개시 직후에 도착했습니다. 확인 기회를 두 번 남겨 두고 지연을 허용한 기기가 이를 사용했습니다.",
    stall:
      "수정 작업과 실제 시작 작업이 모두 늦었습니다. 정기 확인을 4초로 잡은 기기만 제때 배송 포함 금액을 알렸습니다.",
    undo: "3초에 원래 일정으로 돌아갔습니다. 조회 한 번만 허용하면 수정된 시각에 정가를 본 뒤 다시 확인할 수 없습니다.",
    cancel:
      "첫 수정 신호가 와도 현재 가격을 확인하기 전에는 알리지 않습니다. 예약 취소는 별도 신호로 받지 않았습니다.",
    above:
      "배송비를 합치면 100,001원입니다. 한도에 들지 않아 카트를 열지 않았습니다.",
    edit5:
      "4초대에는 매장이 아직 예약을 바꾸지 않았습니다. 이 기기는 남은 한 번을 기존 예약에 썼습니다.",
    edit7:
      "8초대에 정기 확인을 해도 제때 할인을 발견했습니다. 수정 신호는 이미 더 빠른 확인을 늦출 수 없습니다.",
    edit10:
      "두 정기 확인 방식 모두 첫 조회를 소진했습니다. 기본 설정은 마지막 조회를 보호합니다. 한 번만 허용한 경우와 비교하세요.",
    edit13:
      "할인이 원래 예약과 겹칩니다. 남은 시간에 따라 조회에 성공해도 표시 기한을 맞추지 못할 수 있습니다.",
  };
  $("retime-note").textContent = notes[name];
}
function adoption() {
  const key = $("retime-period").value,
    base = key === "retime" ? "agenda" : "slowbase",
    clean = $("retime-flow").value === "clean",
    p = Number($("retime-share").value) / 100;
  const values = (on) =>
    evidence.retime.scenarios.find((x) => x.active === on && x.clean === clean)
      .values;
  const quiet = values(false),
    active = values(true),
    mix = (k, i) => quiet[k][i] * (1 - p) + active[k][i] * p;
  const gain = quiet[key][0] - quiet[base][0],
    loss = active[base][0] - active[key][0],
    cross = (100 * gain) / (gain + loss),
    delta = mix(key, 0) - mix(base, 0);
  const signed = (x) => (x > 0 ? "+" : "") + x.toFixed(2);
  $("retime-portion").textContent = Math.round(p * 100) + "%";
  $("retime-stats").replaceChildren();
  for (const [label, n] of [
    ["기존 기회 / 352건", mix(base, 0).toFixed(2)],
    ["수정 반영 / 352건", mix(key, 0).toFixed(2)],
    ["조회 횟수 변화", signed(mix(key, 1) - mix(base, 1))],
    ["효과가 바뀌는 비율", cross.toFixed(2) + "%"],
  ]) {
    const cell = el("div");
    cell.append(el("small", label), el("strong", n));
    $("retime-stats").append(cell);
  }
  $("retime-advice").textContent =
    (delta > 0
      ? "수정 신호를 시험할 조건입니다. "
      : "기존 예약과 시작 신호가 유리합니다. ") +
    "수정 신호를 쓰면 구매 가능 시간 안에 조회할 기회가 " +
    Math.abs(delta).toFixed(2) +
    "건 " +
    (delta > 0 ? "늘어납니다. " : "줄어듭니다. ") +
    "추가로 발행할 수정 신호 " +
    evidence.retime.signals +
    "건의 비용은 별도입니다.";
}
for (const id of ["retime-case", "retime-count"]) $(id).onchange = corrections;
for (const id of ["retime-period", "retime-flow"]) $(id).onchange = adoption;
$("retime-share").oninput = adoption;
corrections();
adoption();
$("download-evening").onclick = () =>
  downloadKit("OfferWatch-Evening.zip", evidence.evening.zip);
function eveningResult() {
  const name = $("evening-case").value;
  const exact = $("evening-criterion").value === "timely";
  const base = evidence.evening.base[name],
    extra = evidence.evening.extra[name];
  const source = base || extra,
    [before, end] = source.ends;
  const labels = {
    html: "가격 HTML · 14초",
    early: "무조건 7초",
    first: "처음 들은 마감만",
    adapt: "수정 반영",
    rescue: "연장 시 한 번 더",
    quiet: "조기 확인 불허",
    bare: "가격만 사용",
    time: "가격 옆 마감",
    api: "API 마감",
  };
  $("evening-road").replaceChildren(
    el("span", "첫 마감 " + before + "초"),
    el(
      "span",
      end === null
        ? "취소"
        : name === "replace"
          ? "행사 교체"
          : end === before
            ? "변경 없음"
            : (name === "late" ? "10" : "5") + "초에 " + end + "초로 변경",
      end === before && name !== "replace" ? "" : "gap",
    ),
    el(
      "span",
      source.eligible ? "목표 " + Math.min(14, end - 8) + "초" : "표시 금지",
      "turned",
    ),
  );
  const list = $("evening-rows");
  list.replaceChildren();
  for (const [panel, title] of [
    [base, "기본 시험 · 첫 신호 이후"],
    [extra, "추가 시험 · 모두 7초에 상품 한 번 조회"],
  ]) {
    if (!panel) continue;
    list.append(el("h3", title));
    for (const [key, v] of Object.entries(panel.methods)) {
      const success = exact ? v.timely : !!v.visible;
      const ok = success === panel.eligible;
      const state = !panel.eligible
        ? "정상 무알림"
        : v.early && exact
          ? "너무 이른 표시"
          : v.late && exact
            ? "뒤늦은 표시"
            : success
              ? exact
                ? "제때 표시"
                : "가격 일치"
              : key === "quiet"
                ? "앞당기지 않음"
                : v.state === "short"
                  ? "시간 부족"
                  : "표시 보류";
      const start = v.times.length
        ? "카트 " + v.times.map((t) => (t / 1000).toFixed(1) + "초").join(" · ")
        : "카트 생략";
      line(
        "evening-rows",
        key,
        labels[key],
        start,
        el("div", state, "state " + (ok ? "ok" : key === "quiet" ? "" : "bad")),
        v.visible ? (v.visible / 1000).toFixed(2) + "초 표시" : "표시 없음",
        "상품 " + v.public + " · 카트 요청 " + v.private + "건",
        key === "adapt" || key === "time",
      );
    }
  }
  const notes = {
    lost_cut:
      "마감이 앞당겨진 사실을 뒤늦게 카트에서 알면 시간이 부족합니다. 7초에 같은 응답을 받아도 마감을 읽어야 확인을 9초로 옮겼습니다.",
    lost_extend:
      "연장이 누락되면 9초에 카트를 열어도 표시를 보류합니다. 14초에 다시 열거나 7초에 공개 마감을 읽으면 희망 시각을 지킵니다.",
    cut: "단축 신호가 도착하면 첫 카트 확인을 14초에서 9초로 옮깁니다. 조기 확인을 허용하지 않은 기기는 그대로 기다렸습니다.",
    extend:
      "연장을 알면 9초에 열려던 카트를 14초로 미룹니다. 소식을 놓치면 같은 가격에도 너무 일찍 확인할 수 있습니다.",
    late: "10초에 마감이 바뀌면서 새로 계산한 목표 시각은 이미 지난 9초였습니다. 즉시 소식을 받아도 이 목표는 지킬 수 없습니다.",
    long: "마감이 충분히 늦습니다. 14초까지 기다려도 표시할 수 있습니다.",
    short:
      "7초 고정도 금액은 맞지만 사용자가 여유를 두고 원한 시각은 9초였습니다.",
    replace:
      "새 회차도 같은 10만 원입니다. 기존에 수신한 행사와 달라 모두 표시를 막았습니다.",
    cap: "배송 포함 10만 원은 사용자 한도 99,999원을 넘습니다.",
    cancel:
      "정상가로 돌아왔습니다. 마감 정보가 사라져도 그것만으로 취소를 확정하지 않습니다.",
  };
  $("evening-note").textContent =
    notes[name] +
    (exact ? "" : " 지금은 사용자가 원한 시각보다 일러도 성공으로 셉니다.");
}
function myEvening() {
  const preferred = Number($("evening-prefer").value),
    end = Number($("evening-minute").value),
    early = $("evening-early").value === "yes";
  const due = early ? Math.max(1020, Math.min(preferred, end - 30)) : preferred;
  const time = (n) =>
    Math.floor(n / 60) + "시 " + (n % 60 ? (n % 60) + "분" : "정각");
  $("evening-end").textContent = time(end);
  const stats = $("evening-summary");
  stats.replaceChildren();
  for (const [label, value] of [
    ["확인 시각", time(due)],
    ["앞당긴 시간", preferred - due + "분"],
    ["마감까지", end <= due ? "이미 마감" : end - due + "분"],
  ]) {
    const cell = el("div");
    cell.append(el("small", label), el("strong", value));
    stats.append(cell);
  }
  $("evening-advice").textContent =
    end <= due
      ? "이 시각에는 이미 끝납니다. 허용하지 않은 시간으로 앞당기지 않습니다."
      : end - due < 30
        ? "허용 시간 안에는 준비할 30분을 확보할 수 없습니다."
        : preferred === due
          ? "원하는 때에 확인해도 준비 시간이 충분합니다."
          : "준비할 30분을 남길 만큼만 앞당깁니다.";
}
for (const id of ["evening-case", "evening-criterion"])
  $(id).onchange = eveningResult;
for (const id of ["evening-prefer", "evening-early"])
  $(id).onchange = myEvening;
$("evening-minute").oninput = myEvening;
eveningResult();
myEvening();

const eveningExample = $("evening-input").value;
function storeEvenings() {
  const panel = $("evening-audit"),
    input = $("evening-input").value.trim();
  panel.replaceChildren();
  if (!input) {
    panel.textContent = "입력한 마감이 없습니다.";
    return;
  }
  const rows = input.split(/\r?\n/);
  if (rows.length > 1000 || input.length > 20000) {
    panel.textContent = "1,000줄, 20,000자까지 가능합니다.";
    return;
  }
  const early = $("evening-early").value === "yes",
    pref = Number($("evening-prefer").value);
  const plan = (t) => (early ? Math.max(1020, Math.min(t - 30, pref)) : pref);
  const stamp = (value) => {
    if (!/^(?:1[7-9]|2[0-3]):[0-5]\d$/.test(value)) return null;
    const [h, m] = value.split(":").map(Number);
    return h * 60 + m;
  };
  let impossible = 0,
    reads = 0,
    won = 0,
    lost = 0,
    noField = 0;
  const summary = [
    [0, 0, 0],
    [0, 0, 0],
  ];
  for (let i = 0; i < rows.length; i++) {
    const values = rows[i].split(",").map((s) => s.trim());
    const [first, seen, final] = values.map(stamp);
    if (
      values.length !== 3 ||
      !first ||
      (!seen && values[1] !== "-") ||
      !final ||
      [first, seen, final].includes(1020)
    ) {
      panel.textContent =
        i +
        1 +
        "번째 줄을 확인하세요. 17:01부터 23:59까지 세 시각을 쉼표로 나눕니다. 가운데만 - 를 쓸 수 있습니다.";
      return;
    }
    const initial = plan(first),
      read = early && initial > 1020;
    const updated = read && seen ? plan(seen) : initial;
    reads += Number(read);
    noField += Number(read && !seen);
    if (final < 1050 || (!early && final - 30 < pref)) {
      impossible++;
      continue;
    }
    const best = plan(final);
    won += Number(initial !== best && updated === best);
    lost += Number(initial === best && updated !== best);
    [initial, updated].forEach(
      (v, j) => summary[j][v === best ? 0 : v < best ? 1 : 2]++,
    );
  }
  for (const [i, title] of ["첫 공지만", "오후 5시 조회 반영"].entries()) {
    const [right, earlier, later] = summary[i];
    line(
      "evening-audit",
      String(i),
      title,
      "공개 조회 " + fmt(i ? reads : 0) + "건",
      el("strong", "목표 " + fmt(right) + "건"),
      "조기 " + fmt(earlier) + " · 늦음 " + fmt(later),
      "목표보다 이르거나 늦음",
    );
  }
  panel.append(
    el(
      "p",
      fmt(rows.length) +
        "건 중 설정상 30분 확보가 어려운 " +
        fmt(impossible) +
        "건은 점수에서 뺐습니다. 새로 맞춘 일정 " +
        fmt(won) +
        "건, 새로 놓친 일정 " +
        fmt(lost) +
        "건입니다. 마감 정보가 안 보인 조회 " +
        fmt(noField) +
        "건은 첫 공지를 유지했습니다." +
        (early ? "" : " 조기 확인을 켜면 기한에 맞춰 일정을 바꿀 수 있습니다."),
      "info",
    ),
  );
}
$("evening-input").oninput = storeEvenings;
$("evening-clear").onclick = () => {
  $("evening-input").value = "";
  storeEvenings();
};
$("evening-example").onclick = () => {
  $("evening-input").value = eveningExample;
  storeEvenings();
};
for (const id of ["evening-prefer", "evening-early"])
  $(id).addEventListener("change", storeEvenings);
storeEvenings();

$("download-bouquet").onclick = () =>
  downloadKit("OfferWatch-Bouquet.zip", evidence.bouquet.zip);
function bouquetResult() {
  const name = $("bouquet-case").value,
    scope = $("bouquet-scope").value,
    { cases, summary, spec } = evidence.bouquet,
    { methods, goal } = cases[name],
    letter = (n) => String.fromCharCode(n + 55),
    traits = {
      O: "기존 할인",
      D: "날짜만 수정",
      R: "할인 재개",
      S: "6초 뒤 마감",
      N: "새 할인",
      F: "포장비 별도",
      X: "한도 초과",
      "-": "정상가",
    };
  const ids = name === "reverse" ? [12, 11, 10] : [10, 11, 12];
  $("bouquet-road").replaceChildren(
    ...ids.map((i) => {
      const span = el("span", null, i === goal ? "turned" : "");
      span.append(el("b", letter(i)), el("small", traits[spec[name][i - 10]]));
      return span;
    }),
  );
  $("bouquet-note").textContent = goal
    ? "알릴 상품은 " +
      letter(goal) +
      "입니다. " +
      ({
        fee: "A는 포장비 2,200원이 더해져 총 102,200원입니다.",
        return:
          "등록 당시 할인 중이던 A는 정상가로 돌아갔다가 같은 가격으로 다시 할인했습니다.",
        reverse: "세 상품이 모두 조건을 만족합니다. C를 가장 먼저 적었습니다.",
        mixed: "A는 이미 할인 중이었고 B는 남은 시간이 1초 부족합니다.",
      }[name] || "조건을 만족하는 첫 상품의 총액은 10만 원입니다.")
    : "조건을 만족하는 상품이 없습니다. 알림을 보내지 않는 것이 맞습니다.";
  const labels = {
    html: "가격 HTML",
    native: "기본 가격 필드",
    remember: "등록 가격과 비교",
    end: "가격 + 마감",
    fresh: "가격 + 신규 전환",
    tag: "두 정보 · HTML",
    api: "두 정보 · API",
    second: "두 정보 · 카트 2회까지",
    sweep: "가격 HTML · 카트 3회까지",
  };
  const rows = $("bouquet-rows");
  rows.replaceChildren();
  for (const [key, label] of Object.entries(labels)) {
    if (scope === "main" && !["html", "api", "second", "sweep"].includes(key))
      continue;
    if (scope === "one" && ["second", "sweep"].includes(key)) continue;
    const r = methods[key],
      hit = r.best || (!goal && !r.selected && !r.unknown);
    const outcome = r.unknown
      ? "판정 보류"
      : r.best
        ? letter(r.selected) + " 표시"
        : r.confirmed
          ? letter(r.selected) + " · 차순위"
          : r.selected
            ? "표시 기준 미달"
            : goal
              ? "기회 놓침"
              : "정상 무알림";
    const status = el("div");
    status.append(
      el("b", outcome, "state " + (hit ? "ok" : "bad")),
      el(
        "small",
        r.first !== null
          ? "등록 " + (r.first / 1000).toFixed(2) + "초 뒤"
          : {
              above: "한도 초과",
              existing: "기존 행사",
              short: "잔여 시간 부족",
              empty: "후보 없음",
            }[r.state] || "",
      ),
    );
    line(
      "bouquet-rows",
      key,
      label,
      "최우선 성공 " + summary[key].best + "/8",
      status,
      r.attempted.length
        ? "카트 " + r.attempted.map(letter).join(" → ")
        : "카트 없음",
      "목록 " + r.public + " · 카트 요청 " + r.private,
      key === "api",
    );
  }
}
for (const id of ["bouquet-case", "bouquet-scope"])
  $(id).onchange = bouquetResult;
bouquetResult();
function bouquetConfig() {
  const packing = $("bouquet-kit").value === "packing";
  $("bouquet-run").hidden = packing;
  $("packing-run").hidden = !packing;
  const value = (k) => $("bouquet-" + k).value.trim(),
    origin = value("origin"),
    number = (s, min = 1) =>
      /^(0|[1-9][0-9]{0,11})$/.test(s) && Number(s) >= min;
  const error = (msg) => {
    $("bouquet-preview").textContent = msg;
    $("bouquet-save").disabled = true;
    return null;
  };
  if (
    origin.length > 250 ||
    !/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(
      origin,
    )
  )
    return error(
      "https://shop.example처럼 소문자로 매장 주소만 입력하세요. 경로와 끝의 /는 제외합니다.",
    );
  if (!number(value("shipping"), 0))
    return error(
      "배송비는 0 이상의 정수로 적으세요. 금액과 상품 번호는 12자리까지입니다.",
    );
  if (!number(value("lead"), 6) || Number(value("lead")) > 86400)
    return error("최소 시간은 6~86,400초 사이의 정수로 적으세요.");
  const lead = Number(value("lead")),
    shipping = Number(value("shipping")),
    lines = value("watch").split("\n"),
    watch = [],
    ids = new Set(),
    codes = new Set();
  if (packing && lines.length > 10)
    return error("Packing에서는 10개까지 등록할 수 있습니다.");
  if (!value("watch") || lines.length > 100)
    return error("후보는 1~100개까지 넣을 수 있습니다.");
  for (const [i, line] of lines.entries()) {
    const [id, sku, limit, ...extra] = line.split(",").map((x) => x.trim());
    const at = i + 1 + "번째 줄을 확인하세요. ";
    if (extra.length || !number(id) || !number(limit))
      return error(
        at +
          "상품 번호와 한도는 1 이상의 정수로 적으세요. 예시 10,LEAD-A,100000",
      );
    if (!sku || sku === "0" || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$/.test(sku))
      return error(
        at +
          "SKU는 영숫자로 시작하고 영숫자, 밑줄, 하이픈만 48자까지 가능합니다. 0은 제외합니다.",
      );
    if (ids.has(id) || codes.has(sku.toLowerCase()))
      return error(at + "상품 번호나 SKU가 중복됩니다.");
    ids.add(id);
    codes.add(sku.toLowerCase());
    watch.push([Number(id), sku, Number(limit)]);
  }
  const now = Math.floor(Date.now() / 1000),
    offsets = {
      one: [300],
      two: [300, 900],
      day: Array.from({ length: 24 }, (_, i) => (i + 1) * 3600),
    }[value("times")],
    times = offsets.map((t) => t + now),
    // Leave time to open the final cart even when the user wants a day's notice.
    remaining = Math.max(900, lead + 60),
    until = times.at(-1) + remaining;
  $("bouquet-preview").textContent =
    "후보 " +
    watch.length +
    "개 · 목록 최대 " +
    times.length +
    "회 · 첫 카트 확인 후 종료. 마지막 예정 시각에서 " +
    fmt(remaining) +
    "초 뒤 만료됩니다. " +
    (origin === "https://shop.example"
      ? "예시 주소입니다. 실행 전 시험 매장 주소로 바꿔 다시 받으세요."
      : "첫 확인 전에 등록하세요.");
  $("bouquet-save").disabled = false;
  return { origin, watch, shipping, times, until, lead };
}
const bouquetInputs = document.querySelectorAll(
  "#bouquet-setup input,#bouquet-setup textarea,#bouquet-setup select",
);
for (const input of bouquetInputs)
  input.oninput = input.onchange = bouquetConfig;
$("bouquet-clear").onclick = () => {
  for (const field of bouquetInputs)
    if (field.tagName !== "SELECT") field.value = "";
  bouquetConfig();
};
$("bouquet-save").onclick = () => {
  const config = bouquetConfig();
  if (!config) return;
  const link = el("a");
  link.download = "bouquet-watch.json";
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(config) + "\n"], { type: "application/json" }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 8000);
};
bouquetConfig();

$("download-packing").onclick = () =>
  downloadKit("OfferWatch-Packing.zip", evidence.packing.zip);
$("packing-build").onclick = () => {
  const details = $("bouquet-setup");
  details.open = true;
  $("bouquet-kit").value = "packing";
  bouquetConfig();
  details.scrollIntoView();
  $("bouquet-origin").focus({ preventScroll: true });
};
function showPacking() {
  const name = $("packing-case").value,
    scope = $("packing-scope").value,
    metric = $("packing-metric").value;
  const { spec, cases, summary } = evidence.packing,
    group = cases[name],
    mask = spec[name][0],
    letter = (i) => "ABC"[i - 10];
  const denom = Object.values(cases).filter((r) => r.goal).length;
  const order = name === "reverse" ? [12, 11, 10] : [10, 11, 12];
  $("packing-items").replaceChildren(
    ...order.map((i) => {
      const j = i - 10,
        k = mask[j],
        before = group.prior[j],
        fee = group.current[j],
        total =
          (k === "-"
            ? [111000, 111000, 102000][j]
            : k === "L"
              ? 95300
              : 97500) +
          2500 +
          fee;
      const block = el("div", null, i === group.goal ? "chosen" : "");
      block.append(
        el(
          "b",
          letter(i) +
            " · " +
            (k === "O" ? "기존 할인" : k === "-" ? "정상가" : "새 할인"),
        ),
        el(
          "small",
          "포장비 " +
            (before === fee ? "" : fmt(before) + " → ") +
            fmt(fee) +
            "원",
        ),
        el("strong", fmt(total) + "원"),
      );
      return block;
    }),
  );
  $("packing-note").textContent =
    (group.goal
      ? "최우선은 " + letter(group.goal) + "입니다. "
      : "알림을 보내지 않아야 합니다. ") +
    ({
      late: "B를 담은 뒤 A가 한도에 들어왔습니다. B의 총액만 확인하면 이 변화를 놓칩니다.",
      waive:
        "목록에서 제외한 A가 배송지 입력 전에 다시 한도 안으로 들어왔습니다.",
      raise:
        "배송지 입력 전에 A의 포장비가 생겼습니다. 담을 상품을 바꾸면 카트 하나로 충분합니다.",
      other: "C만 비싸졌습니다. A는 여전히 가장 선호하는 상품입니다.",
      low: "A는 포장비를 더해도 딱 10만 원입니다. 포장비가 붙는다는 이유로 건너뛰면 안 됩니다.",
      prior: "A는 이미 할인 중이었고 B는 한도를 넘습니다.",
      reverse:
        "선호 순서가 C, B, A입니다. C는 포장비 1원 때문에 한도를 넘습니다.",
    }[name] ||
      "왼쪽부터 사용자가 원하는 순서입니다. 금액에는 배송비 2,500원이 들어 있습니다.");
  const labels = {
    html: "가격 HTML만",
    next: "신규 전환과 마감",
    label: "목록의 포장비 문구",
    list: "목록의 포장비 필드",
    twice: "순서대로 카트 2회까지",
    refresh: "목록 재조회 후 대조",
    guard: "목록 선택 후 순위 대조",
    cart: "담기 직전에 재선택",
    rescue: "순위 역전 때만 추가 카트",
  };
  $("packing-list").replaceChildren();
  for (const [m, title] of Object.entries(labels)) {
    if (scope === "main" && !["list", "twice", "cart", "rescue"].includes(m))
      continue;
    const r = group.methods[m],
      s = summary[m],
      stat = {
        best: "최우선 " + s.best + "/" + denom,
        lower: "차순위 " + s.lower + "건",
        http: "HTTP " + (s.public + s.private) + "회",
      }[metric];
    const state = r.unknown
      ? "판정 보류"
      : r.best
        ? letter(r.selected) + " 표시"
        : r.lower
          ? letter(r.selected) + " · 차순위"
          : !group.goal
            ? "정상 무알림"
            : r.state === "reranked"
              ? "순위 변경 · 보류"
              : r.state === "above"
                ? "한도 초과"
                : "기회 놓침";
    const middle = el("div");
    middle.append(
      el(
        "b",
        state,
        "state " +
          (r.unknown
            ? ""
            : r.best || (!group.goal && !r.selected)
              ? "ok"
              : "bad"),
      ),
      el(
        "small",
        r.first !== null
          ? "등록 " + (r.first / 1000).toFixed(2) + "초 뒤"
          : "화면 표시 없음",
      ),
    );
    const attempts = r.attempted
      .map((i) => (i === null ? "비움" : letter(i)))
      .join(" → ");
    line(
      "packing-list",
      m,
      title,
      stat,
      middle,
      attempts ? "카트 " + attempts : "카트 없음",
      "요청 " + (r.public + r.private) + "회",
      m === "cart",
    );
  }
  $("packing-guide").textContent =
    (metric === "http"
      ? "방법별 HTTP 합계는 13개 상황 전체입니다."
      : metric === "lower"
        ? "차순위는 금액이 맞아도 더 선호하는 상품을 건너뛴 표시입니다."
        : "최우선 횟수는 알릴 기회가 있던 " +
          denom +
          "개 상황을 합산했습니다.") +
    " 오른쪽은 선택한 상황의 카트와 전체 요청 수입니다. 두 카트 방식은 추가 동의가 필요합니다.";
}
for (const key of ["packing-scope", "packing-case", "packing-metric"])
  $(key).onchange = showPacking;
showPacking();

function packingTransfer() {
  const n = Number($("packing-use").value),
    metric = $("packing-unit").value,
    data = metric === "fixture"
      ? evidence.packing.transfer
      : evidence.packing.measured[metric],
    unit = metric === "http_bytes" ? "HTTP 전송량" : "응답 본문";
  const total = (method) => method.ordinary * (100 - n) + method.packing * n;
  const all = total(data.full),
    selective = total(data.selective),
    saved = all - selective;
  $("packing-count").textContent = n + "대 / 100대";
  const stats = $("packing-transfer");
  stats.replaceChildren();
  for (const [name, value] of [
    ["전체 공개", all],
    ["선택 제공", selective],
    ["절감량", saved],
  ]) {
    const entry = el("div");
    entry.append(el("small", name), el("strong", fmt(value) + " B"));
    stats.append(entry);
  }
  $("packing-method").textContent =
    metric === "fixture"
      ? "초기 추정에서는 서버 내부에서 추가 데이터를 켰습니다. 기기와 요청 정보를 주고받지 않았고 본문만 셌습니다."
      : metric === "http_bytes"
        ? "실행 ZIP과 임시 매장 사이에서 요청과 응답의 시작 줄, 헤더, 본문을 셌습니다. 암호화와 연결 비용, 외부 압축은 제외했습니다."
        : "실행 ZIP으로 실제 HTTPS 통신을 거친 응답 본문만 셌습니다. 요청 비용과 응답 헤더는 HTTP 전체 보기에서 확인하세요.";
  $("packing-savings").textContent =
    unit + "이 " +
    ((100 * saved) / all).toFixed(1) +
    "% 줄어듭니다. 기존 기기 " +
    (100 - n) +
    "대에서 불필요한 추가분 " +
    fmt((data.full.ordinary - data.selective.ordinary) * (100 - n)) +
    "바이트를 피합니다. 두 방식의 최우선 선택은 각각 " +
    fmt((100 - n) * data.previous + n * data.latest) +
    "건으로 같습니다. 실제 채택률이나 구매 건수는 알 수 없습니다.";
}
$("packing-unit").onchange = packingTransfer;
$("packing-use").oninput = packingTransfer;
packingTransfer();

$("packing-plugin").onchange = () => {
  $("packing-command").textContent =
    "python3 -I -B OfferWatch-Packing.zip begin watch --share-list --guest-cart" +
    ($("packing-plugin").value === "select" ? " --select" : "") +
    " < bouquet-watch.json";
};

function revealPacking() {
  if (["#packing-cost", "#packing-own"].includes(location.hash)) {
    $(location.hash.slice(1)).open = true;
  }
}
window.addEventListener("hashchange", revealPacking);
revealPacking();
