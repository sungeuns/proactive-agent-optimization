"use strict";
const $ = (id) => document.getElementById(id),
  num = (x) => x.toLocaleString("ko-KR");
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function item(term, value) {
  const line = node("div");
  line.append(node("dt", term), node("dd", value));
  return line;
}
function draw(id, rows, names) {
  $(id).replaceChildren();
  for (const [key, title] of Object.entries(names)) {
    const g = rows.filter((r) => r.arm === key),
      sum = (k) => g.reduce((a, r) => a + (r[k] ?? 0), 0);
    const card = node("article"),
      track = node("div", undefined, "track"),
      fill = node("span");
    const hits = sum("hits"),
      valid = sum("eligible");
    fill.style.width = (valid ? (100 * hits) / valid : 0) + "%";
    track.append(fill);
    const label = valid ? num(hits) + " / " + num(valid) : num(hits) + "건";
    card.append(
      node("h3", title),
      node("small", "제때 받은 적격 회신"),
      node("b", label),
      track,
    );
    const stats = node("dl");
    stats.append(
      item("신청", num(sum("requests"))),
      item("실행한 카트", num(sum("carts"))),
      item("100ms 최대 신청", num(Math.max(...g.map((x) => x.peak100)))),
      item(
        "화면 확인",
        g.filter((x) => x.display === "shown").length + " / " + g.length,
      ),
    );
    if (g[0].scene === "edit")
      stats.append(
        item("기존 · 신규 회신", sum("retained") + " · " + sum("new")),
      );
    card.append(stats);
    $(id).append(card);
  }
}
function base() {
  const k = $("scene").value,
    f = $("format").value,
    rows = data.base.filter(
      (x) => x.scene === k && (f === "all" || f === x.format),
    );
  const names =
    k === "edit"
      ? {
          pending: "대기 중인 요청 유지",
          drop: "이전 판 폐기",
          refresh: "변경 후 다시 선별",
        }
      : {
          unit: "상품가만 보고 신청",
          later: "예산 초과 예상 시 대기",
          floor: "보장한 최저액으로 생략",
        };
  draw("cards", rows, names);
  const hints = {
    rare: "배송료가 정확할 때 두 방식 모두 적격 회신을 지켰습니다. 초과 요청을 생략하면 신청 수는 100분의 1이 됐습니다.",
    medium:
      "신청은 10분의 1로 줄어도 한 작업자가 모든 적격 등록을 마감 전에 처리하지 못했습니다.",
    dense: "모두 예산 안이면 생략할 요청이 없습니다. 카트 처리량이 한계입니다.",
    burst:
      "시작을 나누지 않으면 100ms 안에 거의 모두 신청합니다. 대기 방식은 혼잡 시점을 뒤로 옮깁니다.",
    fee: "카트 합계는 99,001원이었습니다. 최종 검산이 없으면 잘못된 알림이 나갈 수 있습니다.",
    stale:
      "이전 공지를 그대로 보장으로 취급한 실패 사례입니다. 실제로는 99,000원인데 생략 방식은 대상 전부를 놓쳤습니다.",
    off: "카트 결과를 돌려주기 직전에 처리된 등록의 동의를 철회했습니다. 미처리 건의 동의는 확인할 수 없습니다.",
    edit: "오래된 첫 응답은 모두 버렸습니다. 다시 선별하면 새 기회를 얻는 대신 기존 대기자가 밀립니다.",
  };
  $("summary").textContent =
    "방식당 " + rows.length / 3 + "회 합계 · " + hints[k];
}
function offsets() {
  const second = $("experiment").value === "spread",
    prior = Number($("offset").value || 1);
  const values = second ? [0, 1, 100, 500, 951, 1000] : [0, 1, 100, 500];
  $("offset").replaceChildren(
    ...values.map((v) => new Option(num(v) + "원", String(v))),
  );
  $("offset").value = String(values.includes(prior) ? prior : 1);
  rank();
}
function rank() {
  const s = $("experiment").value === "spread",
    e = +$("offset").value;
  const rows = data.bands.filter((x) => x.error === e && x.seed >= 4 === s);
  draw(
    "ranking",
    rows,
    s
      ? { bands: "초과액별로 분산", stagger: "큰 초과액을 뒤로 분산" }
      : {
          spread: "고르게 분산",
          later: "초과하면 모두 대기",
          bands: "초과액별로 분산",
        },
  );
  $("cost").textContent = s
    ? e > 950
      ? "오차가 950원을 넘자 적격 등록도 뒤로 밀렸습니다. 한도에 가까운 등록을 먼저 찾기 어렵습니다."
      : "상품가의 1% 넘게 초과할 것으로 보이는 요청을 뒤쪽 392ms에 나눠 보냈습니다."
    : "예상 초과액이 1원, 2~3원, 4~7원처럼 커질 때마다 28ms씩 더 기다립니다. 같은 구간에 많이 몰리면 순간 부하가 커집니다.";
}
function download(name, blob) {
  const a = node("a");
  a.download = name;
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
let result = null,
  version = 0;
function calculate(error) {
  version++;
  result = null;
  $("save").disabled = true;
  $("answer").replaceChildren();
  $("err").textContent = "";
  try {
    if (error) throw error;
    result = OfferWatchFloor.audit($("csv").value);
    const n = result,
      report = node("dl");
    report.append(
      item("기존 신청 → 생략 후", num(n.requests) + " → " + num(n.remain)),
      item("실제 합계가 예산 이내", num(n.qualified)),
      item("잘못 생략한 기회", num(n.lost)),
      item("공지한 최저액 위반", num(n.violations)),
      item("합계 미상", num(n.unknown)),
      item("예상 초과로 대기 후보", num(n.delayed)),
    );
    const msg =
      n.status === "stop"
        ? "생략 중단 · 보장한 최저액보다 실제 합계가 더 낮습니다."
        : n.status === "incomplete"
          ? "판단 보류 · 미확인 합계가 있거나 적격 사례가 없습니다."
          : (n.hundred
              ? "100배 기준 충족"
              : n.ten
                ? "10배 기준 충족"
                : "10배 기준 미달") +
            " · 이 표의 신청 수 기준입니다. 실제 대기 시간과 표시 여부는 별도 측정하세요.";
    $("answer").append(
      report,
      node("p", msg, n.status === "observed" ? "note" : "note warning"),
    );
    $("save").disabled = false;
  } catch (e) {
    $("err").textContent = e.message;
  }
}
function fill(s) {
  $("csv").value = s;
  calculate();
}
$("scene").onchange = $("format").onchange = base;
$("experiment").onchange = offsets;
$("offset").onchange = rank;
$("jump").onclick = () => {
  $("shop").scrollIntoView();
  $("csv").focus({ preventScroll: true });
};
$("csv").oninput = () => calculate();
$("reset").onclick = () => fill(sample);
$("bad").onclick = () =>
  fill(sample.replace("20,99000,95000,4000", "20,99000,95000,4001"));
$("open").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  $("file").value = "";
  const v = ++version;
  try {
    if (file.size > 1e6) throw Error();
    const text = await file.text();
    if (v === version) fill(text);
  } catch {
    if (v === version) calculate(new Error("1MB 이내의 CSV를 확인하세요."));
  }
};
$("save").onclick = () => {
  if (result)
    download(
      "queue-summary.json",
      new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }),
    );
};
if ($("kit"))
  $("kit").onclick = () =>
    download(
      "OfferWatch-Queue.zip",
      new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
        type: "application/zip",
      }),
    );
base();
offsets();
fill(sample);
