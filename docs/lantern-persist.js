"use strict";
const paths = ["ram", "sync", "manual", "repair", "audit"];
const labels = [
  "메모리 우선",
  "먼저 저장",
  "수동 확인",
  "세션 소실 때 확인",
  "복귀마다 확인",
];
const situations = [
  [
    "normal",
    "정상 수신",
    "모든 방식이 제때 알렸습니다.",
    "수신기가 켜진 동안 공개 변경 번호가 왔습니다.",
    "저장된 작업을 꺼내 현재 상품과 카트를 확인했습니다.",
  ],
  [
    "offline",
    "발행할 때 연결 끊김",
    "돌아왔을 때도 유효했습니다.",
    "구독한 뒤 단말 연결이 먼저 끊겼습니다.",
    "중계 서버가 보관한 메시지가 돌아온 수신기에 처음 전달됐습니다.",
  ],
  [
    "before",
    "수신 중 저장 전 종료",
    "확인을 못 받은 서버가 다시 보냈습니다.",
    "변경 번호를 받은 즉시 저장과 확인 전에 종료했습니다.",
    "같은 세션이 남아 있어 중계 서버가 같은 번호를 다시 보냈습니다.",
  ],
  [
    "returned",
    "수신 함수가 끝난 직후 종료",
    "확인만 보낸 수신기가 놓쳤습니다.",
    "메모리에만 넣은 수신기가 저장하기 전에 수신 확인을 보냈습니다.",
    "중계 서버는 이미 확인을 받아 재전송하지 않았습니다. 먼저 저장하거나 확인을 늦춘 수신기는 복구했습니다.",
  ],
  [
    "commit",
    "저장 직후 종료",
    "재전송돼도 한 번만 알렸습니다.",
    "먼저 저장한 수신기는 확인을 보내기 전에 꺼졌습니다.",
    "같은 변경 번호가 다시 왔습니다. 저장소에서 중복을 걸러냈습니다.",
  ],
  [
    "acked",
    "저장과 확인을 마친 뒤 종료",
    "저장해 둔 작업이 남았습니다.",
    "저장과 수신 확인을 마친 뒤 카트를 읽기 전에 종료했습니다.",
    "재전송이 없어도 저장된 변경 번호로 다시 확인했습니다.",
  ],
  [
    "reset_before",
    "저장 전 종료와 세션 소실",
    "다시 조회해야 알 수 있었습니다.",
    "저장하기 전 종료하고 기존 세션을 버렸습니다.",
    "이전 작업이 남지 않았습니다. 새 세션에서 현재가를 묻는 두 방식만 복구했습니다.",
  ],
  [
    "reset_returned",
    "수신 함수 종료와 세션 소실",
    "저장한 작업만 살아남았습니다.",
    "수신 함수가 끝난 뒤 별도 작업이 시작되기 전에 끄고 세션도 지웠습니다.",
    "수동 확인을 미뤄도 세션을 잃으면 재전송이 없습니다. 먼저 저장한 작업은 남았습니다.",
  ],
  [
    "source",
    "할인 변경 미발행",
    "아무 소식이 없었습니다.",
    "매장에 할인이 열렸지만 발행을 생략했습니다.",
    "기존 세션이 정상이어서 소실 때만 확인하면 놓칩니다. 복귀마다 확인하는 방식만 발견했습니다.",
  ],
  [
    "stale",
    "복귀 전 할인 종료",
    "지난 가격은 알리지 않았습니다.",
    "할인이 끝나 다시 302,700원이 된 뒤에 변경 번호가 왔습니다.",
    "현재 조건으로 확인해서 잘못된 알림을 막았습니다. 놓친 기회로 셉니다.",
  ],
  [
    "revoked",
    "사용자가 허가 철회",
    "조회 전에 멈췄습니다.",
    "오프라인인 동안 변경됐고, 재접속 전에 허가를 거두었습니다.",
    "변경 번호가 도착해도 저장을 거절합니다. 등록 후 매장을 더 읽지 않았습니다.",
  ],
  [
    "quiet",
    "변경 없는 복귀",
    "아무 변화도 없었습니다.",
    "기존 세션이 남아 있고 보낼 변경도 없었습니다.",
    "복귀마다 확인하는 방식은 매장 페이지를 한 번 더 읽었습니다.",
  ],
];
function integer(value, low = 0) {
  if (
    typeof value !== "string" ||
    !/^(0|[1-9][0-9]{0,6})$/.test(value) ||
    Number(value) < low ||
    Number(value) > 1000000
  )
    throw new Error("숫자 범위를 확인해 주세요.");
  return Number(value);
}
function outcome(i, path) {
  if (!Number.isInteger(i) || !situations[i] || !paths.includes(path))
    throw new Error("Unknown scenario");
  const key = situations[i][0];
  const stored =
    !["quiet", "revoked", "source", "reset_before"].includes(key) &&
    !(key === "reset_returned" && ["manual", "ram"].includes(path)) &&
    !(key === "returned" && path === "ram");
  const read =
    key !== "revoked" &&
    (stored ||
      path === "audit" ||
      (path === "repair" && key.startsWith("reset")));
  const opportunity = i < 10,
    hit = read && i < 9;
  return { hit, opportunity, http: 1 + (hit ? 4 : read ? 1 : 0) };
}
function audit(counts) {
  if (!Array.isArray(counts) || counts.length !== situations.length)
    throw new Error("Wrong count");
  const n = Array.from(counts, (v) => integer(v));
  return paths.map((path) =>
    n.reduce(
      (result, k, i) => {
        const r = outcome(i, path);
        result.hits += k * r.hit;
        result.http += k * r.http;
        result.total += k * r.opportunity;
        return result;
      },
      { hits: 0, http: 0, total: 0 },
    ),
  );
}
function traffic(readers, from) {
  const n = integer(readers, 1);
  if (!["1030", "53381"].includes(from)) throw new Error("Wrong connection");
  const current = 53267 + Number(from) * n,
    fresh = 53267 + 220 * n;
  return { current, fresh, ratio: current / fresh, device: Number(from) / 220 };
}
function burst(changes, devices) {
  const n = integer(changes, 1),
    k = integer(devices, 1);
  if (n > 512) throw new Error("Outside measured volume");
  const publisher = 83 + 109 * n,
    resume = 199 + 109 * n,
    latest = 343;
  const before = publisher + k * resume,
    after = publisher + k * latest;
  function threshold(target) {
    const delta = resume - target * latest;
    return delta <= 0 ? null : Math.ceil(((target - 1) * publisher) / delta);
  }
  return {
    publisher,
    resume,
    latest,
    before,
    after,
    device: resume / latest,
    multiple: before / after,
    ten: threshold(10),
    hundred: threshold(100),
  };
}
const sample = "updates,devices\n0,4\n1,4\n1,6\n2,10\n8,4";
function profile(csv) {
  if (typeof csv !== "string" || csv.length > 160000) throw new Error("Size");
  const lines = csv
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "")
    .split("\n");
  if (
    lines.shift() !== "updates,devices" ||
    lines.length < 1 ||
    lines.length > 10000
  )
    throw new Error("Rows");
  let before = 0,
    after = 0,
    quiet = 0,
    smaller = 0,
    devices = 0;
  for (const line of lines) {
    const cells = line.split(",");
    if (cells.length !== 2) throw new Error("Cells");
    const n = integer(cells[0]),
      k = integer(cells[1], 1);
    if (n > 512) throw new Error("Outside observed range");
    const publisher = 193 + 109 * n,
      history = 308 + 109 * n,
      latest = 452;
    before += publisher + k * history;
    after += publisher + k * latest;
    quiet += Number(n === 0);
    smaller += Number(latest < history);
    devices += k;
  }
  return { before, after, devices, quiet, smaller, rows: lines.length };
}
if (typeof module !== "undefined")
  module.exports = {
    paths,
    situations,
    integer,
    outcome,
    audit,
    traffic,
    burst,
    sample,
    profile,
  };
if (typeof document !== "undefined") {
  const el = (id) => document.getElementById(id);
  const write = (id, s) => {
    el(id).textContent = s;
  };
  const number = (n) => n.toLocaleString("ko-KR");
  function add(parent, tag, content = "", style = "") {
    const node = document.createElement(tag);
    node.className = style;
    node.textContent = content;
    parent.append(node);
    return node;
  }
  const fields = situations.map(([key, name], i) => {
    const option = add(el("case"), "option", name);
    option.value = key;
    const input = add(add(el("inputs"), "label", name), "input");
    input.id = "n" + i;
    input.inputMode = "numeric";
    input.maxLength = 7;
    input.addEventListener("input", report);
    return input;
  });
  function detail() {
    const i = el("case").selectedIndex;
    const [, , title, first, next] = situations[i];
    write("title", title);
    write("steps", "");
    write("detail", "");
    [first, next].forEach((text, k) => {
      const box = add(el("steps"), "div", "", "step");
      add(box, "span", String(k + 1), "num");
      add(box, "p", text);
    });
    let shown = 0;
    paths.forEach((p, j) => {
      const r = outcome(i, p);
      shown += Number(r.hit);
      const row = add(el("detail"), "tr");
      add(row, "td", labels[j]);
      add(
        row,
        "td",
        r.hit ? "표시" : r.opportunity ? "놓침" : "침묵",
        r.hit ? "good" : r.opportunity ? "bad" : "",
      );
      add(row, "td", r.http);
    });
    write(
      "detail-note",
      i < 10
        ? "5가지 중 " + shown + "가지가 기한 안에 표시했습니다."
        : "허가가 없거나 변경이 없으면 올바른 결과는 침묵입니다.",
    );
  }
  function report() {
    const values = fields.map((node) => node.value);
    const original = values.every((v) => v === "1");
    write("badge", original ? "실측 합계" : "입력 조건으로 계산");
    el("impact").hidden = true;
    el("error").hidden = true;
    let data;
    try {
      data = audit(values);
    } catch {
      write(
        "error",
        "모든 횟수에 0부터 100만까지의 정수를 입력하세요. 쉼표와 앞자리 0은 뺍니다.",
      );
      el("error").hidden = false;
      return;
    }
    write("totals", "");
    data.forEach((d, i) => {
      const row = add(el("totals"), "tr"),
        name = add(row, "td", labels[i]);
      const meter = add(add(name, "span", "", "bar"), "span", "", "fill");
      meter.style.width = (d.total ? (100 * d.hits) / d.total : 0) + "%";
      add(row, "td", number(d.hits) + " / " + number(d.total));
      add(row, "td", number(d.http));
    });
    const [ram, , , repair, auditAll] = data;
    const extra = auditAll.hits - ram.hits;
    write("gain", "+" + number(extra) + "건");
    write(
      "impact-note",
      "메모리 방식보다 HTTP 요청이 " +
        number(auditAll.http - ram.http) +
        "회 늘어납니다. 복귀 전에 끝나면 어느 방식도 알릴 수 없습니다.",
    );
    const gain = auditAll.hits - repair.hits,
      cost = auditAll.http - repair.http;
    write(
      "trade",
      "세션 소실 때만 확인하는 방식과 비교하면 " +
        number(gain) +
        "건을 더 표시하고 " +
        number(cost) +
        "회 더 조회합니다." +
        (gain
          ? " 추가 표시 한 건에 평균 " +
            (cost / gain).toLocaleString("ko-KR", {
              maximumFractionDigits: 1,
            }) +
            "회입니다."
          : ""),
    );
    el("impact").hidden = false;
  }
  function reset(value, quiet = value) {
    fields.forEach((n, i) => (n.value = String(i === 11 ? quiet : value)));
    report();
  }
  function expense() {
    el("expense").hidden = true;
    el("traffic-error").hidden = true;
    let r;
    try {
      r = traffic(el("readers").value, el("from").value);
    } catch {
      write(
        "traffic-error",
        "수신기 수는 1부터 100만까지의 정수로 입력하세요.",
      );
      el("traffic-error").hidden = false;
      return;
    }
    write("ratio", r.ratio.toFixed(2) + "배");
    write(
      "traffic-note",
      "전체 " +
        number(r.current) +
        "바이트에서 " +
        number(r.fresh) +
        "바이트로 줄어듭니다.",
    );
    write(
      "device",
      "수신기만 비교하면 " +
        r.device.toFixed(2) +
        "배입니다. 알림 성공률은 이 실험에서 측정하지 않았습니다.",
    );
    el("expense").hidden = false;
  }
  el("case").value = "returned";
  el("case").addEventListener("change", detail);
  detail();
  el("many").onclick = () => reset(1, 10000);
  el("reset").onclick = () => reset(1);
  el("none").onclick = () => {
    reset(0);
    el("edit").open = true;
    fields[0].focus();
  };
  reset(1);
  el("readers").oninput = expense;
  el("from").onchange = expense;
  expense();
  function limits() {
    el("limits").hidden = true;
    el("burst-error").hidden = true;
    write("multiple", "");
    let r;
    try {
      r = burst(el("changes").value, el("agents").value);
    } catch {
      write(
        "burst-error",
        "변경 횟수와 기기 수를 허용 범위 안의 정수로 입력하세요.",
      );
      el("burst-error").hidden = false;
      return;
    }
    write("multiple", r.multiple.toFixed(3) + "배");
    const count = (x) =>
      x === null ? "도달 불가" : "최소 " + number(x) + "대";
    write(
      "minimum",
      "판매자를 포함해 10배는 " +
        count(r.ten) +
        ", 100배는 " +
        count(r.hundred) +
        ".",
    );
    write(
      "burst-note",
      "이력 " +
        number(r.before) +
        "바이트 · 최신판 " +
        number(r.after) +
        "바이트. 기기만 비교하면 " +
        r.device.toFixed(2) +
        "배입니다. " +
        (r.before < r.after
          ? "이 경우 이력을 이어받는 쪽이 더 작습니다."
          : "최신판만 받으면 중간 변경을 건너뜁니다."),
    );
    el("limits").hidden = false;
  }
  el("changes").oninput = el("agents").oninput = limits;
  for (const [key, n, k] of [
    ["few", 1, 4],
    ["ten", 512, 10],
    ["hundred", 512, 255],
  ]) {
    el(key).onclick = () => {
      el("changes").value = String(n);
      el("agents").value = String(k);
      limits();
    };
  }
  limits();
  function local() {
    write("local-totals", "");
    write("local-outcome", "");
    el("local-report").hidden = true;
    el("local-error").hidden = true;
    if (!el("local").value) return;
    let r;
    try {
      r = profile(el("local").value);
    } catch {
      write(
        "local-error",
        "첫 줄과 모든 행의 두 정수, 범위와 행 수를 확인하세요. 잘못된 행이 있어 계산을 멈췄습니다.",
      );
      el("local-error").hidden = false;
      return;
    }
    const diff = r.before - r.after;
    write(
      "local-totals",
      diff === 0
        ? "합산 통신량이 같습니다."
        : (diff > 0 ? "최신판만 다시 받으면 " : "세션을 이어받으면 ") +
            number(Math.abs(diff)) +
            "바이트가 더 적습니다.",
    );
    write(
      "local-outcome",
      number(r.rows) +
        "개 기간 중 변경이 없던 기간은 " +
        number(r.quiet) +
        "개, 최신판이 더 작던 기간은 " +
        number(r.smaller) +
        "개입니다. 판매자와 복귀 기기 누적 " +
        number(r.devices) +
        "대의 합계는 이력 " +
        number(r.before) +
        "바이트, 최신판 " +
        number(r.after) +
        "바이트입니다.",
    );
    el("local-report").hidden = false;
  }
  el("local").oninput = local;
  el("clear").onclick = () => {
    el("local").value = "";
    local();
    el("local").focus();
  };
  el("sample").onclick = () => {
    el("local").value = sample;
    local();
  };
  el("sample").onclick();
}
