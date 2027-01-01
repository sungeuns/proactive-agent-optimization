"use strict";
const $ = (key) => document.getElementById(key),
  count = (n) => n.toLocaleString("ko-KR"),
  secs = (x) => (x / 1000).toFixed(2);
function elem(tag, txt, cls) {
  const e = document.createElement(tag);
  if (txt !== undefined) e.textContent = txt;
  if (cls) e.className = cls;
  return e;
}
const names = {
  notice: "변경만 전달",
  amount: "합계도 전달",
  page7: "7초마다 페이지",
  page30: "30초마다 페이지",
  visit7: "7초마다 카트",
  visit30: "30초마다 카트",
  echo: "누락 + 30초 재전달",
  lost: "종료 신호 누락",
  retry30: "누락 + 30초 확인",
  retry60: "누락 + 60초 확인",
  late: "합계 12초 지연",
  extra: "변경만 · 최대 6회",
};
const groups = {
  basic: ["notice", "amount", "page7", "page30", "visit7", "visit30"],
  miss: ["amount", "lost", "retry30", "retry60", "echo"],
  delay: ["amount", "late", "page7", "page30"],
  room: ["notice", "amount", "extra"],
  all: Object.keys(names),
};
let long = 0;
function render() {
  const key = $("scenario").value,
    s = records.stores[long],
    needed = Number($("margin").value) * 1000,
    list = $("timelines");
  shifts();
  $("schedule").textContent =
    "예정 구간　" +
    [
      "17~25초, 72~81초",
      "17~51초, 80~114초",
      "17~25초, 44~53초",
      "17~51초, 80~114초",
    ][long] +
    (long >= 2
      ? "　·　판매자가 30초마다 최신 합계를 다시 전하는 방식도 시험했습니다."
      : "");
  const ok = (d) => Array.isArray(d) && d[1] >= needed;
  $("score").replaceChildren();
  list.replaceChildren();
  const focus = {
      basic: "amount",
      miss: long >= 2 ? "echo" : "retry30",
      delay: "late",
      room: "extra",
      all: "amount",
    }[key],
    chosen = s.agents[focus];
  for (const [title, value] of [
    [names[focus], "시간 충족 " + chosen.display.filter(ok).length + "/2"],
    ["첫째 마감까지", chosen.display[0]],
    ["둘째 마감까지", chosen.display[1]],
  ]) {
    const box = elem("div");
    box.append(
      elem("small", title),
      elem(
        "strong",
        Array.isArray(value)
          ? secs(value[1]) + "초"
          : value === "?"
            ? "판정 보류"
            : (value ?? "미표시"),
      ),
    );
    $("score").append(box);
  }
  for (const id of groups[key]) {
    if (!s.agents[id]) continue;
    const r = s.agents[id],
      row = elem("div", undefined, "method"),
      method = elem("div"),
      track = elem("div", undefined, "track"),
      out = elem("div");
    row.dataset.id = id;
    method.append(
      elem("b", names[id]),
      elem(
        "small",
        "카트 " +
          r.carts +
          "회" +
          (r.pages
            ? " · 페이지 " + r.pages + "회"
            : r.events
              ? " · 신호 " + r.events + "건"
              : ""),
      ),
    );
    const point = (pos, cls, label, width = 0) => {
      const dot = elem("i", undefined, cls);
      dot.title = label;
      dot.style.left = pos / 1200 + "%";
      if (width) dot.style.width = width / 1200 + "%";
      track.append(dot);
    };
    s.periods.forEach(([a, b], i) =>
      point(
        a,
        "window",
        i + 1 + "번째 면제 " + secs(a) + "~" + secs(b) + "초",
        b - a,
      ),
    );
    r.checks.forEach((ms) => point(ms, "cart", secs(ms) + "초에 확인 시작"));
    const text = r.display
      .map((d, i) => {
        if (!Array.isArray(d)) return d === "?" ? "보류" : "—";
        point(
          s.periods[i][0] + d[0],
          "pin" + (ok(d) ? "" : " little"),
          "남은 시간 " + secs(d[1]) + "초",
        );
        return secs(d[1]) + "초";
      })
      .join(" · ");
    track.setAttribute("aria-hidden", "true");
    out.append(
      elem("b", r.display.filter(ok).length + " / 2"),
      elem("small", text),
    );
    row.append(method, track, out);
    list.append(row);
  }
  $("explain").textContent = {
    basic:
      "8초에 포장비가 올라 두 합계 모두 10만 원을 넘습니다. 합계를 받은 기기는 이때 카트를 아껴서 다음 할인에 씁니다.",
    miss:
      "첫 면제의 종료 신호 하나를 빼고, 마지막으로 확인한 금액이 한도 안일 때만 정해진 시각에 카트를 다시 확인했습니다. " +
      (long % 2
        ? "30초에는 첫 면제가 계속돼 한 번을 더 씁니다."
        : "30초에는 이미 첫 면제가 끝났습니다."),
    delay:
      "모든 변경 신호를 12초 늦췄습니다. 판매자 합계는 후보를 고르는 데만 사용하고, 그 시점의 개인 카트로 한도를 다시 확인합니다.",
    room: "변경 신호에 합계가 없어도 다섯 번째 카트를 쓸 수 있으면 두 번째 기회에 다시 확인합니다. 개인 승인 상한은 미리 정했습니다.",
    all: "종료 신호 누락과 지연은 별도 조건입니다. 12초 지연의 긴 행사에서는 마지막 복구 신호가 관측 종료 뒤에 도착합니다.",
  }[key];
}
const buttons = ["short", "long", "early", "repeat"];
for (const [idx, id] of buttons.entries()) {
  $(id).onclick = () => {
    long = idx;
    buttons.forEach((b, i) =>
      $(b).setAttribute("aria-pressed", String(i === idx)),
    );
    if (idx >= 2) $("scenario").value = "miss";
    render();
  };
}
function shifts() {
  const period = Number($("cycle").value),
    latency = Number($("latency").value),
    table = $("shifts");
  table.replaceChildren();
  for (const [si, method, p, l, win, carts, msgs] of records.offsets) {
    if (long !== si || p !== period || l !== latency) continue;
    const row = elem("div", undefined, "line"),
      bar = elem("div", undefined, "bar"),
      fill = elem("i"),
      v = elem("div");
    fill.style.width = (100 * win) / period + "%";
    bar.append(fill);
    v.append(
      elem("b", win + " / " + period + "곳"),
      elem(
        "small",
        "평균 카트 " +
          (carts / p).toFixed(1) +
          "회" +
          (msgs ? " · 신호 +" + (msgs / p).toFixed(1) : ""),
      ),
    );
    row.append(
      elem("b", method === "echo" ? "최신 합계 재전달" : "개인 카트 직접 확인"),
      bar,
      v,
    );
    table.append(row);
  }
}
$("cycle").onchange = shifts;
$("latency").onchange = shifts;
$("scenario").onchange = render;
$("margin").onchange = render;
const faults = {
  clean: "10분 지연",
  instant: "바로 전달",
  day: "하루 지연",
  three_days: "3일 지연",
  loss10: "약 10% 유실",
  loss50: "약 50% 유실",
  loss90: "약 90% 유실",
  week: "첫 주 소식 누락",
  jitter: "약 20%만 이틀 지연",
};
function choose() {
  const panel = records.history[$("fuel").value],
    old = $("fault").value;
  $("fault").replaceChildren();
  for (const [key, title] of Object.entries(faults))
    if (panel[key]) $("fault").add(new Option(title, key));
  $("fault").value = panel[old] ? old : "clean";
  historyRows();
}
function historyRows() {
  const row = records.history[$("fuel").value][$("fault").value],
    bars = $("bars");
  $("counts").textContent =
    "감시 " +
    count(row.n) +
    "건 중 두 기회가 있었던 " +
    count(row.both) +
    "건이 기준입니다. 기한 내 도착 가능한 신호는 " +
    count(row.incoming) +
    "건입니다.";
  bars.replaceChildren();
  const best = Math.max(...Object.values(row.methods).map((v) => v[0]));
  for (const [key, label] of Object.entries({
    weekly: "주 1회",
    fixed: row.hours + "시간마다",
    material: "가격·가용성 변경",
    total: "받은 합계 대조",
    refresh: "매번 최신 합계 조회",
    adaptive: "오래된 신호만 재조회",
  })) {
    const [wins, carts, reads] = row.methods[key],
      line = elem("div", undefined, "line" + (wins === best ? " best" : "")),
      bar = elem("div", undefined, "bar"),
      i = elem("i"),
      end = elem("div");
    line.dataset.method = key;
    i.style.width = (100 * wins) / row.both + "%";
    bar.append(i);
    end.append(
      elem("b", count(wins) + "건"),
      elem(
        "small",
        "카트 " + count(carts) + (reads ? " · 조회 " + count(reads) : ""),
      ),
    );
    line.append(elem("b", label), bar, end);
    bars.append(line);
  }
}
$("fuel").onchange = choose;
$("fault").onchange = historyRows;
for (const [id, file] of [
  ["agent", "OfferWatch-Bell.zip"],
  ["receiptKit", "OfferWatch-Ack.zip"],
  ["store", "OfferWatch-Counter.zip"],
]) {
  $(id).onclick = () => {
    const blob = new Blob(
      [Uint8Array.from(atob(records[file]), (c) => c.charCodeAt(0))],
      { type: "application/zip" },
    );
    const a = elem("a");
    a.href = URL.createObjectURL(blob);
    a.download = file;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  };
}
render();
choose();

function recovery() {
  const interval = $("interval").value,
    data = records.recovery[$("loss").value],
    group = data.arms,
    more = group["repeat" + interval],
    gain = more.both - group.none.both;
  $("pay").replaceChildren();
  $("money").replaceChildren();
  for (const [title, value] of [
    ["두 구간 확인 순증", count(gain) + "건"],
    ["추가 전송", count(more.sent) + "건"],
    [
      "순증 1건당 전송",
      gain > 0
        ? "약 " + count(Math.round(more.sent / gain)) + "건"
        : "순증 없음",
    ],
  ]) {
    const box = elem("div");
    box.append(elem("small", title), elem("strong", value));
    $("pay").append(box);
  }
  for (const [type, label] of [
    ["none", "추가 복구 없음"],
    ["direct", "한도 안일 때 카트"],
    ["repeat", "48시간 기한 재전달"],
    ["short", "12시간 기한 재전달"],
  ]) {
    const v = group[type === "none" ? type : type + interval],
      row = elem("div", undefined, "line"),
      bar = elem("div", undefined, "bar"),
      fill = elem("i"),
      last = elem("div");
    row.dataset.recovery = type;
    fill.style.width = (100 * v.both) / data.counts.both + "%";
    bar.append(fill);
    last.append(
      elem("b", v.both + " / " + data.counts.both + "건"),
      elem("small", "카트 " + count(v.carts) + " · 전송 +" + count(v.sent)),
    );
    row.append(elem("b", label), bar, last);
    $("money").append(row);
  }
}
$("loss").onchange = recovery;
$("interval").onchange = recovery;
recovery();
const ackNames = {
  once: "한 번만 전송",
  blind: "매번 세 번",
  clean: "저장 확인",
  once_loss: "한 번만 전송",
  blind_loss: "매번 세 번",
  retry: "저장 확인 + 합계",
  notice: "저장 확인 + 변경만",
  reply: "회신 한 번 유실",
  stalled: "저장 뒤 멈춤",
  resume: "3초 뒤 다시 읽기",
  two: "두 번씩 누락",
  outage: "종료 공지 전부 누락",
};
const ackGroups = {
  ok: ["once", "blind", "clean"],
  loss: ["once_loss", "blind_loss", "notice", "retry"],
  reply: ["clean", "reply", "blind"],
  pause: ["clean", "stalled", "resume"],
  more: ["retry", "two", "outage"],
};
function volume(container, name, key, left, w, top, right, note, active) {
  const row = elem("div", undefined, active ? "line best" : "line"),
    a = elem("div"),
    bar = elem("div", undefined, "bar"),
    b = elem("div"),
    mark = elem("i");
  row.dataset.volume = key;
  a.append(elem("b", name), elem("small", left));
  mark.style.width = (100 * w) / top + "%";
  bar.append(mark);
  b.append(elem("b", right), elem("small", note));
  row.append(a, bar, b);
  $(container).append(row);
}
function handoffs() {
  const data = records.receipts[Number($("ackTime").value)],
    fault = $("ackFault").value,
    keys = ackGroups[fault],
    bytes = $("ackUnit").value === "bytes",
    size = (r) => (bytes ? r.bytes : r.sent + r.replies),
    unit = bytes ? " B" : "건",
    max = Math.max(...keys.map((k) => size(data[k]))),
    focus = {
      ok: "clean",
      loss: "retry",
      reply: "reply",
      pause: "resume",
      more: "two",
    }[fault],
    chosen = data[focus];
  $("ackScore").replaceChildren();
  for (const [label, val] of [
    [ackNames[focus], "표시 " + chosen.hits + " / 2"],
    [
      "마감 5초 전까지",
      chosen.display.filter((v) => Array.isArray(v) && v[1] >= 5000).length +
        " / 2",
    ],
    ["공지 + 회신", count(size(chosen)) + unit],
  ]) {
    const box = elem("div");
    box.append(elem("small", label), elem("strong", val));
    $("ackScore").append(box);
  }
  $("ackRows").replaceChildren();
  for (const k of keys) {
    const r = data[k],
      rest = r.display
        .map((v) =>
          Array.isArray(v) ? secs(v[1]) + "초" : v === "?" ? "보류" : "미표시",
        )
        .join(" · ");
    volume(
      "ackRows",
      ackNames[k],
      k,
      "공지 " + r.sent + " · 회신 " + r.replies + " · 카트 " + r.carts,
      size(r),
      max,
      count(size(r)) + unit + "　" + r.hits + " / 2",
      rest,
      k === focus,
    );
  }
  $("ackHint").textContent =
    "오른쪽은 전송량, 마감 전 표시 횟수와 각 마감까지 남은 시간입니다. " +
    {
      ok: "유실이 없으면 한 번씩만 보내도 충분했습니다.",
      loss: "첫 면제의 시작과 종료 공지를 한 번씩 빼고 보냈습니다. 변경 사실만 받으면 8초에 오른 요금도 다시 확인해서 두 번째 면제 전에 예산이 소진됩니다.",
      reply:
        "첫 면제를 저장한 뒤 회신만 한 번 버렸습니다. 같은 판을 다시 받아도 추가 카트나 중복 알림은 없었습니다.",
      pause:
        "첫 면제 종료를 저장한 직후 기기에서 읽는 단계를 생략했습니다. 회신을 모두 받고도 두 번째 할인을 놓쳤습니다. 같은 수신함을 3초 뒤 다시 읽으면 다음 할인을 찾았습니다.",
      more: "첫 면제의 시작과 종료 때 한 번씩 또는 두 번씩 누락시켰습니다. 마지막 행은 종료 공지만 세 번 모두 버린 경우입니다.",
    }[fault];
}
function ledger() {
  const key = $("linkFault").value,
    every = $("linkPeriod").value,
    data = records.cost[key],
    items = [
      ["none", "처음 한 번"],
      ["blind" + every, "매번 재전송"],
    ];
  if (every === "30m") items.push(["cap30m", "추가 최대 6회"]);
  items.push(["ack" + every, "저장 확인"]);
  if (key === "clean" && every === "6")
    items.push(
      ["half6", "회신 절반 유실"],
      ["slow6", "회신 12시간 지연"],
      ["blackhole6", "회신 전부 유실"],
    );
  if (key === "loss50" && every === "6")
    items.push(["half6", "양방향 절반 유실"]);
  const max = Math.max(...items.map(([k]) => data[k][0]));
  $("linkRows").replaceChildren();
  for (const [k, title] of items) {
    const [all, wins, replies] = data[k];
    volume(
      "linkRows",
      title,
      k,
      "회신 " + count(replies) + "건 포함",
      all,
      max,
      count(all) + "건",
      count(wins) + " / 996건 확인",
      k === "ack" + every,
    );
  }
  const [all, win] = data["ack" + every],
    [blind, other] = data["blind" + every];
  $("linkHint").textContent =
    "매번 재전송한 총량은 저장 확인의 " +
    (blind / all).toFixed(2) +
    "배입니다. " +
    (win === other ? "두 방식의 성공 건수는 같습니다. " : "") +
    (every === "30m"
      ? "추가 6회 제한과 비교하면 메시지 총량은 " +
        (data.cap30m[0] / all).toFixed(2) +
        " 대 1이고, 저장 확인으로 " +
        count(win - data.cap30m[1]) +
        "건 더 확인했습니다. "
      : "") +
    (key === "clean"
      ? "공지가 모두 도착하면 처음 한 번만 보내도 충분했습니다. "
      : "") +
    "메시지 수와 실제 요금은 다를 수 있습니다.";
}
for (const key of ["ackUnit", "ackTime", "ackFault"])
  $(key).onchange = handoffs;
for (const key of ["linkPeriod", "linkFault"]) $(key).onchange = ledger;
handoffs();
ledger();

const scheduleNames = {
  none: "처음 한 번",
  clock1: "매시 정각 + 확인",
  clock6: "6시간 정시 + 확인",
  backoff: "간격 확대",
  backoff_ack: "간격 확대 + 확인",
  spread: "균등 분산",
  spread_ack: "균등 분산 + 확인",
  flat: "게시 후 30분 간격",
  flat_ack: "게시 후 30분 + 확인",
  grid30: "정시 30분 · 6회",
  grid30_ack: "정시 30분 · 6회 + 확인",
  ack30m: "정시 30분 + 확인",
  blind30m: "정시 30분",
  blind1: "매시 정각",
  blind6: "6시간 정시",
};
function plan() {
  const fault = $("planFault").value,
    rows = { ...records.schedules[fault] },
    need = Math.ceil((996 * parseInt($("target").value, 10)) / 100);
  if (records.cost[fault]) {
    for (const k of ["ack30m", "blind30m", "blind1", "blind6"])
      rows[k] = records.cost[fault][k];
  }
  const options = Object.keys(rows).sort(
    (a, b) => rows[a][0] - rows[b][0] || rows[b][1] - rows[a][1],
  );
  const max = rows[options.at(-1)][0],
    best = options.find((k) => rows[k][1] >= need);
  $("planRows").replaceChildren();
  for (const k of options) {
    const [n, win, replies] = rows[k];
    volume(
      "planRows",
      scheduleNames[k],
      k,
      "회신 " + count(replies) + "건 포함",
      n,
      max,
      count(n) + "건",
      win + " / 996건 확인",
      k === best,
    );
  }
  $("choice").replaceChildren();
  if (best) {
    const [n, w] = rows[best];
    for (const [label, value] of [
      ["최소 메시지 방식", scheduleNames[best]],
      ["두 구간 모두 확인", w + " / 996건"],
      ["공지와 회신 합계", count(n) + "건"],
    ]) {
      const entry = elem("div");
      entry.append(elem("small", label), elem("strong", value));
      $("choice").append(entry);
    }
  } else {
    $("choice").append(
      elem(
        "b",
        "목표를 채운 방식이 없습니다. 최고 기록은 " +
          Math.max(...options.map((k) => rows[k][1])) +
          " / 996건입니다.",
      ),
    );
  }
  $("planNote").textContent =
    options.length +
    "개 방식 중 " +
    options.filter((k) => rows[k][1] >= need).length +
    "개가 최소 " +
    need +
    "건을 확인했습니다. 회신을 포함한 전체 메시지 순으로 비교했습니다. 실제 화면 표시는 이 모형으로 판단할 수 없습니다.";
}
$("planFault").onchange = plan;
$("target").onchange = plan;
plan();
