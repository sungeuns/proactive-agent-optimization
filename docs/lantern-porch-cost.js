(() => {
  "use strict";
  const cost = __PORCH_COST__;
  const section = document.getElementById("cost");
  const el = (key) => section.querySelector("#cost-" + key);
  const slider = el("open");
  const bytes = (n) => n.toLocaleString("ko-KR");
  const round = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 2 });
  const span = (a, b) => (a === b ? a : a + " ~ " + b);
  const total = (pages) => cost.cart + pages.reduce((sum, n) => sum + n, 0);
  function render() {
    const n = slider.valueAsNumber;
    const light = total(cost.sorted.slice(0, n));
    const heavy = total(cost.sorted.slice(cost.sorted.length - n));
    const low = cost.page / heavy,
      high = cost.page / light;
    const scale = Math.max(heavy, cost.page);
    el("count").textContent = n;
    slider.setAttribute("aria-valuetext", "24건 중 " + n + "회");
    el("n").textContent = n;
    el("page").textContent = bytes(cost.page) + "바이트";
    el("plan").textContent = span(bytes(light), bytes(heavy)) + "바이트";
    el("page-bar").style.width = (100 * cost.page) / scale + "%";
    el("plan-bar").style.width = (100 * heavy) / scale + "%";
    const ratio = el("ratio");
    ratio.dataset.min = String(low);
    ratio.dataset.max = String(high);
    const extra = light > cost.page;
    section.dataset.extra = String(extra);
    el("label").textContent = extra
      ? "결제 페이지 전체 조회 대비"
      : "전체 페이지 조회량 ÷ 장바구니 우선 조회량";
    ratio.textContent = extra
      ? span(
          round(100 * (light / cost.page - 1)),
          round(100 * (heavy / cost.page - 1)),
        ) + "% 추가"
      : span(round(low), round(high)) + "배";
    el("claim").textContent = extra
      ? "전송량 증가"
      : low >= 10
        ? "10배 이상"
        : high < 10
          ? "10배 미만"
          : "열어 본 페이지에 따라 10배 도달";
  }
  slider.addEventListener("input", render);
  render();
})();
