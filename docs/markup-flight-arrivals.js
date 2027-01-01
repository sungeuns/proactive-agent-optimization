(() => {
  "use strict";
  const get = (id) => document.getElementById("arrival-" + id);
  const times = get("times"),
    wait = get("wait"),
    carts = get("carts");
  const t = (ko, en) => (document.documentElement.lang === "en" ? en : ko);
  function update() {
    const summary = get("output"),
      error = get("error");
    let result;
    try {
      result = window.OfferFlightWindow.evaluate(
        times.value,
        wait.value,
        carts.value,
      );
    } catch {
      summary.hidden = true;
      error.hidden = false;
      error.textContent = t(
        "도착 시각은 0~999999.999 ms, 대기는 0~1000 ms 범위로 넣어 주세요. 카트 수는 요청 수 이하여야 합니다.",
        "Check the offsets (0–999999.999 ms), wait (0–1000 ms) and cart count (up to the number of arrivals).",
      );
      return;
    }
    error.hidden = true;
    const amount = (a, b) => a + " → " + b + "  (" + (a / b).toFixed(2) + "×)";
    get("reads").textContent = amount(result.reads_before, result.reads_after);
    get("total").textContent = amount(result.total_before, result.total_after);
    get("queued").textContent =
      t(
        "후속 요청 " + result.arrivals + "건 · 평균 대기 ",
        result.arrivals + " later requests · mean wait ",
      ) +
      (result.queued_us / result.arrivals / 1000).toFixed(3) +
      " ms";
    summary.hidden = false;
  }
  function example(scale) {
    times.value = window.OfferFlight.example
      .map((us) => (us * scale) / 1000)
      .join(" ");
    carts.value = "3";
    wait.value = "10";
    update();
  }
  get("demo").onclick = () => example(1);
  get("spread").onclick = () => example(100);
  for (const input of [times, wait, carts])
    input.addEventListener("input", update);
  document.addEventListener("flight-language", update);
  example(1);
})();
