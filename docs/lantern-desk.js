(() => {
  "use strict";
  const budget = 297700;
  const initial = 104200 * 2 + 104300 - 5000 * 3;
  const money = (n) => n.toLocaleString("ko-KR") + "원";
  const reasons = new Map([
    [
      "base",
      "세 개가 예산에 딱 맞습니다. 결제 응답에서 배송비가 비어 있으면 합계가 같아도 재확인이 필요합니다. 장바구니에서는 배송비 0원을 확인했습니다.",
    ],
    [
      "race",
      "장바구니 조회 뒤 할인 한도가 줄어도 두 응답은 모두 297,700원입니다. 두 숫자만으로는 변화를 알 수 없습니다. 매장이 다시 계산하면 302,700원이므로 안내를 보류합니다.",
    ],
    [
      "limit",
      "개당 5,000원 할인이 두 개에만 적용됩니다. 결제 화면만 다시 열면 이전 합계가 남아 예산 초과를 놓칩니다.",
    ],
    [
      "one",
      "품절은 아니지만 TEA-51이 두 개에서 한 개로 줄었습니다. 두 상품을 하나씩 담은 가격이므로 세 개를 원한 사용자에게는 알리지 않습니다.",
    ],
    [
      "none",
      "TEA-51 품절 오류와 함께 이전 합계가 남았습니다. 두 방식 모두 이 금액을 사용할 수 없습니다.",
    ],
    [
      "rise",
      "결제 화면에는 오른 단가와 이전 합계가 함께 나옵니다. 두 개를 다시 계산하면 예산을 2원 넘습니다.",
    ],
    [
      "fall",
      "결제 화면에는 내린 단가와 이전 합계가 함께 나옵니다. 장바구니를 조회한 시점에는 같은 세 개가 2원 저렴했습니다.",
    ],
  ]);

  // Replay the observed GET sequences and the separate merchant recalculation.
  // A total in an error response is evidence of stale data, never a quote.
  function compare(change, other, revoked) {
    if (
      !reasons.has(change) ||
      typeof other !== "boolean" ||
      typeof revoked !== "boolean"
    )
      throw new RangeError("실습 조건을 확인하세요.");
    if (revoked || other) {
      const stopped = {
        price: null,
        units: null,
        alert: null,
        state: "stopped",
      };
      return {
        direct: stopped,
        verified: stopped,
        receipt: null,
        fresh: null,
        reason: revoked
          ? "알림 동의를 철회했습니다. 장바구니와 결제 화면을 조회하지 않고 알림도 중단합니다."
          : "다른 세션입니다. 원래 장바구니인지 확인할 수 없어 조회와 알림을 보류합니다.",
        difference: revoked ? "동의 철회" : "세션 불일치",
      };
    }
    const reason = reasons.get(change);
    if (change === "none") {
      const empty = {
        price: initial,
        units: null,
        alert: null,
        state: "empty",
      };
      return {
        direct: empty,
        verified: empty,
        receipt: null,
        fresh: null,
        reason,
        difference: "TEA-51 품절",
      };
    }

    const unit = 104200 + (change === "rise" ? 1 : change === "fall" ? -1 : 0);
    const count = change === "one" ? 1 : 2;
    const units = count + 1;
    const gross = unit * count + 104300;
    const discount = 5000 * Math.min(units, change === "limit" ? 2 : 3);
    const price = gross - discount;
    const receipt = { unit, count, gross, discount, price };
    const changedBetween = change === "race";
    const fresh = {
      shipping: 0,
      price: changedBetween ? gross - 2 * 5000 : price,
    };

    // Stock reduction changed the actual cart on either route. Other
    // non-error checkout-first responses still showed the original total.
    const complete = count === 2;
    const shown = complete ? initial : price;
    const direct = {
      price: shown,
      units,
      // Numeric comparison only. This route has no independent shipping check.
      alert: null,
      state: !complete ? "short" : shown !== fresh.price ? "old" : "unknown",
    };
    // The second card shows the historical cart amount. This offline review
    // can reject a stale alert because we also know the merchant's later total.
    const verified = {
      price,
      units,
      alert:
        complete && price <= budget && price === fresh.price ? price : null,
      state: changedBetween
        ? "changed"
        : !complete
          ? "quantity"
          : price > budget
            ? "over"
            : price < budget
              ? "updated"
              : "correct",
    };
    const difference = changedBetween
      ? "재계산 시 5,000원 초과"
      : !complete
        ? "요청보다 1개 부족"
        : price === budget
          ? "예산과 일치"
          : money(Math.abs(price - budget)) +
            (price > budget ? " 초과" : " 여유");
    return { direct, verified, receipt, fresh, reason, difference };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { compare };
    return;
  }

  const el = (id) => document.getElementById(id);
  const labels = {
    correct: "조회 당시 예산 이내",
    updated: "조회 당시 2원 하락",
    short: "참고 · 수량 부족",
    over: "보류 · 예산 초과",
    quantity: "보류 · 수량 부족",
    empty: "보류 · 품절 오류",
    old: "참고 · 이전 합계",
    unknown: "배송비 재확인 필요",
    changed: "조회 당시 예산 이내",
    stopped: "안내 중단",
  };

  function showBill(id, bill) {
    const { price, units, state } = bill;
    const value = price === null ? "조회 안 함" : money(price);
    el(id).dataset.state = ["correct", "updated"].includes(state)
      ? "correct"
      : ["short", "old"].includes(state)
        ? "wrong"
        : state;
    el(id + "-price").textContent = value;
    el(id + "-qty").textContent =
      state === "stopped"
        ? "확인 전 중단"
        : state === "empty"
          ? "이전 합계 · 사용 불가"
          : "총 " + units + "개 / 요청 3개";
    el(id + "-status").textContent = labels[state];
    el(id + "-basis").textContent =
      units === null
        ? ""
        : id === "direct"
          ? "참고용 · 배송비 검사 생략"
          : "장바구니 조회 시점 · 배송비 0원";
    return (state === "empty" ? "사용 불가" : value) + " · " + labels[state];
  }

  function render() {
    const change = document.querySelector('input[name="change"]:checked').value;
    const { direct, verified, receipt, fresh, reason, difference } = compare(
      change,
      el("other").checked,
      el("revoked").checked,
    );
    const first = showBill("direct", direct);
    const second = showBill("verified", verified);
    el("mobile").textContent =
      "결제 합계만 본 예시\n" +
      first +
      "\n장바구니 조회 시점\n" +
      second +
      (fresh ? "\n매장 재계산 · " + money(fresh.price) : "");
    el("difference").textContent = difference;
    el("reason").textContent = reason;
    el("receipt-title").textContent =
      verified.state === "quantity"
        ? "두 개로 줄어든 장바구니 계산 내역"
        : "장바구니 조회 시점의 계산 내역";
    el("details").hidden = !receipt;
    el("unavailable").hidden = !!receipt;
    el("unavailable").textContent = receipt
      ? ""
      : verified.state === "empty"
        ? "TEA-51 잔량 0개 · 요청한 구성으로 계산할 수 없습니다."
        : "조회하지 않아 계산 내역이 없습니다.";
    el("tea51").textContent = receipt
      ? money(receipt.unit) + " × " + receipt.count + "개"
      : "";
    el("gross").textContent = receipt ? money(receipt.gross) : "";
    el("discount").textContent = receipt ? "−" + money(receipt.discount) : "";
    el("total").textContent = receipt ? money(receipt.price) : "";
    el("fresh").textContent = fresh
      ? money(fresh.price) + " · 배송비 " + money(fresh.shipping)
      : "";
  }

  el("settings").addEventListener("input", render);
  el("reset").addEventListener("click", () => {
    document.querySelector('input[value="limit"]').checked = true;
    el("other").checked = false;
    el("revoked").checked = false;
    render();
  });
  render();
})();
