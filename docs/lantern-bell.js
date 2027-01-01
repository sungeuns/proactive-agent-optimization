"use strict";

function count(rows, field) {
  if (field === "setup") return rows[0].reads;
  if (field === "total") return rows[0].reads + count(rows, "reads");
  return rows.slice(1).reduce((sum, item) => sum + Number(item[field]), 0);
}
function project(panel, k, mode, signup) {
  return panel.map((year) => {
    const p = year[k],
      base = p.base[signup ? "naive_with_registration" : "naive"],
      reads = p[mode][signup ? "with_registration" : "requests"];
    return { weeks: p.base.weeks, base, reads, ratio: base / reads };
  });
}
function mark(rows, i) {
  if (!rows[i].new) return "off";
  return rows.slice(1, i).some((row) => row.new && row.sku === rows[i].sku)
    ? "repeat"
    : "offer";
}
function start({ trace, keys, plan, panel }) {
  const by = (id) => document.getElementById(id),
    number = (n) => n.toLocaleString("ko-KR");
  function append(parent, tag, text = "", style = "") {
    const el = document.createElement(tag);
    el.textContent = text;
    if (style) el.className = style;
    parent.append(el);
    return el;
  }
  const titles = [
    [
      "할인 목록",
      "단가 상한 목록",
      "배송비 목록과 기본 캐시",
      "한도 안에서만 새로 읽기",
      "진입과 이탈 때 새로 읽기",
      "배송비 목록과 기기 기록",
    ],
    [
      "할인 목록과 이탈 확인",
      "단가 상한과 이탈 확인",
      "배송비 목록과 기본 캐시",
      "기본 API와 카트",
      "진입과 이탈 때 새로 읽기",
      "배송비 목록과 기기 기록",
    ],
  ];
  const note = {
    shown:
      "앞의 두 방식은 기존 WooCommerce 필터와 간이 HTML을 함께 씁니다. 세 번째는 등록 때의 가격이 캐시에 남았습니다.",
    reads:
      "목록과 상품 페이지에 카트 확인 한 번당 요청 3건을 더했습니다. 첫 등록은 제외했습니다.",
    cart: "후보가 한도에 맞아도 비회원 장바구니의 선택 배송 수단과 합계가 일치해야 표시합니다.",
    setup:
      "가격 추적기는 상품 26개를 미리 읽었습니다. 기본 API와 카트는 첫 회차부터 확인하고, 기기 기록은 전체 목록 한 장으로 시작합니다.",
    total:
      "첫 등록과 이후 27회에 필요한 요청 수를 합쳤습니다. 카트 확인 한 번에 3건이 들어갑니다.",
    gzip: "목록은 원문과 gzip 중 작은 값, 상품과 카트는 gzip 길이를 더했습니다. 헤더와 연결 비용은 제외했습니다.",
    stale:
      "가격 추적기에서 현재 합계와 다른 값을 기록한 건수입니다. 카트 직접 확인 방식은 추적기 이력을 만들지 않습니다.",
    wrong:
      "철회한 상품, 한도 초과, 중복 등 자격이 없는 표시의 수입니다. 알림이 빠지는 문제는 ‘기한 내 표시’에서 확인하세요.",
  };
  let round = 1,
    step = 15;
  const rows = trace[0].local;
  for (let i = 1; i <= plan.length; i++) {
    const b = append(by("strip"), "button", String(i), mark(rows, i));
    b.setAttribute(
      "aria-label",
      i +
        "번째 조회 · " +
        { offer: "첫 진입", repeat: "재진입", off: "새 기회 없음" }[
          b.className
        ],
    );
    b.onclick = () => {
      step = i;
      detail();
    };
  }
  function detail() {
    const n = plan[step - 1],
      r = rows[step],
      id = "LOC" + String(n).padStart(2, "0");
    Array.from(by("strip").children).forEach((b, i) =>
      b.setAttribute("aria-pressed", String(step === i + 1)),
    );
    by("item").textContent =
      step +
      "번째 조회　·　" +
      (n === 0 ? "평상시" : id + (n === 1 ? " 무료배송" : " 상품가 인하"));
    by("story").textContent =
      n === 0
        ? "LOC01의 합계는 103,000원이고 다른 상품은 111,000원입니다."
        : n === 3
          ? "97,001원에 배송비 3,000원을 더하면 한도를 1원 넘깁니다."
          : n === 4
            ? "합계는 100,000원이지만 등록 직후 감시를 철회했습니다."
            : !r.new
              ? "이전 회차의 무료배송이 계속됩니다. 여기서 다시 알리면 중복입니다."
              : (n === 1
                  ? "상품가 100,000원에 배송비 0원. "
                  : "상품가 97,000원에 배송비 3,000원. ") +
                (mark(rows, step) === "repeat"
                  ? "직전 할인과 같은 값입니다. 중간에 한도를 넘겼으므로 다시 알려야 합니다."
                  : "처음으로 한도 안에 들어왔습니다.");
    by("detail").replaceChildren();
    keys.forEach((k, i) => {
      const v = trace[round][k][step],
        c = append(
          by("detail"),
          "div",
          "",
          "card" + (v.new && !v.shown ? " lost" : ""),
        );
      append(c, "b", titles[round][i]);
      append(
        c,
        "span",
        v.shown ? number(v.first) + "ms 후 표시" : v.new ? "놓침" : "표시 없음",
      );
      const info = v.stale
        ? "등록 때 가격을 기록"
        : v.shown
          ? number(v.visible) + "ms 동안 확인"
          : v.check.length
            ? v.check
                .map(([s, price]) => s + " " + number(price) + "원")
                .join(" · ")
            : v.cart
              ? "카트 " + v.cart + "회"
              : "추가 확인 없음";
      append(c, "small", info + " · 요청 " + v.reads + "건");
    });
  }
  function chart() {
    const group = trace[round],
      m = by("metric").value,
      values = keys.map((k) => count(group[k], m)),
      max = Math.max(1, ...values);
    by("first").setAttribute("aria-pressed", String(!round));
    by("second").setAttribute("aria-pressed", String(!!round));
    by("status").textContent = round
      ? "기본 API와 카트만으로도 19건을 모두 표시했습니다. 배송비 목록과 기기 기록을 함께 쓰니 같은 결과에 카트 확인이 39회에서 19회로 줄었습니다."
      : "한도에 들 때만 가격을 읽으면 10건을 표시했습니다. 한도를 벗어날 때도 읽으니 같은 값으로 돌아온 할인 9건을 더 표시했습니다.";
    by("note").textContent = note[m];
    by("chart").replaceChildren();
    values.forEach((v, i) => {
      const el = append(
        by("chart"),
        "div",
        "",
        "bar " + (m === "shown" && v < 19 ? "issue" : i === 5 ? "" : "base"),
      );
      append(el, "span", titles[round][i]);
      const track = append(el, "div", "", "track");
      append(track, "div").style.width = (100 * v) / max + "%";
      append(
        el,
        "strong",
        number(v) +
          (m === "shown"
            ? " / 19"
            : m === "gzip"
              ? " B"
              : m === "cart"
                ? "회"
                : "건"),
      );
    });
    detail();
  }
  function estimate() {
    const p = project(
      panel,
      by("watches").value,
      by("mode").value,
      by("basis").value === "signup",
    );
    by("estimate").replaceChildren();
    p.forEach(({ weeks, base, reads, ratio }, i) => {
      const card = append(
        by("estimate"),
        "div",
        "",
        "story" + (ratio < 10 ? " bad" : ""),
      );
      append(
        card,
        "b",
        2014 + i + "년　·　판매자와 주 조합 " + number(weeks) + "개",
      );
      append(
        card,
        "strong",
        ratio >= 1
          ? "요청 수가 " + ratio.toFixed(2) + "분의 1"
          : "요청 " + ((1 / ratio - 1) * 100).toFixed(1) + "% 증가",
      );
      append(card, "small", number(base) + "건 → " + number(reads) + "건");
    });
    const n = p.filter((v) => v.ratio >= 10).length;
    by("advice").textContent = [
      "두 자료 모두 10분의 1에 못 미칩니다. 추가 확인에 드는 요청이 많을수록 절감폭이 작아집니다.",
      "한 자료에서만 요청 수가 10분의 1 이하가 됩니다. 상품 변동이 잦은 매장을 따로 확인하세요.",
      "두 자료 모두 요청 수가 10분의 1 이하입니다. 변경 상품을 한데 모을 수 있는지, 각 응답은 얼마나 커지는지도 확인하세요.",
    ][n];
  }
  by("first").onclick = () => {
    round = 0;
    chart();
  };
  by("second").onclick = () => {
    round = 1;
    chart();
  };
  by("metric").onchange = chart;
  for (const field of ["watches", "mode", "basis"])
    by(field).onchange = estimate;
  chart();
  estimate();
}
if (typeof module !== "undefined") module.exports = { count, project, mark };
if (typeof window !== "undefined") start(window.bellRecords);
