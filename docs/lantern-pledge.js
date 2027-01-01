// Offline teaching model. Time zero is the last check of this specific cart.
(() => {
  "use strict";
  const end = 5000,
    margin = 600,
    horizon = 6000;
  const quote = 312700 - 5000 * 3;
  const scopes = ["same", "other", "quantity", "shipping"];

  function compare(wait, restore, scope, revoked) {
    if (
      !Number.isInteger(wait) ||
      wait < 0 ||
      wait > horizon ||
      !(
        restore === null ||
        (Number.isInteger(restore) && restore > 0 && restore <= horizon)
      ) ||
      !scopes.includes(scope) ||
      typeof revoked !== "boolean"
    )
      throw new RangeError("시간과 장바구니 조건을 확인하세요.");

    function at(keep) {
      if (revoked || scope === "quantity" || scope === "shipping")
        return {
          units: null,
          price: null,
          alert: null,
          state: revoked ? "revoked" : "recheck",
          until: null,
        };
      // A different cart may have the same contents but never inherits the extra unit.
      const match = keep && scope === "same";
      const until =
        restore === null ? null : Math.max(restore, match ? end : 0);
      const units = until === null || wait < until ? 3 : 2;
      const price = 312700 - 5000 * units;
      // Decisions may use the known expiry, never the unobserved restoration.
      const stop =
        scope === "other"
          ? "recheck"
          : match && wait >= end
            ? "expired"
            : match && end - wait < margin
              ? "short"
              : null;
      return {
        units,
        price,
        alert: stop ? null : quote,
        state: stop ?? (price === quote ? "correct" : "wrong"),
        until,
      };
    }
    return { normal: at(false), kept: at(true) };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { compare };
    return;
  }

  const el = (id) => document.getElementById(id);
  const won = (n) => n.toLocaleString("ko-KR") + "원";
  const ms = (n) => n.toLocaleString("ko-KR") + "ms";
  const percent = (time) => (100 * time) / horizon + "%";
  const verdicts = {
    correct: "정확한 알림",
    wrong: "잘못된 알림",
    recheck: "재확인 필요",
    expired: "보류 · 유지 종료",
    short: "보류 · 시간 부족",
    revoked: "보류 · 동의 철회",
  };
  function describe(normal, kept, scope, wait) {
    if (kept.state === "revoked")
      return "표시 전에 동의를 철회했습니다. 두 방식 모두 알림을 중단합니다.";
    if (scope === "other")
      return "같은 상품을 담아도 다른 장바구니로 혜택이 옮겨가지 않습니다. 이 장바구니에서 다시 확인해야 합니다.";
    if (kept.state === "recheck")
      return (
        (scope === "quantity" ? "담은 수량" : "배송 조건") +
        "이 달라졌습니다. 이전 합계를 쓰지 않고 새 조건으로 다시 확인합니다."
      );
    if (kept.state === "expired")
      return "5초가 되면 이 장바구니에도 일반 한도가 적용됩니다. 유지 조건을 쓰는 쪽은 새로 확인할 때까지 알리지 않습니다.";
    if (kept.state === "short")
      return (
        "유지 시간이 " +
        ms(end - wait) +
        " 남았습니다. 할인은 아직 유효하지만 표시 여유 600ms를 확보할 수 없어 알림을 보류합니다."
      );
    if (normal.state === "wrong")
      return "매장은 다시 두 개까지만 할인합니다. 세 번째 할인을 유지한 장바구니에서만 알림 금액이 맞습니다.";
    return "표시 시점에도 세 개 모두 할인됩니다. 두 방식 모두 예산에 맞는 금액을 알립니다.";
  }
  function lane(id, data) {
    el(id).dataset.state = data.state;
    el(id + "-price").textContent = data.price === null ? "—" : won(data.price);
    el(id + "-notice").textContent =
      data.alert === null ? "알림 없음" : "알림 " + won(data.alert);
    el(id + "-status").textContent = verdicts[data.state];
    el(id + "-units").textContent =
      data.units === null ? "" : data.units + "개 할인";
    el(id + "-band").style.width = percent(data.until ?? horizon);
  }

  const wait = el("wait"),
    restore = el("restore"),
    scope = el("scope"),
    revoke = el("revoked"),
    always = el("unchanged");
  function render() {
    const time = wait.valueAsNumber;
    restore.disabled = always.checked;
    const when = always.checked ? null : restore.valueAsNumber;
    const { normal, kept } = compare(time, when, scope.value, revoke.checked);
    for (const slider of [wait, restore]) {
      const label = slider.disabled ? "복원 없음" : ms(slider.valueAsNumber);
      el(slider.id + "-label").textContent = label;
      slider.setAttribute("aria-valuetext", label);
    }
    for (const button of el("presets").querySelectorAll("button"))
      button.setAttribute(
        "aria-pressed",
        String(time === Number(button.value)),
      );
    lane("normal", normal);
    lane("kept", kept);
    const paused = kept.price === null;
    el("plot").hidden = paused;
    el("review").hidden = !paused;
    el("consent-check").textContent = revoke.checked ? "철회됨" : "동의함";
    el("cart-check").textContent = revoke.checked
      ? "확인 중단"
      : scope.selectedOptions[0].textContent.trim();
    el("time-check").textContent = revoke.checked ? "확인 중단" : "재확인 필요";
    el("axis").style.setProperty("--now", percent(time));
    el("marker").textContent = "판단 " + ms(time);
    el("reason").textContent = describe(normal, kept, scope.value, time);
    el("difference").textContent =
      kept.price === null
        ? "두 방식 모두 중단"
        : normal.price === kept.price
          ? "금액 차이 없음"
          : won(normal.price - kept.price) + " 차이";
    el("mobile").textContent =
      "일반 · " +
      verdicts[normal.state] +
      "  /  유지 · " +
      verdicts[kept.state];
  }

  el("settings").addEventListener("input", render);
  el("presets").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) {
      wait.value = button.value;
      render();
    }
  });
  el("reset").addEventListener("click", () => {
    wait.value = wait.defaultValue;
    restore.value = restore.defaultValue;
    scope.selectedIndex = 0;
    always.checked = revoke.checked = false;
    render();
  });
  render();
})();
