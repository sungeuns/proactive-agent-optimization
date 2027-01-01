"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const fmt = (n) => n.toLocaleString("ko-KR");
  const mb = (n) => (n / 1e6).toFixed(2);
  const range = ([a, b], format) => (a === b ? format(a) : format(a) + "~" + format(b));
  const span = (cls, txt) => {
    const node = document.createElement("span");
    node.className = cls;
    node.textContent = txt;
    return node;
  };
  function render(id, rows) {
    const max = Math.max(...rows.map((x) => x.bytes[1]));
    $(id).replaceChildren(
      ...rows.map(({ label, opens, bytes: [a, b] }) => {
        const el = document.createElement("div");
        el.className = "bar";
        el.dataset.bytes = a + "," + b;
        el.dataset.opens = opens;
        const title = document.createElement("b");
        title.textContent = label;
        const detail = document.createElement("small");
        detail.textContent = "연결 " + fmt(opens) + "회";
        title.append(detail);
        const value = span("value", id === "history" ? range([a, b], mb) + " MB" : fmt(a) + " B");
        value.title = range([a, b], fmt) + " 바이트";
        const rail = span("rail", ""),
          base = span("base", ""),
          extra = span("uncertain", "");
        rail.setAttribute("aria-hidden", "true");
        base.style.width = (100 * a) / max + "%";
        extra.style.width = (100 * (b - a)) / max + "%";
        rail.append(base, extra);
        el.append(title, rail, value);
        return el;
      }),
    );
  }
  function history() {
    const schedule = $("online").value;
    const sample = data.history[schedule][$("risk").value];
    const { eligible, failed, possible, first, ever, delay, attempts } = sample;
    const budget = sample[$("mode").value];
    $("extra").textContent = fmt(possible - ever) + "건";
    $("early").textContent = fmt(ever - first) + "건";
    $("lost").textContent = fmt(eligible - possible) + "건";
    $("gain").textContent = fmt(ever) + "건 → " + fmt(possible) + "건";
    $("sooner").textContent = delay
      ? "평균 " + (delay / (ever - first)).toFixed(2) + "일 앞당김"
      : "확인한 날짜가 같습니다";
    $("loss").textContent = "첫 확인 실패 " + fmt(failed) + "건 중";
    const [lo, hi] = budget.difference;
    const advice =
      schedule === "odd" || schedule === "even"
        ? "접속할 때마다 전체 목록을 받습니다. 요청 주소 길이로 생기는 연결당 1바이트 차이만 있습니다."
        : lo > 0
          ? "실패 후 다시 연결하면 매장이 한 번 더 보낼 때보다 " +
            range([lo, hi], mb) +
            " MB를 아낍니다."
          : hi < 0
            ? "매장이 한 번 더 보내면 다시 연결할 때보다 " + range([-hi, -lo], mb) + " MB를 아낍니다."
            : "두 방식의 예상 전송량이 겹칩니다. 이전과 같은 상품이 얼마나 자주 반복되는지 실제 기록이 필요합니다.";
    $("advice").textContent = advice;
    const beat = data.beats.indexOf(Number($("beat").value));
    render(
      "history",
      Object.entries({
        refill: "실패 후 다시 연결",
        repeat: "매장이 한 번 더 전송",
        all: "매회 전체 할인 전송",
      }).map(([k, label]) => ({ label, opens: budget.opens[k], bytes: budget.traffic[k][beat] })),
    );
    $("outcome").textContent =
      "조건에 맞은 " +
      fmt(eligible) +
      "건 중 세 방식 모두 " +
      fmt(possible) +
      "건을 첫 성공 가능일에 확인했습니다. 장바구니 확인은 실패를 포함해 각각 " +
      fmt(attempts) +
      "회입니다. 새 할인이나 가격 하락만 기다리면 첫 성공 가능일에 " +
      fmt(first) +
      "건, 기간 내 총 " +
      fmt(ever) +
      "건을 확인합니다.";
  }
  function wire() {
    const sparse = $("count").value === "sparse",
      n = sparse ? 25 : Number($("count").value);
    if (sparse) $("fault").value = "one";
    $("fault").disabled = sparse;
    const rows = data.wire.filter(
      (x) => x.sparse === sparse && x.n === n && x.problem === $("fault").value,
    );
    const labels = {
      separate: "상품별 재접속",
      shared: "공유 후 재접속",
      repeat: "공유 후 한 번 더 전송",
    };
    render(
      "wire",
      rows.map((x) => ({ label: labels[x.arm], opens: x.links, bytes: [x.total, x.total] })),
    );
    const { separate, shared, repeat } = Object.fromEntries(rows.map((x) => [x.arm, x.total]));
    compareCarts(separate, shared, repeat, rows[0].calls);
    const result =
      separate && n > 1 ? "상품별 재접속은 " + (separate / repeat).toFixed(2) + "배, " : "";
    $("actual").textContent =
      $("fault").value === "none"
        ? "첫 확인이 모두 성공해 두 공유 방식은 연결을 한 번 열었습니다. 요청 주소에서만 1바이트 차이가 났습니다."
        : "매장이 한 번 더 전송할 때의 통신량을 1로 보면 " +
          result +
          "공유 후 재접속은 " +
          (shared / repeat).toFixed(2) +
          "배입니다.";
    $("limit").textContent =
      "각 방식에서 장바구니를 " +
      rows[0].calls +
      "번 확인해 " +
      (sparse ? 1 : n) +
      "건씩 보고했습니다. " +
      (n === 100
        ? "실험 서버의 동시 연결 상한이 32개라 100개를 따로 구독하는 조건은 측정하지 않았습니다."
        : sparse
          ? "할인되지 않은 24개 상품은 서버가 종료할 때까지 기다렸습니다."
          : "각 상품이 같은 공개 목록을 받았습니다. 장바구니 응답 실패는 실험을 위해 설정했습니다.");
  }
  function compareCarts(separate, shared, repeat, calls) {
    const first = separate ?? shared;
    const baseline = separate ? "상품별 재접속" : "공유 후 재접속";
    const bound = Math.floor((first - 10 * repeat) / (9 * calls));
    $("threshold").textContent =
      bound < 0
        ? "이 조합에서는 공지 비용만 비교해도 10배 차이가 나지 않습니다."
        : "두 합계가 10배 이상 차이 나려면 확인 1회당 추가 비용이 " +
          fmt(bound) +
          "바이트 이하여야 합니다.";
    const cost = $("cart").valueAsNumber;
    if (!$("cart").validity.valid || !Number.isInteger(cost)) {
      $("combined").textContent = "0부터 100,000,000까지 정수로 입력하세요.";
      return;
    }
    const a = first + calls * cost,
      b = repeat + calls * cost;
    $("combined").textContent =
      baseline +
      " " +
      fmt(a) +
      " B · 공유 후 한 번 더 전송 " +
      fmt(b) +
      " B · 비용 비율 " +
      (a / b).toFixed(3) +
      "배";
  }
  $("cart").value = data.cart[0];
  $("cart").addEventListener("input", wire);
  $("basis").textContent =
    "별도 WooCommerce 실험의 카트 686건에서 요청과 응답의 JSON 본문은 건당 " +
    range(data.cart, fmt) +
    "바이트였습니다. 작은 쪽을 기본값으로 두고, 실패한 확인에도 같은 비용을 더한 추정입니다.";
  for (const id of ["online", "risk", "beat", "mode"]) $(id).addEventListener("change", history);
  for (const id of ["fault", "count"]) $(id).addEventListener("change", wire);
  $("reset").addEventListener("click", () => {
    for (const s of document.querySelectorAll("select")) s.selectedIndex = 0;
    $("cart").value = data.cart[0];
    history();
    wire();
  });
  history();
  wire();
})();
