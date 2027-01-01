"use strict";
(() => {
  const names = {
    line: "배송 문장 전체",
    focus: "요금만 표시",
    attr: "숫자 속성",
    schema: "JSON-LD + 기본료",
    rates: "숫자 속성 + 요율표",
    cart: "매번 카트 확인",
  };
  const ranges = {
    all: [1, 26],
    normal: [7, 20],
    before: [21, 24],
    late: [25, 26],
  };
  const choose = (keys, g) =>
    keys.filter(
      (k) =>
        Number(k.slice(3)) >= ranges[g][0] &&
        Number(k.slice(3)) <= ranges[g][1],
    );
  const amount = (s, list, m, rate) =>
    list
      .flatMap((k) => s.traces[k])
      .reduce(
        (n, e) =>
          n +
          Number(
            m === "calls"
              ? 1 + Number(rate) + Number(e.cart) * 3
              : m === "errors"
                ? e.entry !== e.actual
                : m === "invalid"
                  ? e.notified && e.actual > 100000
                  : (e[m] ?? 0),
          ),
        0,
      );
  const fmt = (n) => n.toLocaleString("ko-KR");
  function render(values) {
    if (
      !values.every((v) => /^(0|[1-9][0-9]{0,8})$/.test(v) && Number(v) <= 1e8)
    )
      return null;
    const [unit, fee, min, ship, total] = values.map(Number);
    if (!min || !unit) return null;
    const actual = unit >= min ? 0 : fee;
    if (actual !== ship || unit + actual !== total)
      return { hold: true, actual, sum: unit + actual };
    const label = actual ? fmt(actual) + "원" : "무료";
    const condition = actual === 0 && fee ? fmt(min) + "원 이상 주문 시 " : "";
    const snippet =
      "<p>국내 일반 배송 · " +
      condition +
      '<span class="ow-shipping" data-krw="' +
      actual +
      '">' +
      label +
      "</span></p>";
    const ld = {
      "@type": "OfferShippingDetails",
      shippingDestination: { "@type": "DefinedRegion", addressCountry: "KR" },
      shippingRate: {
        "@type": "MonetaryAmount",
        currency: "KRW",
        value: actual,
      },
    };
    return { hold: false, snippet, ld };
  }
  function setup(example, domain) {
    if (
      domain.length > 253 ||
      !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$/.test(domain)
    )
      return null;
    return { ...example, domains: [{ domain }], name: "Delivery " + domain };
  }
  if (typeof module !== "undefined") {
    module.exports = { choose, amount, render, setup };
    return;
  }
  const { scores, keys, labels, imports, profile } = window.termsRecords;
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, value) => {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = value ?? "";
    return node;
  };
  const all = Object.keys(scores.line.traces);
  let group = "all";
  function chart() {
    const m = $("metric").value,
      list = choose(all, group),
      eligible = list.filter((x) => Number(x.slice(3)) >= 7).length;
    const values = keys.map((k) => amount(scores[k], list, m, k === "rates"));
    const max = m === "shown" ? eligible : Math.max(1, ...values);
    $("title").textContent =
      m === "shown"
        ? "기한 내 표시한 할인"
        : $("metric").selectedOptions[0].textContent;
    $("status").textContent = {
      all: "20번의 기회와 대조 6건입니다. 같은 문구에서 읽는 범위만 좁혀 10건을 더 표시했습니다.",
      normal:
        "무료배송 기준이 들어 있는 10건에서 문장 전체를 읽으면 기준 금액이 배송료로 기록됐습니다.",
      before:
        "두 번은 요금 미정, 두 번은 잘못된 무료 표시가 먼저 왔습니다. 이미 내부 알림이 발생하면 실제 무료 전환을 놓칠 수 있습니다.",
      late: "실제 무료 시점에도 배송 문구는 유료였습니다. 최신 요율표와 매번 카트를 확인한 방식에서 두 건을 찾았습니다.",
    }[group];
    $("chart").replaceChildren();
    keys.forEach((k, i) => {
      const r = el(
        "div",
        "bar " +
          (k === "line"
            ? "issue"
            : k === "focus" || k === "attr" || k === "rates"
              ? ""
              : "base"),
      );
      const track = el("div", "track"),
        f = el("div", "");
      f.style.width = (100 * values[i]) / max + "%";
      track.append(f);
      r.append(
        el("span", "", names[k]),
        track,
        el(
          "strong",
          "",
          values[i] + (m === "shown" ? " / " + max + "건" : "회"),
        ),
      );
      $("chart").append(r);
    });
    $("note").textContent = {
      shown:
        "세로 순서의 첫 두 방식만 같은 설정으로 HTML 표시 범위를 바꿨습니다. 마지막 두 방식은 기기에서 별도로 판단합니다.",
      invalid:
        "카트가 10만 원을 넘는데도 가격 추적기 내부에 생성된 알림입니다. 가상 화면에는 한 건도 잘못 표시되지 않았습니다.",
      cart: "등록·사전·행사 중에 열어 본 비회원 카트입니다. 정답 확인용 카트는 제외했습니다.",
      calls:
        "상품 조회 + 별도 요율표 요청 + 카트당 세 단계를 더했습니다. 서버 처리 비용이나 전달 시간은 반영하지 않습니다.",
      errors:
        "등록·사전·행사 중에 기록된 추적기 금액을 카트와 대조했습니다. 요율표나 카트로 바로잡기 전의 수치입니다.",
    }[m];
  }
  function detail() {
    $("detail").replaceChildren();
    for (const k of keys) {
      const rows = scores[k].traces[$("case").value],
        last = rows.at(-1);
      const line = el("div", "card");
      line.append(
        el("b", "", names[k]),
        el(
          "span",
          "",
          last.shown
            ? (last.first / 1000).toFixed(3) + "초에 표시"
            : rows.length === 2
              ? "관심 철회"
              : "표시 없음",
        ),
        el("small", "", rows.map((r) => fmt(r.entry)).join(" → ") + "원"),
      );
      $("detail").append(line);
    }
  }
  function select(g) {
    group = g;
    document
      .querySelectorAll("nav button")
      .forEach((b) => b.setAttribute("aria-pressed", String(b.id === g)));
    $("case").replaceChildren(...choose(all, g).map((s) => new Option(s, s)));
    if (g === "all") $("case").value = "LOC07";
    chart();
    detail();
  }
  function contrast() {
    const c =
        imports[Number($("spacing").value)][
          $("method").value + $("default").value
        ],
      i = Number($("example").value);
    $("result").textContent =
      "26개 중 미정일 때 " +
      c.early +
      "건, 무료 확정 뒤 " +
      c.confirmed +
      "건의 내부 알림이 발생했습니다.";
    $("sample").textContent =
      "이 문구에서 저장한 배송비는 " +
      fmt(c.values[i]) +
      "원입니다. 내부 알림은 미정일 때 " +
      (c.both[i][0] ? "발생" : "없음") +
      ", 무료 확정 뒤 " +
      (c.both[i][1] ? "발생" : "없음") +
      "입니다.";
  }
  const ids = ["unit", "fee", "minimum", "observed", "total"];
  function preview() {
    const out = render(ids.map((x) => $(x).value));
    const ok = out && !out.hold;
    const data = setup(profile, $("domain").value);
    $("output").hidden = !ok;
    $("profile").disabled = !ok || !data;
    $("verdict").className = ok ? "" : "warn";
    $("verdict").textContent = !out
      ? "0부터 1억 사이 정수를 쉼표 없이 입력하세요. 상품가와 기준은 1원 이상입니다."
      : out.hold
        ? "내보내기 보류 · 예상 배송비 " +
          fmt(out.actual) +
          "원, 합계 " +
          fmt(out.sum) +
          "원입니다. 입력한 카트와 다릅니다."
        : "입력한 카트와 일치합니다. 배송비가 바뀌면 두 값 모두 다시 확인하세요.";
    $("snippet").textContent = ok ? out.snippet : "";
    $("ld").textContent = ok ? JSON.stringify(out.ld, null, 2) : "";
    $("domainHelp").textContent = data
      ? "외부 전송 없이 이 기기에 저장합니다."
      : "주소 경로 없이 영문 소문자 도메인만 입력하세요.";
    return ok && data;
  }
  $("profile").onclick = () => {
    const data = preview();
    if (!data) return;
    const a = el("a", ""),
      url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2) + "\n"], {
          type: "application/json",
        }),
      );
    a.href = url;
    a.download = "pricebuddy.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  };
  for (const id of [...ids, "domain"]) $(id).oninput = preview;
  $("example").replaceChildren(
    ...labels.map((l, i) => new Option(l, String(i))),
  );
  for (const k of ["default", "method", "spacing", "example"])
    $(k).onchange = contrast;
  document
    .querySelectorAll("nav button")
    .forEach((b) => (b.onclick = () => select(b.id)));
  $("metric").onchange = chart;
  $("case").onchange = detail;
  select("all");
  contrast();
  preview();
})();
