"use strict";
const cases = {
  total: [
    "8가지 상황 합계",
    6,
    "예산을 정확히 비교하면 개인 에이전트 실행은 줄고 기한 내 표시 6건은 유지됩니다. 매장 요청 수도 같습니다.",
  ],
  direct: [
    "바로 할인",
    1,
    "처음 바뀐 가격이 바로 예산에 들어옵니다. 1원 차이로 예산을 넘는 30건도 같은 구간에 섞입니다.",
  ],
  same: [
    "두 번 그대로, 세 번째 할인",
    1,
    "같은 공지를 두 번 읽고 다음에 한도가 풀렸습니다. 변화가 생길 때까지 기다리는 것만으로도 한 번의 기회를 지킬 수 있습니다.",
  ],
  scope: [
    "대상 변경 뒤 할인",
    1,
    "고가 상품 하나만 빠져도 내용은 달라집니다. 이때 한 번뿐인 확인을 쓰면 뒤의 할인을 놓칩니다.",
  ],
  near: [
    "100원 초과 후 예산 도달",
    1,
    "297,800원은 예산보다 100원 높지만 천 원 단위로 보면 통과합니다. 개인 예산을 대조하면 297,700원이 될 때까지 기다릴 수 있습니다.",
  ],
  both: [
    "대상 변경과 100원 초과",
    1,
    "할인 대상이 달라지고 가격이 내려갔지만 아직 100원 차이입니다. 세 번째 관측에서 처음 예산에 들어옵니다.",
  ],
  none: [
    "할인 미달",
    0,
    "일부 상품에 할인이 늘어도 원하는 구성이 100원 비쌉니다. 정확한 예산을 먼저 확인하면 개인 작업은 없습니다.",
  ],
  revoke: [
    "할인 전 동의 철회",
    0,
    "예산에 들어오기 전에 사용자가 철회했습니다. 이후 해당 위임을 호출하거나 알리지 않았습니다.",
  ],
  repeat: [
    "같은 할인 두 번",
    1,
    "처음 한 번만 표시했습니다. 이후 같은 공지가 들어와도 사용한 위임은 다시 실행하지 않습니다.",
  ],
};
const policies = {
  all: "매번 확인",
  change: "첫 변경",
  band: "구간만 비교",
  local: "개인 예산 대조",
  exact: "정확한 금액 색인",
};
const fields = ["complete", "count", "first_ms", "krw", "match"];
const header = [
  "window",
  "eligible",
  "start_ms",
  "end_ms",
  "expected_krw",
  ...["old_", "new_"].flatMap((k) => fields.map((f) => k + f)),
].join(",");
const bad = [
  "duplicate",
  "forbidden",
  "mismatch",
  "early",
  "expired",
  "wrong_price",
];
const reasonNames = {
  missing: "표시 없음",
  duplicate: "중복",
  forbidden: "자격 없음",
  mismatch: "대상 등 불일치",
  early: "시작 전",
  expired: "만료",
  wrong_price: "금액 오류",
};
const zeros = (names) => Object.fromEntries(names.map((n) => [n, 0]));
function need(test) {
  if (!test) throw Error("invalid");
}
function int(raw, max = Number.MAX_SAFE_INTEGER) {
  need(/^(0|[1-9][0-9]{0,15})$/.test(raw) && Number(raw) <= max);
  return Number(raw);
}
function state([complete, count, first, amount, match], ok, begin, end, price) {
  const done = int(complete, 1),
    n = int(count, 1e6);
  if (n === 0) {
    need(first === "" && amount === "" && match === "");
    return [done, ok ? "missing" : "quiet"];
  }
  const at = int(first),
    won = int(amount),
    same = int(match, 1);
  return [
    done,
    n > 1
      ? "duplicate"
      : !ok
        ? "forbidden"
        : !same
          ? "mismatch"
          : at < begin
            ? "early"
            : at >= end
              ? "expired"
              : won !== price
                ? "wrong_price"
                : "valid",
  ];
}
function audit(text) {
  need(
    typeof text === "string" &&
      text.length <= 2097152 &&
      new TextEncoder().encode(text).length <= 2097152,
  );
  const rows = text
    .replace(/^\uFEFF/, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n$/, "");
  need(!/[\r"]/.test(rows));
  const lines = rows.split("\n");
  need(lines.shift() === header && lines.length > 0 && lines.length <= 200000);
  const pairs = zeros(["both", "lost", "gained", "neither"]),
    loss = zeros(["missing", ...bad.filter((k) => k !== "forbidden")]);
  const invalid = { old: zeros(bad), new: zeros(bad) },
    missing = { old: 0, new: 0 },
    seen = new Set();
  let unknown = 0,
    controls = 0,
    incomplete = 0;
  for (const line of lines) {
    const r = line.split(",");
    need(
      line.length <= 256 &&
        r.length === 15 &&
        /^w[0-9]{8}$/.test(r[0]) &&
        !seen.has(r[0]),
    );
    seen.add(r[0]);
    const ok = int(r[1], 1),
      start = int(r[2]),
      end = int(r[3]);
    need(start < end && (ok || r[4] === ""));
    const result = [5, 10].map((i) =>
      state(r.slice(i, i + 5), ok, start, end, ok ? int(r[4]) : null),
    );
    result.forEach(([done, label], i) => {
      const k = i ? "new" : "old";
      if (!done) missing[k]++;
      if (bad.includes(label)) invalid[k][label]++;
    });
    const [[a, old], [b, next]] = result;
    if (!ok) {
      controls++;
      if (!(a && b)) incomplete++;
    } else if (!a || !b) unknown++;
    else if (old === "valid" && next !== "valid") {
      pairs.lost++;
      loss[next]++;
    } else if (old === "valid") pairs.both++;
    else if (next === "valid") pairs.gained++;
    else pairs.neither++;
  }
  return {
    rows: seen.size,
    paired_eligible: seen.size - unknown - controls,
    incomplete_eligible: unknown,
    controls,
    incomplete_controls: incomplete,
    incomplete_by_arm: missing,
    old_valid: pairs.both + pairs.lost,
    new_valid: pairs.both + pairs.gained,
    paired: pairs,
    loss_reason: loss,
    observed_invalid: invalid,
  };
}
function setup(data) {
  const el = (id) => document.getElementById(id);
  const make = (tag, text) => {
    const n = document.createElement(tag);
    n.textContent = text;
    return n;
  };
  const num = (n) => n.toLocaleString("ko-KR");
  for (const [k, [label]] of Object.entries(cases))
    el("scenario").add(new Option(label, k));
  function show() {
    const k = el("scenario").value,
      fmt = el("fmt").value;
    const result = k === "total" ? data.totals : data.scores[k];
    const all = result[fmt + "_all"],
      local = result[fmt + "_local"];
    el("success").textContent = cases[k][1]
      ? local.shown + " / " + cases[k][1] + "건"
      : "해당 기회 없음";
    el("wakes").textContent = num(all.wakes) + " → " + num(local.wakes) + "회";
    el("http").textContent = all.http + " → " + local.http + "회";
    el("reason").textContent = cases[k][2];
    el("cost").textContent =
      "등록 후 공지와 카트를 처리한 시간은 매번 확인 " +
      num(all.return_ms) +
      "ms, 개인 예산 대조 " +
      num(local.return_ms) +
      "ms입니다. 실제 화면에 뜨기까지의 시간은 별도로 측정했습니다.";
    el("table").replaceChildren(
      ...Object.entries(policies).map(([id, label]) => {
        const a = result[fmt + "_" + id],
          row = make("div", "");
        row.className = "grid" + (id === "local" ? " active" : "");
        row.append(
          make("span", label),
          ...[a.visits, a.wakes, a.http, a.shown].map((n) =>
            make("span", num(n)),
          ),
        );
        return row;
      }),
    );
  }
  const clear = () => {
    el("pairs").hidden = true;
    el("err").hidden = true;
  };
  const reasons = (x) =>
    Object.entries(x)
      .filter(([, n]) => n)
      .map(([k, n]) => reasonNames[k] + " " + num(n) + "건")
      .join(", ") || "없음";
  function run() {
    clear();
    let x;
    try {
      x = audit(el("csv").value);
    } catch {
      el("err").hidden = false;
      el("err").textContent =
        "입력을 확인하세요. 헤더와 열 순서, 중복된 번호, 비운 칸, 2MiB 한도를 확인한 뒤 다시 비교하세요.";
      return;
    }
    const p = x.paired,
      m = el("segments"),
      cards = document.querySelector(".match");
    el("summary").textContent = x.paired_eligible
      ? "비교 가능 " +
        num(x.paired_eligible) +
        "건 중 정확한 표시 " +
        num(x.old_valid) +
        " → " +
        num(x.new_valid) +
        "건"
      : "양쪽 모두 관측한 유효 기회가 없습니다.";
    cards.replaceChildren();
    m.replaceChildren();
    for (const [k, name, color] of [
      ["both", "함께 성공", "#006958"],
      ["lost", "기존만 성공", "#b44224"],
      ["gained", "새 방식만 성공", "#335ac4"],
      ["neither", "함께 놓침", "#53616a"],
    ]) {
      const block = make("div", ""),
        b = make("strong", num(p[k]) + "건");
      b.style.color = color;
      block.append(make("span", name), b);
      cards.append(block);
      if (p[k]) {
        const bar = make("span", "");
        bar.style.backgroundColor = color;
        bar.style.flexGrow = String(p[k]);
        m.append(bar);
      }
    }
    const invalid = x.observed_invalid.new;
    el("advice").textContent = [
      x.old_valid
        ? "기존 성공 중 " + num(p.lost) + "건을 잃었습니다."
        : "기존 성공이 없어 손실률을 계산할 수 없습니다.",
      p.lost ? "손실 원인은 " + reasons(x.loss_reason) + "입니다." : "",
      invalid.forbidden || invalid.mismatch
        ? "알리면 안 되는 대상과 권한을 먼저 점검하세요."
        : "",
    ].join(" ");
    el("advice").className =
      p.lost || Object.values(invalid).some(Boolean) ? "alert" : "";
    el("diagnosis").textContent =
      "관측이 끊긴 기회 " +
      num(x.incomplete_eligible) +
      "건 · 대조 " +
      num(x.controls) +
      "건 중 불완전 " +
      num(x.incomplete_controls) +
      "건. 관측된 오표시(불완전 포함) — 기존 " +
      reasons(x.observed_invalid.old) +
      " / 새 방식 " +
      reasons(invalid) +
      ".";
    el("pairs").hidden = false;
  }
  function sample() {
    el("csv").value = data.sample;
    run();
  }
  el("scenario").onchange = el("fmt").onchange = show;
  el("csv").oninput = clear;
  el("clear").onclick = () => {
    el("csv").value = "";
    clear();
    el("csv").focus();
  };
  el("run").onclick = run;
  el("sample").onclick = sample;
  show();
  sample();
}
if (typeof module === "object") module.exports = { audit, cases, policies };
else setup(window.circleRecords);
