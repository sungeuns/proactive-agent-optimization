"use strict";
const $ = (id) => document.getElementById(id);
const db = JSON.parse($("records").textContent),
  fmt = (v) => v.toLocaleString("ko-KR");
const names = {
  plain: "현재가 HTML",
  linked: "같은 정보 JSON-LD",
  fresh: "현재가 스트림",
  journal: "누락분 재전송",
  proof: "이력 포함 스트림",
  visible: "이력 포함 HTML",
  marked: "이력 포함 JSON-LD",
  visit: "중간에 직접 확인",
};
const scenarios = [
  "연결 유지",
  "순번으로 재접속",
  "중계 기록 소실",
  "새 구독으로 복귀",
  "계속 할인만 있음",
  "관심 밖에서 할인",
  "등록 후 동의 철회",
  "마감 직전 복귀",
  "최신판 중복 수신",
  "과거 판 뒤늦게 수신",
];
function add(parent, tag, txt = "", cls = "") {
  const x = document.createElement(tag);
  x.textContent = txt;
  x.className = cls;
  parent.append(x);
  return x;
}
for (const [k, title] of Object.entries(names)) {
  $("method").add(new Option(title, k));
  const row = add($("bars"), "div", "", "row"),
    [hit, den] = db.totals[k];
  add(row, "span", title);
  add(add(row, "div", "", "bar"), "i").style.width = (100 * hit) / den + "%";
  add(row, "b", hit + " / " + den);
}
db.cases.forEach((x, i) =>
  $("scenario").add(
    new Option(
      i + 1 + "회 · " + scenarios[i < 12 ? Math.floor(i / 3) : i - 8],
      i,
    ),
  ),
);
$("scenario").value = "9";
$("method").value = "journal";
function trace() {
  const c = db.cases[Number($("scenario").value)],
    k = $("method").value,
    box = $("trace");
  const [status, ms, requests, bytes] = c.scores[k],
    stream = c.events[k];
  box.replaceChildren();
  const steps = add(box, "div", "", "steps");
  const extra = stream?.includes("2") || (k === "visit" && !c.revoked);
  const witness = ["visible", "marked", "proof"].includes(k);
  for (const [title, text] of [
    ["등록 시점", "할인 중"],
    ["중간 가격", c.revoked ? "철회" : extra ? "판 수신" : "미수신"],
    ["복귀 시점", c.revoked ? "중단" : witness ? "이력 포함" : "현재가"],
  ]) {
    const el = add(
      steps,
      "div",
      "",
      ["이력 포함", "판 수신"].includes(text) ? "changed" : "",
    );
    add(el, "small", title);
    add(el, "b", text);
  }
  const yes = status === "hit",
    r = add(box, "div", "", "result" + (yes ? "" : " note"));
  add(
    r,
    "strong",
    yes ? c.goal + " · 배송 포함 " + fmt(c.total) + "원" : "표시 보류",
  );
  add(
    r,
    "div",
    yes
      ? "마감 전에 같은 화면을 " +
          (ms / 1000).toFixed(3) +
          "초 이상 확인했습니다."
      : c.revoked
        ? "등록 뒤 동의를 철회해 더 읽지 않았습니다."
        : !c.goal
          ? "관심 상품에 새로 알려 줄 할인이 없습니다."
          : c.left < 1400
            ? "남은 시간이 1.4초보다 짧습니다."
            : "정상가 복귀를 확인하지 못해 " +
              c.goal +
              "의 새 할인을 놓쳤습니다.",
  );
  add(
    box,
    "p",
    "공개 요청 " +
      requests +
      "건 · 본문 " +
      fmt(bytes) +
      "바이트 · 판단 때 " +
      (c.left / 1000).toFixed(3) +
      "초 남음",
    "fine",
  );
  const note = stream
    ? (c.revoked
        ? "첫 판 수신 후 구독 해제"
        : c.newSource
          ? "새 구독이라 서버에 마지막 수신 번호가 가지 않았습니다."
          : c.resume
            ? "마지막 수신 번호 1을 서버에 보냈습니다."
            : "처음 연결을 유지했습니다.") +
      " 가격판 수신 순서 " +
      stream.join(" → ")
    : k === "visit"
      ? c.revoked
        ? "중간 확인을 취소했습니다."
        : "중간 확인을 정확히 정상가 시점에 맞춘 대조입니다."
      : c.revoked
        ? "복귀 요청 없음"
        : c.codes[k] === 304
          ? "304 응답을 받아 저장해 둔 처음 문서를 썼습니다."
          : "200 응답으로 바뀐 문서를 받았습니다.";
  add(box, "p", note);
}
for (const name of ["scenario", "method"])
  $(name).addEventListener("change", trace);
trace();
const reasons = {
  quote: "장바구니 검산 후보입니다.",
  revoked: "검토 동의가 없습니다.",
  missing: "마지막 판에 같은 지점의 상품이 없습니다.",
  unknown: "등록 이후 이 지점의 정상가 기록이 없거나 중간에 누락됐습니다.",
  regular: "현재 정상가입니다.",
  unchanged: "관측한 정상가보다 싸지 않습니다.",
  over: "내 단가 상한을 넘었습니다.",
  old: "등록이나 마지막 알림 뒤에 새 판이 없습니다.",
};
let published = "";
function review() {
  const v = (k) => $(k).value;
  $("toggle").textContent =
    v("store") === "SEOUL" ? "부산 지점 보기" : "서울 지점 보기";
  let status = "error",
    message = "입력 형식과 가격판 순서를 확인하세요.";
  published = "";
  try {
    const data = branches.publish(v("csv"));
    published = JSON.stringify(data);
    status = branches.review(
      data,
      v("store"),
      v("sku"),
      branches.natural(v("after")),
      branches.natural(v("limit")),
      $("consent").checked,
    );
    message = reasons[status];
  } catch {}
  $("decision").className = "result" + (status === "quote" ? "" : " note");
  $("decision").dataset.state = status;
  $("decision").textContent = message;
  $("payload").textContent = published;
  $("save").disabled = !published;
}
for (const key of ["csv", "store", "sku", "after", "limit", "consent"])
  $(key).addEventListener("input", review);
$("toggle").onclick = () => {
  $("store").value = $("store").value === "SEOUL" ? "BUSAN" : "SEOUL";
  review();
};
function reset(gap) {
  for (const [k, v] of Object.entries({
    store: "SEOUL",
    sku: "RICE",
    after: "1",
    limit: "25000",
    csv: gap ? db.csv.replace("2,SEOUL,RICE,regular,30000\n", "") : db.csv,
  }))
    $(k).value = v;
  review();
}
$("example").onclick = () => reset(false);
$("gap").onclick = () => reset(true);
$("clear").onclick = () => {
  for (const k of ["store", "sku", "after", "limit", "csv"]) $(k).value = "";
  $("consent").checked = false;
  review();
  $("decision").textContent = "입력을 지웠습니다.";
};
$("save").onclick = () => {
  if (!published) return;
  const url = URL.createObjectURL(
      new Blob([published], { type: "application/json" }),
    ),
    a = document.createElement("a");
  a.href = url;
  a.download = "store-prices.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1200);
};
reset(false);
for (const k of Object.keys(db.stores))
  $("branch").add(new Option("지점 코드 " + k, k));
function stats() {
  const s = db.stores[$("branch").value],
    c = s.counts,
    o = s.overlap;
  $("summary").textContent =
    "관심 목록 " +
    fmt(c.lists) +
    "개에서 " +
    fmt(c.events) +
    "개 기회를 확인했습니다. 그중 " +
    fmt(c.closed) +
    "개는 마지막 판 전에 끝났습니다.";
  const { away, borrow, recheck, gated, mid } = s.transfer;
  $("wrong").textContent =
    "지점 1002의 판정과 단가를 그대로 쓰면 " +
    fmt(away.issued) +
    "건을 선택합니다. 그중 등록 지점에서 적합한 상품 " +
    fmt(away.hit) +
    "건 중 " +
    fmt(away.wrong_price) +
    "건은 안내 단가가 달랐습니다. 등록 지점에 마지막 가격이 없어 확인할 수 없는 선택은 " +
    fmt(away.unknown) +
    "건입니다.";
  $("risks").replaceChildren();
  for (const [label, rule] of [
    ["1002만 확인", away],
    ["후보 단가 재확인", recheck],
    ["중간 정상가만 차용", borrow],
    ["후보 이력도 재확인", gated],
    ["등록 지점 직접 2회", mid],
  ]) {
    const row = add($("risks"), "tr");
    add(row, "td", label);
    for (const val of [rule.hit, rule.outside, rule.miss])
      add(row, "td", fmt(val));
  }
  $("data").replaceChildren();
  for (const [k, r] of Object.entries(s.rows)) {
    const row = add($("data"), "tr");
    add(row, "td", k);
    for (const v of r) add(row, "td", fmt(v));
  }
  $("compare").textContent =
    "기준 지점 1002와 함께 가격이 보인 " +
    fmt(o.matched) +
    "건 중 " +
    fmt(o.either) +
    "건(" +
    ((100 * o.either) / o.matched).toFixed(2) +
    "%)에서 실제 단가 또는 할인 상태가 달랐습니다.";
}
$("branch").value = "1009";
$("branch").onchange = stats;
stats();
