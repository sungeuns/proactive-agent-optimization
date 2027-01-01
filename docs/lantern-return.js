// Independent replays of one synthetic offer, sampled at 18:00 KST each day.
(() => {
  "use strict";
  const days = [1, 2, 3, 7];
  const edits = ["first", "last", "removed", "existing", "absent"];
  const conditions = ["ok", "shipping", "expired", "revoked", "unreadable"];
  const price = 104200,
    discount = 10000,
    ceiling = 94200;
  const money = (value) => value.toLocaleString("ko-KR") + "원";
  function replay(day, edit, condition) {
    if (
      !days.includes(day) ||
      !edits.includes(edit) ||
      !conditions.includes(condition)
    )
      throw new RangeError("지원하지 않는 조건입니다.");
    // Half-open interval. Day 1 removal still happens after addition and before the 18:00 sample.
    const start = {
      first: 33,
      last: day * 24 + 9,
      removed: 33,
      existing: 0,
      absent: Infinity,
    }[edit];
    const stop = edit === "removed" ? day * 24 + 12 : Infinity;
    const now = day * 24 + 18;
    const expiry = condition === "expired" ? now : 8 * 24;
    const included = (hour) => start <= hour && hour < stop;
    const samples = Array.from({ length: day + 1 }, (_, i) =>
      included(i * 24 + 18),
    );
    const fee = condition === "shipping" ? 15000 : 0;
    const note = {
      first: "등록 다음 날 오전 9시에 상품을 추가했습니다.",
      last: "복귀 당일 오전 9시에 상품을 추가했습니다.",
      removed:
        "등록 다음 날 오전 9시에 추가한 상품을 복귀 당일 낮 12시에 제외했습니다.",
      existing: "등록 전부터 이 상품에 쿠폰을 쓸 수 있었습니다.",
      absent: "매장이 이 상품을 쿠폰 대상에 넣지 않았습니다.",
    }[edit];
    function compare(index) {
      const no = (title, reason) => ({
        title,
        reason,
        total: null,
        show: false,
      });
      if (condition === "revoked")
        return no(
          "알림 중지",
          "동의를 철회해 목록과 장바구니를 조회하지 않습니다.",
        );
      if (condition === "unreadable")
        return no(
          "확인 보류",
          "목록을 읽지 못해 등록 기록을 유지하고 다음 확인을 기다립니다.",
        );
      if (now >= expiry)
        return no("기한 종료", "복귀 시각에 이미 만료되어 사용할 수 없습니다.");
      if (!samples[day])
        return no(
          "대상 아님",
          "복귀할 때 이 상품에는 쿠폰을 적용할 수 없습니다.",
        );
      const reference = index === 0 ? "등록일" : "복귀 전날";
      if (samples[index])
        return no(
          edit === "existing" ? "이미 적용 중" : "추가를 놓침",
          reference + "에도 대상에 있어 새 할인으로 감지하지 못합니다.",
        );
      const total = price - discount + fee;
      const show = total <= ceiling;
      return {
        show,
        total,
        title: show ? "알림 가능" : "목표가 초과",
        reason: show
          ? reference +
            "에는 없던 상품입니다. 쿠폰을 쓰면 배송비 포함 " +
            money(total) +
            "입니다."
          : "새로 포함됐지만 배송비를 더하면 " +
            money(total) +
            "으로 목표가를 넘습니다.",
      };
    }
    const daily = compare(day - 1),
      baseline = compare(0);
    const cart =
      baseline.total === null
        ? "모의 장바구니를 조회하지 않았습니다."
        : "모의 합계　" +
          money(price) +
          " − " +
          money(discount) +
          " + 배송비 " +
          money(fee) +
          " = " +
          money(baseline.total);
    const terms =
      "가상 쿠폰 1만 원 할인 · " +
      (now >= expiry ? "복귀 당일 오후 6시" : "등록 8일 후 0시") +
      " 만료. 날짜별 대상은 판매자 기록이며, 기한과 동의는 따로 확인합니다.";
    return { samples, note, daily, baseline, cart, terms };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { replay };
    return;
  }
  const byId = (id) => document.getElementById(id);
  function render() {
    const day = Number(
      document.querySelector('input[name="day"]:checked').value,
    );
    const state = replay(day, byId("edit").value, byId("condition").value);
    const list = byId("track");
    list.replaceChildren();
    for (let i = 0; i <= 7; i++) {
      const cell = document.createElement("li");
      const label = document.createElement("b"),
        status = document.createElement("span");
      label.textContent = i === 0 ? "등록일" : i + "일 후";
      status.textContent = i > day ? "—" : state.samples[i] ? "포함" : "제외";
      cell.dataset.tone = i > day ? "future" : state.samples[i] ? "yes" : "no";
      if (i === day) {
        cell.setAttribute("aria-current", "step");
        label.textContent += " 복귀";
      }
      cell.append(label, status);
      list.append(cell);
    }
    byId("timelineNote").textContent = state.note;
    for (const key of ["daily", "baseline"]) {
      byId(key).textContent = state[key].title;
      byId(key + "Reason").textContent = state[key].reason;
    }
    byId("cart").textContent = state.cart;
    byId("terms").textContent = state.terms;
  }
  byId("controls").addEventListener("change", render);
  byId("reset").addEventListener("click", () => {
    document.querySelector('input[name="day"][value="3"]').checked = true;
    byId("edit").value = "first";
    byId("condition").value = "ok";
    render();
  });
  render();
})();
