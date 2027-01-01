// Four independent single-item offers. No account, requests, purchases or alerts.
(() => {
  "use strict";
  const prices = Object.freeze({
    "TEA-51": 104200,
    "TEA-52": 110000,
    "TEA-53": 109999,
    "TEA-54": 99999,
  });
  const products = Object.freeze(Object.keys(prices));
  const minimum = 100000;
  const discount = 10000;
  const shipping = (basis) => (basis >= minimum ? 0 : 15000);

  function quote(price, timing) {
    if (
      !Number.isSafeInteger(price) ||
      price < discount ||
      price > Number.MAX_SAFE_INTEGER - 15000 ||
      !["before", "after"].includes(timing)
    )
      throw new RangeError("상품가와 무료배송 기준을 확인하세요.");
    const subtotal = price - discount;
    const basis = timing === "before" ? price : subtotal;
    const plainFee = shipping(price);
    const couponFee = shipping(basis);
    const plain = price + plainFee;
    const total = subtotal + couponFee;
    return {
      price,
      subtotal,
      basis,
      plainFee,
      couponFee,
      plain,
      total,
      saving: plain - total,
    };
  }

  function reason(bill, cap, intent) {
    const over = bill.total > cap;
    const costlier = intent === "save" && bill.saving <= 0;
    if (over && costlier) return "both";
    if (over) return "over";
    return costlier ? "costlier" : "eligible";
  }

  function validate(order) {
    if (
      !Array.isArray(order) ||
      order.length < 2 ||
      order.length > 4 ||
      new Set(order).size !== order.length ||
      !Array.from(order).every((id) => products.includes(id))
    )
      throw new RangeError("서로 다른 상품을 2~4개 선택하세요.");
  }

  // All four positions, including hidden ones, are kept unique when switching sets.
  function swap(order, rank, id) {
    validate(order);
    if (
      !order.includes(id) ||
      !Number.isInteger(rank) ||
      rank < 1 ||
      rank > order.length
    )
      throw new RangeError("상품과 순위를 확인하세요.");
    const next = order.slice();
    const prior = next.indexOf(id);
    [next[prior], next[rank - 1]] = [next[rank - 1], next[prior]];
    return next;
  }

  function compare({ order, price, timing, cap, intent }) {
    validate(order);
    if (
      ![104200, 110001].includes(price) ||
      !["before", "after"].includes(timing) ||
      ![105000, 120000].includes(cap) ||
      !["save", "coupon"].includes(intent)
    )
      throw new RangeError("실험 조건을 확인하세요.");
    const rows = order.map((id, index) => {
      const value = id === "TEA-51" ? price : prices[id];
      const before = quote(value, "before");
      const after = quote(value, "after");
      const actual = timing === "before" ? before : after;
      const possible = [before, after].some(
        (bill) => reason(bill, cap, intent) === "eligible",
      );
      return {
        id,
        rank: index + 1,
        actual,
        possible,
        reason: reason(actual, cap, intent),
      };
    });
    // With no published timing, choose using only the two possible quotes.
    // Reveal the actual result for that one cart, even if a later row would pass.
    function check(candidate) {
      if (!candidate) return { carts: 0, checked: null, winner: null };
      return {
        carts: 1,
        checked: candidate.id,
        winner: candidate.reason === "eligible" ? candidate.id : null,
      };
    }
    return {
      rows,
      known: check(rows.find((row) => row.reason === "eligible")),
      unknown: check(rows.find((row) => row.possible)),
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { products, quote, compare, swap };
    return;
  }

  const $ = (id) => document.getElementById(id);
  const money = (value) => value.toLocaleString("ko-KR") + "원";
  const change = (bill) =>
    bill.saving > 0
      ? money(bill.saving) + " 절약"
      : bill.saving < 0
        ? money(-bill.saving) + " 더 지출"
        : "차이 없음";
  const notes = {
    over: "상한 초과",
    costlier: "절약 안 됨",
    both: "상한 초과 · 지출 증가",
  };
  let sequence = products.slice();

  function showChoice(key, result) {
    const outcome = result[key];
    const card = $(key);
    card.dataset.checked = outcome.checked || "";
    card.dataset.winner = outcome.winner || "";
    card.dataset.carts = String(outcome.carts);
    $(key + "-choice").textContent = outcome.winner || "선택 없음";
    const item = result.rows.find((row) => row.id === outcome.checked);
    $(key + "-count").textContent = "카트 " + outcome.carts + " / 1회";
    $(key + "-total").textContent = item
      ? (outcome.winner ? "" : "확인액 ") + money(item.actual.total)
      : "";
    $(key + "-note").textContent = !item
      ? "조건에 맞을 가능성이 있는 상품이 없어 카트를 열지 않았습니다."
      : outcome.winner
        ? item.rank +
          "순위 · " +
          change(item.actual) +
          " · 첫 적격 상품에서 멈췄습니다."
        : item.rank +
          "순위 " +
          item.id +
          " 확인 · " +
          notes[item.reason] +
          ". 한 번을 다 써서 다음 순위는 확인하지 못합니다.";
  }

  function render() {
    const count = Number($("count").value);
    const order = sequence.slice(0, count);
    const cap = Number($("cap").value);
    const timing = $("timing").value;
    const intent = $("intent").value;
    const price = Number($("price").value);
    const result = compare({ order, price, timing, cap, intent });
    $("price").disabled = !order.includes("TEA-51");
    $("summary").textContent =
      "배송 포함 " +
      money(cap) +
      " 이하 · " +
      (intent === "save"
        ? "지금 쿠폰 없이 살 때보다 저렴해야 함"
        : "쿠폰만 적용되면 지출 증가도 허용");
    showChoice("known", result);
    showChoice("unknown", result);
    for (let rank = 1; rank <= products.length; rank++) {
      const element = $("row-" + rank);
      element.hidden = rank > count;
      $("pick-" + rank).value = sequence[rank - 1];
      if (element.hidden) continue;
      const { id, actual, reason } = result.rows[rank - 1];
      element.dataset.sku = id;
      element.dataset.selected = String(id === result.known.winner);
      const put = (key, value) => {
        $(key + "-" + rank).textContent = value;
      };
      put("plain", money(actual.plain));
      put("base", money(actual.price) + " + " + money(actual.plainFee));
      put("total", money(actual.total));
      put("coupon", money(actual.subtotal) + " + " + money(actual.couponFee));
      put("basis", money(actual.basis));
      const difference = actual.basis - minimum;
      put(
        "gap",
        difference < 0
          ? money(-difference) + " 부족"
          : difference === 0
            ? "기준과 같음"
            : money(difference) + " 초과",
      );
      put("saving", change(actual));
      $("saving-" + rank).dataset.more = String(actual.saving < 0);
      put(
        "verdict",
        id === result.known.winner
          ? "첫 적격"
          : reason === "eligible"
            ? "적격 · 후순위"
            : notes[reason],
      );
    }
  }

  const list = $("items");
  for (let rank = 1; rank <= 4; rank++) {
    const fragment = $("example-row").content.cloneNode(true);
    for (const node of fragment.querySelectorAll("[data-field]"))
      node.id = node.dataset.field + "-" + rank;
    const select = fragment.querySelector("select");
    fragment.querySelector(".rank").textContent = rank + "순위";
    for (const id of products) select.add(new Option(id, id));
    select.addEventListener("change", () => {
      sequence = swap(sequence, rank, select.value);
      render();
    });
    list.append(fragment);
  }
  function reset() {
    sequence = products.slice();
    $("count").value = "4";
    $("timing").value = "after";
    $("cap").value = "105000";
    $("price").value = "104200";
    $("intent").value = "save";
    render();
  }
  for (const key of ["count", "timing", "cap", "price", "intent"])
    $(key).addEventListener("change", render);
  $("reset").addEventListener("click", reset);
  reset();
})();
