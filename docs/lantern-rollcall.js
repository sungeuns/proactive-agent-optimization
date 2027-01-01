"use strict";
const methodNames = [
  [
    "일괄 두 번",
    "분산 두 번",
    "전날과 13칸 뒤 또는 앞",
    "한국어 지점 목록",
    "JSON 지점 목록",
    "오류가 섞인 목록",
  ],
  [
    "전체 상품 API",
    "할인 상품 API",
    "전날과 한 칸 전",
    "한국어 지점 목록",
    "JSON 지점 목록",
    "오류가 섞인 목록",
  ],
];
const explanation = {
  shown:
    "관심 상품이 배송비 포함 10만원 이하인 22건 중 가상 화면에서 확인한 수입니다. 정가 유지·한도 초과·철회 4건은 모두 표시되지 않았습니다.",
  public:
    "등록 후 목록과 상품을 읽은 횟수입니다. 목록을 공유하는 하나의 에이전트를 가정합니다.",
  all: "공개 조회와 개별 카트 확인 3단계를 합쳤습니다. 적게 확인할수록 적게 표시될 수 있으니 표시 건수도 함께 보세요.",
  body: "목록과 상품 상세의 비압축 응답 본문 합계입니다. 등록, 카트, 헤더와 네트워크 비용은 별도입니다.",
  list_body:
    "목록만 비교합니다. 두 API 모두 SKU와 할인 여부만 읽었습니다. 0은 상품만 조회한 경우입니다.",
};
function score(row, key) {
  if (key === "public" || key === "all")
    return row.products + row.boards + (key === "all" ? row.db * 3 : 0);
  return row[key];
}
function convert(input, format) {
  const check = (ok) => {
    if (!ok)
      throw Error(
        "한 매장·회차의 열 이름, 지점 중복, 수집 상태와 승인 값을 확인하세요.",
      );
  };
  const id = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}$/;
  const size = (s) => new TextEncoder().encode(s).length;
  check(size(input) <= 32768 && ["json", "html"].includes(format));
  const lines = input
    .replace(/^\uFEFF/, "")
    .replaceAll("\r\n", "\n")
    .replace(/\n$/, "")
    .split("\n");
  check(
    lines.shift() === "shop,slot,branch,complete,valid_rows,approved" &&
      lines.length >= 1 &&
      lines.length <= 256,
  );
  const codes = new Set(),
    published = [];
  let empty = 0,
    incomplete = 0,
    hidden = 0,
    shop,
    slot;
  for (const line of lines) {
    const fields = line.split(",");
    const [store, when, code, done, count, ok] = fields;
    check(
      fields.length === 6 &&
        id.test(store) &&
        id.test(code) &&
        !codes.has(code),
    );
    codes.add(code);
    check(/^[1-9][0-9]{0,15}$/.test(when) && Number.isSafeInteger(+when));
    check(shop === undefined || (store === shop && +when === slot));
    shop = store;
    slot = +when;
    check(/^[01]$/.test(done) && /^[01]$/.test(ok));
    check(done === "0" ? count === "?" : /^(0|[1-9][0-9]{0,8})$/.test(count));
    if (ok === "0") hidden++;
    else if (done === "0") incomplete++;
    else if (count === "0") empty++;
    else published.push(code);
  }
  check(hidden < lines.length);
  published.sort();
  const result =
    format === "html"
      ? "<p>" +
        shop +
        " 매장 " +
        slot +
        "회차 자료 공개 지점 · " +
        (published.join(", ") || "없음") +
        "</p>"
      : JSON.stringify({ shop, slot, published });
  check(size(result) < 8192);
  return {
    result,
    summary:
      "공개 " +
      published.length +
      "곳 · 유효 행 없음 " +
      empty +
      "곳 · 미완료 " +
      incomplete +
      "곳 · 미승인 " +
      hidden +
      "곳",
  };
}
function setup(records, sample) {
  const $ = (id) => document.getElementById(id);
  function make(tag, txt, style) {
    const o = document.createElement(tag);
    if (txt !== undefined) o.textContent = txt;
    if (style) o.className = style;
    return o;
  }
  let round = 1;
  const { modes, panels, order } = records;
  for (const sku of [...order].sort()) $("branch").append(new Option(sku, sku));
  $("branch").value = "LOC12";
  function details() {
    const sku = $("branch").value;
    const slot = order.indexOf(sku);
    const type =
      {
        LOC01: "정가 유지",
        LOC02: "정가 유지",
        LOC03: "배송비 포함 100,001원 · 한도 초과",
        LOC04: "등록 후 동의 철회",
      }[sku] || "배송비 포함 100,000원 · 3초간 유효";
    $("timeline").textContent = "자료 공개 " + (slot + 1) + "번째 · " + type;
    $("detail").replaceChildren();
    modes.forEach((k, i) => {
      const t = panels[round][k].traces[sku];
      const card = make("div", undefined, "card");
      const state = !t
        ? sku === "LOC04"
          ? "철회 후 조회 중단"
          : "상세 조회 없음"
        : t.shown
          ? "마감 전 표시"
          : t.total
            ? "한도 초과로 보류"
            : "표시 없음";
      const desc = t
        ? "상세 조회 " +
          t.checks.map((v) => v + 1).join("·") +
          "번째" +
          (t.shown
            ? " / 시작 후 " +
              t.first +
              "ms에 표시, " +
              t.visible +
              "ms 연속 확인"
            : "")
        : "";
      card.append(
        make("b", methodNames[round][i]),
        make("span", state),
        make("small", desc),
      );
      $("detail").append(card);
    });
  }
  function draw() {
    $("bulk").setAttribute("aria-pressed", String(round === 1));
    $("original").setAttribute("aria-pressed", String(round === 0));
    $("lead").textContent = round
      ? "기존 할인 API와 지점 목록이 모두 22건을 표시했습니다. 할인 API가 공개 요청 2회를 덜 썼습니다."
      : "제때 온 지점 목록은 22건을 표시했습니다. 자료 오류를 섞으면 9건으로 줄어 전날 시간으로 확인한 12건보다 적었습니다.";
    const m = $("metric").value;
    const values = modes.map((k) => score(panels[round][k], m));
    $("head").textContent = $("metric").selectedOptions[0].text;
    $("chart").replaceChildren();
    const top = m === "shown" ? 22 : Math.max(...values, 1);
    values.forEach((v, i) => {
      const row = make(
        "div",
        undefined,
        "bar" + (i === 5 ? " issue" : i < 3 ? " base" : ""),
      );
      const track = make("div", undefined, "track");
      const fill = make("div");
      fill.style.width = (100 * v) / top + "%";
      track.append(fill);
      const label =
        v.toLocaleString("ko-KR") +
        (m === "shown" ? " / 22" : m.endsWith("body") ? " B" : "회");
      row.append(
        make("span", methodNames[round][i]),
        track,
        make("strong", label),
      );
      $("chart").append(row);
    });
    $("explain").textContent = explanation[m];
    details();
  }
  function render() {
    try {
      const { summary, result } = convert($("csv").value, $("format").value);
      $("counts").textContent = summary;
      $("output").textContent = result;
    } catch (error) {
      $("counts").textContent = error.message;
      $("output").textContent = "";
    }
  }
  for (const name of ["prepare", "compare"]) {
    $(name).onclick = () => {
      const seller = name === "prepare";
      $("prepare").setAttribute("aria-pressed", String(seller));
      $("compare").setAttribute("aria-pressed", String(!seller));
      $("results").hidden = seller;
      $("merchant").hidden = !seller;
    };
  }
  $("bulk").onclick = () => {
    round = 1;
    draw();
  };
  $("original").onclick = () => {
    round = 0;
    draw();
  };
  $("branch").onchange = details;
  $("metric").onchange = draw;
  $("csv").oninput = render;
  $("format").onchange = render;
  $("reset").onclick = () => {
    $("csv").value = sample;
    render();
  };
  $("reset").onclick();
  draw();
}
if (typeof module !== "undefined") module.exports = { score, convert };
if (typeof window !== "undefined")
  setup(window.rollcallRecords, window.rollcallSample);
