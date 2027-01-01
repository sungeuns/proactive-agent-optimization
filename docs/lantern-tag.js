"use strict";
const pick = (ids, k) =>
  ids.filter((id) => {
    const n = Number(id.slice(3));
    return (
      k === "all" ||
      (k === "fees" && n >= 7 && n <= 24) ||
      (k === "discount" && n >= 25) ||
      (k === "hold" && n <= 6)
    );
  });
const count = (s, ids, metric) =>
  ids
    .flatMap((x) => s.traces[x])
    .reduce(
      (n, r) =>
        n + Number(metric === "errors" ? r.entry !== r.actual : r[metric] || 0),
      0,
    );
function project(scores, ids, n) {
  const fees = pick(ids, "fees"),
    sales = pick(ids, "discount");
  return ["plain", "attr"].map(
    (k) =>
      (n * count(scores[k], fees, "shown")) / fees.length +
      ((100 - n) * count(scores[k], sales, "shown")) / sales.length,
  );
}
function cost(traffic, extra) {
  const sum = (k) =>
    traffic[k].gzip + extra * (traffic[k].pages + 3 * traffic[k].cart_count);
  return sum("attr") / sum("card");
}
function start({ keys, scores, panel, example, traffic }) {
  const $ = (id) => document.getElementById(id),
    fmt = (n) => n.toLocaleString("ko-KR"),
    text = (id, v) => {
      $(id).textContent = v;
    },
    make = (tag, v, cls = "") => {
      const e = document.createElement(tag);
      e.className = cls;
      e.textContent = v;
      return e;
    };
  const labels = [
    "기본 페이지",
    "배송 문장 전체",
    "요금 문구만",
    "배송비 숫자",
    "간이 페이지",
    "매번 장바구니",
  ];
  const ids = Object.keys(scores.plain.traces);
  let group = "all";
  function detail() {
    const sku = $("sku").value,
      e = scores.card.traces[sku][2];
    $("detail").replaceChildren();
    if (!e) {
      text(
        "item",
        "관심 철회 후에는 어떤 방법도 이 상품을 다시 읽지 않았습니다.",
      );
      return;
    }
    text(
      "item",
      "상품가 " +
        fmt(e.unit) +
        "원 + 배송비 " +
        fmt(e.fee) +
        "원 = " +
        fmt(e.actual) +
        "원",
    );
    keys.forEach((k, i) => {
      const a = scores[k].traces[sku][2],
        box = make("div", "", "card");
      box.append(
        make("b", labels[i]),
        make("span", fmt(a.entry) + "원"),
        make(
          "small",
          a.raw === null ? "배송 기본값 적용" : "읽은 값　" + a.raw,
        ),
        make(
          "small",
          a.shown
            ? "시작 후 " +
                fmt(a.first) +
                "ms에 표시 · " +
                fmt(a.visible) +
                "ms 유지"
            : "화면 표시 없음",
        ),
      );
      $("detail").append(box);
    });
  }
  function draw() {
    const selected = pick(ids, group),
      eligible = selected.filter((s) => Number(s.slice(3)) >= 7).length;
    const m = $("metric").value,
      values = keys.map((k) => count(scores[k], selected, m)),
      top = m === "shown" ? eligible : Math.max(...values);
    $("chart").replaceChildren();
    keys.forEach((k, i) => {
      const bar = make(
          "div",
          "",
          "bar" + (k === "plain" ? " base" : k === "line" ? " issue" : ""),
        ),
        track = make("div", "", "track"),
        amount = make("div", "");
      amount.style.width = (100 * values[i]) / Math.max(1, top) + "%";
      track.append(amount);
      bar.append(
        make("span", labels[i]),
        track,
        make(
          "strong",
          fmt(values[i]) +
            (m === "shown" && eligible
              ? " / " + eligible + "건"
              : m === "gzip" || m === "bytes"
                ? " B"
                : m === "cart"
                  ? "회"
                  : "건"),
        ),
      );
      $("chart").append(bar);
    });
    const message = {
      errors:
        "추적기에 저장된 합계와 실제 장바구니가 다른 횟수입니다. 가입과 재확인도 포함합니다.",
      cart: "후보 확인용 장바구니만 셉니다. 한 번에 Store API를 세 차례 호출했습니다.",
      gzip: "상품 페이지 본문만 비교합니다. 각 응답을 따로 압축했습니다.",
      bytes: "장바구니 응답과 이미지 등을 제외한 HTML 크기입니다.",
    };
    text(
      "status",
      m === "shown"
        ? eligible
          ? "기본 페이지 " +
            values[0] +
            "건, 배송비 숫자 " +
            values[3] +
            "건, 간이 페이지 " +
            values[4] +
            "건을 확인했습니다."
          : "예산 초과 5건과 동의 철회 1건입니다. 알림을 보내지 않아야 합니다."
        : message[m],
    );
    for (const b of document.querySelectorAll("nav button"))
      b.setAttribute("aria-pressed", String(group === b.id));
    const last = $("sku").value;
    $("sku").replaceChildren(...selected.map((s) => new Option(s, s)));
    $("sku").value = selected.includes(last) ? last : selected[0];
    detail();
  }
  function weigh() {
    const n = Number($("mix").value),
      [a, b] = project(scores, ids, n);
    text("share", n + "건");
    text("old", fmt(a) + "건");
    text("new", fmt(b) + "건");
    text(
      "ratio",
      a
        ? "예상 알림 수가 기본 페이지의 " + fmt(b / a) + "배입니다."
        : "기본 페이지가 0건이라 배수를 계산할 수 없습니다.",
    );
  }
  for (const b of document.querySelectorAll("nav button"))
    b.onclick = () => {
      group = b.id;
      draw();
    };
  $("metric").onchange = draw;
  $("sku").onchange = detail;
  $("mix").oninput = weigh;
  $("reset").onclick = () => {
    $("mix").value = "90";
    weigh();
  };
  const big = traffic.attr.gzip,
    small = traffic.card.gzip;
  $("facts").append(
    ...[
      "배송비 숫자 " + fmt(big) + " B",
      "간이 페이지 " + fmt(small) + " B",
    ].map((v) => make("span", v)),
  );
  text(
    "payload",
    "페이지와 카트의 압축 응답 본문을 합치면 간이 방식은 전체 페이지 방식의 약 " +
      (big / small).toFixed(1) +
      "분의 1입니다.",
  );
  function overhead() {
    const extra = Number($("extra").value),
      ratio = cost(traffic, extra);
    text("added", fmt(extra) + " B");
    text(
      "scale",
      "추가분까지 합치면 전체 페이지 방식이 간이 방식의 " +
        ratio.toFixed(2) +
        "배입니다.",
    );
  }
  $("extra").oninput = overhead;
  overhead();
  text("example", example);
  text(
    "panel",
    "Chen·Mislove·Wilson의 Amazon Marketplace 과거 자료에서 물류 표시가 같고 합계가 5% 이상 하락한 사례 중 배송비만 내린 비율은 " +
      panel
        .map(
          (p, i) =>
            2014 +
            i +
            "년 " +
            ((100 * p.fee_only) / p.qualifying).toFixed(2) +
            "%",
        )
        .join(", ") +
      "였습니다. 한국 매장의 현재 비율은 별도로 측정해야 합니다.",
  );
  draw();
  $("sku").value = "LOC07";
  detail();
  weigh();
}
if (typeof module !== "undefined")
  module.exports = { pick, count, project, cost };
if (typeof window !== "undefined") start(window.tagRecords);
