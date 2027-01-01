(() => {
  "use strict";
  const budget = 297700;
  const won = (value) => value.toLocaleString("ko-KR") + "원";
  const notes = new Map([
    [
      "stable",
      "세 개에 각각 5,000원씩 할인됩니다. 원래 장바구니의 수량과 배송지를 확인해 보세요.",
    ],
    ["cap", "알림을 보낸 뒤 매장이 할인 한도를 세 개에서 두 개로 줄였습니다."],
    ["one", "TEA-51이 한 개만 남았습니다. 원래 필요한 수량은 두 개입니다."],
    [
      "none",
      "TEA-51이 품절됐습니다. 화면에 합계가 남아 있어도 구매할 수 없는 구성입니다.",
    ],
    [
      "address",
      "쿠폰과 재고는 그대로입니다. 다른 브라우저로 장바구니를 복사하면 배송지도 따라올까요?",
    ],
    ["withdrawn", "알림을 받은 뒤 장바구니 확인 동의를 철회했습니다."],
  ]);
  const explanation = new Map([
    [
      "stable",
      "알림과 화면의 금액이 같습니다. 복사본으로 받을 때는 배송지를 다시 확인합니다.",
    ],
    [
      "cap",
      "결제 API에 이전 합계가 남았습니다. 브라우저의 결제 블록은 장바구니부터 다시 계산해 5,000원 높은 합계를 보여 줍니다.",
    ],
    [
      "one",
      "장바구니가 자동으로 두 개로 줄었습니다. 더 낮은 금액이지만 원래 요청한 세 개의 가격으로 안내할 수 없습니다.",
    ],
    [
      "none",
      "합계와 함께 품절 오류가 나왔습니다. 지난 금액은 안내에서 제외합니다.",
    ],
    [
      "address",
      "원래 우편번호는 복사되지 않았습니다. 합계가 일치해도 같은 배송지에 적용될지 알 수 없습니다.",
    ],
    [
      "withdrawn",
      "이미 받았던 알림의 기록만 남습니다. 두 장바구니 모두 결제 화면을 열지 않습니다.",
    ],
  ]);
  function compare(kind) {
    if (!notes.has(kind)) throw new RangeError("지원하지 않는 상황입니다.");
    // The earlier alert is historical. Consent is checked before either checkout.
    const before = {
      alert: budget,
      note: notes.get(kind),
      reason: explanation.get(kind),
    };
    if (kind === "withdrawn")
      return { ...before, api: null, same: null, copy: null, details: null };
    if (kind === "none") {
      const invalid = { total: budget, quantity: null, state: "empty" };
      return {
        ...before,
        api: budget,
        same: { ...invalid, original: true },
        copy: { ...invalid, original: false },
        details: null,
      };
    }
    const a = kind === "one" ? 1 : 2;
    const quantity = a + 1;
    const gross = 104200 * a + 104300;
    const count = kind === "cap" ? 2 : quantity;
    const discount = 5000 * count;
    const total = gross - discount;
    const state = quantity !== 3 ? "short" : total > budget ? "over" : "within";
    const api = kind === "cap" ? budget : total;
    return {
      ...before,
      api,
      same: { total, quantity, state, original: true },
      copy: {
        total,
        quantity,
        state: quantity === 3 ? "address" : state,
        original: false,
      },
      details: { a, gross, count, discount, total },
    };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { compare };
    return;
  }
  const by = (id) => document.getElementById(id);
  const messages = {
    empty: ["품절 오류", "이전 금액은 사용할 수 없습니다."],
    short: ["수량 변경", "TEA-51 한 개가 부족합니다."],
    within: ["예산 이내", "원래 수량과 예산에 맞습니다."],
    over: ["예산 초과", "예산보다 5,000원 높습니다."],
    address: ["배송지 재확인", "우편번호를 다시 확인해야 합니다."],
    off: ["동의 철회", "확인을 중단했습니다."],
  };
  function card(id, item) {
    const field = (selector) => by(id).querySelector("." + selector);
    const state = item?.state || "off";
    const [label, note] = messages[state];
    const price = item ? won(item.total) : "조회 안 함";
    const amount = field("amount");
    amount.textContent = price;
    amount.dataset.error = String(state === "empty");
    const tag = field("tag");
    tag.textContent = label;
    tag.dataset.level =
      state === "within" ? "ok" : state === "off" ? "off" : "hold";
    by(id).querySelector("p").textContent =
      state === "address" && item.total > budget
        ? "표시 금액은 예산보다 5,000원 높고 배송지는 미확인입니다."
        : note;
    field("qty").textContent = !item
      ? "확인 안 함"
      : item.quantity === null
        ? "품절로 보류"
        : item.quantity + "개 / 요청 3개";
    const address = !item
      ? "확인 안 함"
      : item.original
        ? "원래 우편번호 유지"
        : "원래 우편번호 없음";
    field("address").textContent = address;
    return [
      by(id + "-name").textContent,
      label,
      state === "empty" ? "사용 불가" : price,
      address,
    ].join(" · ");
  }
  function render() {
    const kind = document.querySelector('input[name="case"]:checked').value;
    const data = compare(kind);
    by("note").textContent = data.note;
    by("alert").textContent = won(data.alert);
    by("reason").textContent = data.reason;
    by("api").textContent = data.api === null ? "조회 안 함" : won(data.api);
    by("api").dataset.error = String(kind === "none");
    by("basis").textContent = !data.same
      ? "동의가 없어 결제 화면을 조회하지 않았습니다."
      : "모바일에서는 주문 요약을 펼쳐야 상세 수량이 보입니다. 에이전트는 수량과 배송지까지 확인한 뒤 안내합니다.";
    const first = card("same", data.same),
      next = card("copy", data.copy);
    by("status").textContent = [data.note, first, next].join(" · ");
    const d = data.details;
    const panel = by("details");
    panel.open = false;
    panel.hidden = !d;
    by("tea51").textContent = d ? d.a + "개 · " + won(104200 * d.a) : "";
    by("tea52").textContent = d ? "1개 · " + won(104300) : "";
    by("gross").textContent = d ? won(d.gross) : "";
    by("discount").textContent = d ? d.count + "개 · −" + won(d.discount) : "";
    by("sum").textContent = d ? won(d.total) : "";
  }
  by("cases").addEventListener("change", render);
  by("reset").addEventListener("click", () => {
    document.querySelector('input[value="cap"]').checked = true;
    render();
  });
  render();
})();
