"use strict";
const $ = (id) => document.getElementById(id);
const el = (parent, tag, text = "", cls = "") => {
  const x = document.createElement(tag);
  x.textContent = text;
  if (cls) x.className = cls;
  parent.append(x);
  return x;
};
const bytes = (v) => Uint8Array.from(atob(v), (c) => c.charCodeAt(0));
function download(content, name, mime) {
  const href = URL.createObjectURL(new Blob([content], { type: mime }));
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(href), 12000);
}
if (bundle)
  $("kit").onclick = () =>
    download(bytes(bundle), "OfferWatch-DeadlineReplay.zip", "application/zip");
for (const b of document.querySelectorAll("[data-go]"))
  b.onclick = () => {
    const panel = $(b.dataset.go);
    panel.scrollIntoView();
    panel.querySelector("h2").focus({ preventScroll: true });
  };
const money = (n) => n.toLocaleString("ko-KR") + "원";
const phaseNames = {
  tie: "마감이 모두 같음",
  join: "둘째 기회에 합류",
  miss: "합류했을 때 이미 마감",
  fee: "포장비 1원 추가",
  reserved: "마지막 재고 예약",
  withdraw: "검산 중 동의 철회",
};
const stories = {
  tie: "마감이 같으므로 두 비서 모두 먼저 들어온 순서로 확인했습니다.",
  join: "처음에 A만 도착했습니다. B와 C가 3초에 합류하면 B부터 확인해도 늦지 않습니다.",
  miss: "B가 도착했을 때 B의 마감은 이미 지났습니다. 종료 시각을 알면 이 검산 기회를 C에 쓸 수 있습니다.",
  fee: "장바구니에 포장비 1원이 더해졌습니다. 총액이 공개 가격과 달라서 A를 표시하지 않았습니다.",
  reserved:
    "C의 마지막 한 개가 예약돼 장바구니가 거절됐습니다. 순서를 바꿔도 이 상품은 표시할 수 없습니다.",
  withdraw:
    "첫 확인 요청 직후 동의를 철회했습니다. 장바구니 응답이 와도 알리지 않고 후속 요청을 멈췄습니다.",
};
const sample = data.episodes.find(
  (x) => x.group === "plain" && x.case === "735",
);
function setGroup() {
  const k = $("group").value,
    options = $("case"),
    old = options.value;
  const group = data.episodes.filter((x) => x.group === k);
  options.replaceChildren();
  for (const [j, e] of group.entries()) {
    let prefix = "";
    if (k === "pace")
      prefix =
        j + 1 + "회 · " + (j < 3 ? "평상시" : j < 9 ? "지연" : "회복") + " · ";
    el(
      options,
      "option",
      prefix +
        (phaseNames[e.case] ||
          e.case.replace("slow", "").split("").join(" · ") + "초"),
    ).value = e.case;
  }
  options.value = group.some((x) => x.case === old)
    ? old
    : k === "pace"
      ? "slow375"
      : k === "slow"
        ? "slow735"
        : "735";
  display();
}
const status = {
  empty: "남은 후보 없음",
  off: "동의 철회",
  reject: "조건 불일치",
  late: "시간 부족",
  sent: "제때 표시",
};
let version = 0;
async function screen(sku, id) {
  try {
    const stream = new Blob([bytes(data.images[sku])])
      .stream()
      .pipeThrough(new DecompressionStream("deflate"));
    const arr = new Uint8Array(await new Response(stream).arrayBuffer());
    if (id !== version) return;
    const ctx = $("canvas").getContext("2d"),
      out = ctx.createImageData(620, 170);
    if (arr.length !== out.data.length) throw Error();
    for (let i = 0; i < arr.length; i += 4) {
      out.data[i] = arr[i + 2];
      out.data[i + 1] = arr[i + 1];
      out.data[i + 2] = arr[i];
      out.data[i + 3] = 255;
    }
    ctx.putImageData(out, 0, 0);
    $("canvas").hidden = false;
  } catch {
    if (version === id)
      $("caption").textContent =
        "이 브라우저는 판정 기준 이미지 압축을 풀 수 없습니다.";
  }
}
function inspectSlot(e, idx, j, clicked, button) {
  version++;
  for (const b of document.querySelectorAll(".slot button"))
    b.setAttribute("aria-pressed", String(b === button));
  const slot = e.slots[j],
    r = slot.choices[idx],
    sku = r.ticket?.sku,
    timed = e.group === "pace" || idx % 2 === 1;
  $("canvas").hidden = true;
  $("caption").textContent =
    "상품과 금액을 대조한 기준 이미지입니다. 실제 표시 시간은 약 20ms마다 읽은 화면 표본으로 판정했습니다.";
  $("caption").hidden = !r.screen;
  if (r.screen) screen(sku, version);
  $("eventTitle").textContent =
    (idx % 2 ? "두 번째 방식" : "첫 번째 방식") +
    " · " +
    (1 + j * 2) +
    "초 · " +
    status[r.status];
  let lines = ["가격표와 부가 정보 " + r.bytes.toLocaleString("ko-KR") + " B"];
  if (sku) {
    const src = e.catalog[sku];
    lines.push(sku + " 확인 " + (r.received - r.loaded) + "ms");
    lines.push(
      r.bill.status === 201
        ? "장바구니 " + money(r.bill.total)
        : "장바구니 거절",
    );
    lines.push("실제 마감 " + (r.bill.until - e.base) + "ms");
    if (r.screen) lines.push("연속 일치 " + r.screen.span + "ms");
    if (r.guard !== null) lines.push("응답 예상 " + r.guard + "ms");
    const product = JSON.parse(JSON.stringify(src.offer));
    const end = product.offers[0].validThrough;
    if (!timed) delete product.offers[0].validThrough;
    $("raw").textContent =
      idx < 2
        ? src.html +
          (timed ? '<time datetime="' + end + '">' + end + "</time>" : "")
        : JSON.stringify(product, null, 2);
  } else $("raw").textContent = "검산 요청을 보내지 않았습니다.";
  if (e.group === "pace" && e.case === "357" && idx === 2 && j === 0)
    lines.push("1,402ms의 미확인 표본 제외");
  $("eventText").textContent = lines.join(" · ");
  if (clicked) $("proof").open = true;
}
function display() {
  const e = data.episodes.find(
    (x) => x.group === $("group").value && x.case === $("case").value,
  );
  const labels =
    e.group === "pace"
      ? ["마감순", "응답시간 보정"]
      : ["카트에서 마감 확인", "선택 전 마감 확인"];
  const idx = $("format").value === "html" ? 0 : 2;
  const products = $("products"),
    lanes = $("lanes");
  products.replaceChildren();
  lanes.replaceChildren();
  const order = [...new Set(e.slots.flatMap((s) => s.keys))];
  for (const sku of order) {
    const card = el(products, "div", "", "product"),
      p = e.catalog[sku];
    el(card, "em", (p.until - e.base) / 1000 + "초 마감");
    el(card, "b", sku);
    el(card, "span", money(Number(p.offer.offers[0].price) + 4000));
  }
  let story = stories[e.case];
  if (e.group === "pace") {
    story =
      e.case === "slow357"
        ? "700ms 지연이 시작된 첫 회차입니다. 직전에는 빨랐던 탓에 두 방식 모두 놓쳤습니다."
        : e.case === "573"
          ? "지연이 사라진 직후입니다. 최근의 느린 응답을 반영한 비서가 이미 확인할 수 있는 상품 한 건을 놓쳤습니다."
          : e.case.startsWith("slow")
            ? "두 방식 모두 정확한 마감을 받습니다. 두 번째 비서는 최근 응답 3건의 중앙값만큼 시간을 더 확보할 수 있는 상품을 먼저 확인합니다."
            : "두 방식 모두 정확한 마감을 받습니다. 이 회차에는 별도 지연을 넣지 않았습니다.";
  } else if (e.group === "sorted")
    story =
      "판매자가 먼저 끝날 상품을 앞에 배치했습니다. 이 세 상품을 한 번에 받는 비서는 순서만 따라가도 정확히 표시했습니다.";
  else if (e.group === "slow")
    story =
      "카트가 응답하기까지 700ms를 추가로 기다렸습니다. 당장 끝날 상품부터 확인하면 제때 표시할 수 있는 다른 기회도 잃습니다.";
  else if (!story)
    story =
      "판매자는 A, B, C 순서로 가격표를 줬습니다. 비서가 상품을 고른 후에는 양쪽 모두 실제 종료 시각과 배송비 포함 가격을 다시 확인합니다.";
  $("explain").textContent = story;
  for (let a = 0; a < 2; a++) {
    const lane = el(lanes, "div", "", "lane"),
      choices = e.slots.map((s) => s.choices[idx + a]),
      head = el(lane, "div", "", "title");
    el(head, "h3", labels[a]);
    el(head, "strong", choices.filter((r) => r.screen).length + "건 표시");
    const line = el(lane, "div", "", "track");
    for (const r of choices)
      if (r.screen) {
        const bar = el(line, "i");
        bar.style.left = r.screen.first / 70 + "%";
        bar.style.width = (r.screen.last - r.screen.first) / 70 + "%";
      }
    for (const t of [1, 3, 5]) el(line, "u").style.left = (100 * t) / 7 + "%";
    const scale = el(lane, "div", "", "labels");
    el(scale, "span", "0초");
    el(scale, "span", "7초");
    choices.forEach((r, j) => {
      const row = el(lane, "div", "", "slot"),
        b = el(
          row,
          "button",
          1 + j * 2 + "초 · " + (r.ticket?.sku.slice(-1) || "–"),
        );
      b.setAttribute("aria-label", labels[a] + " " + b.textContent + " 근거");
      b.setAttribute("aria-pressed", "false");
      b.onclick = () => inspectSlot(e, idx + a, j, true, b);
      const desc = el(row, "div", status[r.status], r.screen ? "hit" : "warn");
      el(
        desc,
        "small",
        r.screen
          ? r.screen.first + "~" + r.screen.last + "ms"
          : r.bill
            ? r.bill.status !== 201
              ? "재고 확인 거절"
              : "카트 " + money(r.bill.total)
            : "조회 없음",
      );
    });
  }
  inspectSlot(
    e,
    idx + 1,
    0,
    false,
    lanes.lastElementChild.querySelector("button"),
  );
}
$("group").onchange = setGroup;
$("format").onchange = display;
$("case").onchange = display;
setGroup();
const messages = {
  sku: "SKU 확인 필요",
  timed: "종료 시각 확인",
  ambiguous: "단일 Offer 필요",
  date: "시각 없음",
  absent: "마감 없음",
  invalid: "시각 또는 시간대 오류",
  expired: "종료",
  future: "시작 전",
};
let sampleMode = true,
  order = null,
  token = 0;
function reset(text = "") {
  $("error").textContent = text;
  $("summary").hidden = true;
  $("list").replaceChildren();
  $("export").disabled = true;
  order = null;
  $("when").textContent = sampleMode
    ? "실험 게시 시각 기준"
    : "이 기기의 현재 시각 기준";
}
function inspect() {
  reset();
  try {
    const report = OfferTimes.inspect(
      $("code").value,
      sampleMode ? sample.base : Date.now(),
    );
    order = report.order;
    $("summary").hidden = false;
    $("export").disabled = !order.length;
    $("summary").textContent =
      report.products +
      "개 중 시간 조건에 맞는 상품 " +
      order.length +
      "개" +
      (order.length
        ? " · 먼저 끝나는 상품 " +
          order
            .slice(0, 5)
            .map((r) => r.sku)
            .join(" → ")
        : "");
    for (const r of report.rows)
      el(
        $("list"),
        "p",
        (r.sku || r.index + "번째 상품") +
          " · " +
          messages[r.status] +
          (r.due ? " · " + new Date(r.due).toLocaleString("ko-KR") : ""),
      );
  } catch (e) {
    reset(
      {
        json: "JSON 본문만 입력하세요. script 태그는 제외해 주세요.",
        duplicate: "SKU가 중복됐습니다. 같은 번호의 상품을 확인하세요.",
        products: "Product 1~2,000개를 입력하세요.",
      }[e.message] || "입력 크기와 내용을 확인해 주세요.",
    );
  }
}
function fill(dates) {
  token++;
  sampleMode = true;
  const copy = Object.values(sample.catalog).map((p) =>
    JSON.parse(JSON.stringify(p.offer)),
  );
  if (dates) for (const p of copy) delete p.offers[0].validThrough;
  $("code").value = JSON.stringify(copy, null, 2);
  inspect();
}
$("code").oninput = () => {
  token++;
  sampleMode = false;
  reset();
};
$("file").onchange = async () => {
  const file = $("file").files[0];
  if (!file) return;
  const mark = ++token;
  sampleMode = false;
  $("code").value = "";
  reset();
  try {
    if (file.size > 1000000) throw Error();
    const text = new TextDecoder("utf-8", { fatal: true }).decode(
      await file.arrayBuffer(),
    );
    if (mark !== token) return;
    $("code").value = text;
    inspect();
  } catch {
    if (mark === token) reset("1MB 이하의 UTF-8 JSON 파일을 사용하세요.");
  } finally {
    $("file").value = "";
  }
};
$("sample").onclick = () => fill(false);
$("date").onclick = () => fill(true);
$("check").onclick = inspect;
$("export").onclick = () => {
  if (order?.length)
    download(
      JSON.stringify(order, null, 2),
      "offer-deadlines.json",
      "application/json",
    );
};
fill(false);
const fieldNames = { n: "대상", s: "표시 성공", u: "미확인" };
for (const arm of ["A", "B"]) {
  const box = el($("groups"), "fieldset");
  el(box, "legend", arm + " · " + (arm === "A" ? "기존" : "개선"));
  const stats = el(box, "div", "", "stats");
  for (const k in fieldNames) {
    const label = el(stats, "label", fieldNames[k]),
      input = el(label, "input");
    input.id = arm + k;
    input.inputMode = "numeric";
    input.oninput = () => {
      $("fiction").textContent = "입력한 집계입니다.";
      calculate();
    };
  }
}
function cohort(arm) {
  const counts = {};
  for (const k in fieldNames) {
    const v = $(arm + k).value;
    if (!/^(0|[1-9][0-9]{0,8})$/.test(v)) throw Error();
    counts[k] = Number(v);
  }
  return counts;
}
function calculate() {
  const box = $("fieldResult");
  box.replaceChildren();
  try {
    const result = FieldAudit.audit(cohort("A"), cohort("B"));
    const explain = {
      possible: "미확인 결과에 따라 달라집니다.",
      guaranteed: "이 표본에서는 미확인을 어떻게 분류해도 10분의 1 이하입니다.",
      excluded: "가장 유리하게 계산해도 10분의 1에 도달하지 못합니다.",
      undefined: "대상이 없거나 기존 누락이 없어 배수를 판정할 수 없습니다.",
    };
    el(box, "h3", explain[result.status]);
    for (const k of ["A", "B"]) {
      const r = result[k],
        pct = (x) => Number(((100 * x) / r.n).toFixed(4)) + "%";
      el(
        box,
        "p",
        k +
          " · " +
          (r.n
            ? "누락 " +
              r.missLow +
              "~" +
              r.missHigh +
              "건  (" +
              pct(r.missLow) +
              "~" +
              pct(r.missHigh) +
              ")"
            : "대상 없음"),
      );
    }
  } catch {
    el(
      box,
      "p",
      "대상, 성공, 미확인을 0부터 1억까지 정수로 입력하세요. 성공과 미확인의 합이 대상보다 클 수 없습니다.",
      "warn",
    );
  }
}
function setExample(missing) {
  for (const [id, value] of Object.entries({
    An: 100,
    As: 78,
    Au: 2,
    Bn: 50,
    Bs: missing ? 47 : 49,
    Bu: missing ? 3 : 1,
  }))
    $(id).value = value;
  $("fiction").textContent = "가상 예시입니다.";
  calculate();
}
$("uncertain").onclick = () => setExample(true);
$("observed").onclick = () => setExample(false);
setExample(true);
