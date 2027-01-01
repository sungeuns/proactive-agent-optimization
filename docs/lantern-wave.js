// All values describe a hypothetical host. No live coupon, request or grant.
(() => {
  "use strict";

  function costs(n, g, k, catalog) {
    if (
      ![n, g, k].every(Number.isInteger) ||
      n < 1 ||
      n > 100 ||
      g < 1 ||
      g > 100 ||
      k < 0 ||
      k > n ||
      typeof catalog !== "boolean"
    )
      throw new RangeError("위임 수와 묶음 크기를 확인하세요.");
    const groups = Math.ceil(n / g);
    const initial = Number(catalog);
    const detail = 3 * k + initial;
    const alone = 2 * n + detail;
    const together = 2 * groups + detail;
    // Test the integer inequality before rounding any displayed ratio.
    function maxEligible(factor) {
      const remaining = 2 * n + initial - factor * (2 * groups + initial);
      return remaining < 0 ? null : Math.floor(remaining / (3 * (factor - 1)));
    }
    return {
      groups,
      initial,
      alone,
      together,
      saved: alone - together,
      ten: maxEligible(10),
      hundred: maxEligible(100),
    };
  }

  const budget = 297700;
  const cases = {
    normal: {
      current: [2, 3, 3],
      stale: [2, 3, 3],
      note: "등록 뒤 두 개 한도가 풀렸고 공지에 반영됐습니다. 카트 확인 뒤에도 세 개 모두 할인돼 처음으로 예산에 들어옵니다.",
    },
    enroll: {
      current: [3, 3, 3],
      stale: [2, 3, 3],
      note: "등록할 때부터 세 개 모두 할인됐습니다. 등록 전에 쓴 공지를 가져오면 이미 살 수 있던 조합을 새 기회로 알립니다. 나중의 카트 금액은 맞습니다.",
    },
    wake: {
      current: [2, 3, 3],
      stale: [2, 2, 3],
      note: "복귀 직전에 두 개 한도가 풀렸습니다. 앞 묶음의 공지가 남아 있으면 변화를 놓치고 개인 카트 확인도 시작하지 않습니다.",
    },
    after: {
      current: [2, 3, 2],
      stale: [2, 3, 3],
      note: "카트 확인 직후 매장이 두 개 한도를 복구했습니다. 복귀 때 읽은 공지를 다시 쓰면 실제 합계보다 5,000원 낮은 금액을 알립니다.",
    },
  };

  function scenario(kind) {
    if (typeof kind !== "string" || !Object.hasOwn(cases, kind))
      throw new RangeError("변경 시점을 고르세요.");
    const { current, stale, note } = cases[kind];
    const charge = (units) => 312700 - 5000 * units;
    // The private quote always sees the store's actual return-time terms.
    const quote = charge(current[1]);
    function follow(observed) {
      const amounts = observed.map(charge);
      const checked = amounts[0] > budget && amounts[1] <= budget;
      return {
        amounts,
        checked,
        shown:
          checked &&
          quote <= budget &&
          quote === amounts[1] &&
          quote === amounts[2],
      };
    }
    const fresh = follow(current);
    const reused = follow(stale);
    const error =
      fresh.shown === reused.shown ? "none" : fresh.shown ? "missed" : "wrong";
    return { fresh, reused, error, quote, note };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { costs, scenario };
    return;
  }
  const byId = (id) => document.getElementById(id);
  const total = byId("total"),
    size = byId("size"),
    eligible = byId("eligible"),
    catalog = byId("catalog");
  const presets = byId("presets");
  const count = (n) => n + "회";
  const money = (n) => n.toLocaleString("ko-KR") + "원";
  function ratio(a, b) {
    return (a / b).toLocaleString("ko-KR", { maximumFractionDigits: 2 }) + "배";
  }
  function recalculate() {
    const n = total.valueAsNumber,
      g = size.valueAsNumber;
    eligible.max = String(n);
    const k = eligible.valueAsNumber;
    const c = costs(n, g, k, catalog.checked);
    for (const input of [total, size, eligible]) {
      const countText = input.value + "건";
      byId(input.id + "-value").textContent = countText;
      input.setAttribute("aria-valuetext", countText);
    }
    for (const button of presets.querySelectorAll("button")) {
      const value = button.value === "all" ? n : Number(button.value);
      button.disabled = value > n;
      button.setAttribute("aria-pressed", String(value === k));
    }
    byId("groups").textContent =
      "한 시점에 " +
      c.groups +
      "묶음 · 마지막 묶음 " +
      (n - (c.groups - 1) * g) +
      "건";
    byId("direct").textContent = count(c.alone);
    byId("merged").textContent = count(c.together);
    byId("factor").textContent = ratio(c.alone, c.together);
    byId("compact").textContent =
      `전체 ${count(c.alone)} → ${count(c.together)} · ${ratio(c.alone, c.together)}`;
    byId("saved").textContent =
      c.saved === 0 ? "요청 수가 같습니다." : count(c.saved) + " 줄어듭니다.";
    byId("first").textContent =
      count(2 * n) + " → " + count(2 * c.groups) + " · " + ratio(n, c.groups);
    byId("carts").textContent = count(2 * k);
    byId("last").textContent = count(k);
    byId("items").textContent = count(c.initial);
    for (const [name, reads] of [
      ["solo", 2 * n],
      ["group", 2 * c.groups],
    ]) {
      let x = 0;
      for (const [part, value] of [
        ["public", reads],
        ["own", 3 * k],
        ["list", c.initial],
      ]) {
        const rect = byId(name + "-" + part);
        rect.setAttribute("x", String((x * 100) / c.alone));
        rect.setAttribute("width", String((value * 100) / c.alone));
        x += value;
      }
    }
    for (const [id, ceiling] of [
      ["ten", c.ten],
      ["hundred", c.hundred],
    ]) {
      const met = ceiling !== null && k <= ceiling;
      byId(id).dataset.met = String(met);
      byId(id + "-value").textContent =
        ceiling === null
          ? "현재 묶음으로 불가"
          : (met ? "충족" : "미달") +
            " · " +
            (ceiling === 0 ? "0건일 때만" : "최대 " + ceiling + "건");
    }
    byId("expression").textContent =
      `개별 2 × ${n} + 3 × ${k} + ${c.initial} = ${count(c.alone)}\n` +
      `묶음 2 × ${c.groups} + 3 × ${k} + ${c.initial} = ${count(c.together)}`;
  }

  function inspect() {
    const { fresh, reused, error, quote, note } = scenario(
      document.querySelector('input[name="moment"]:checked').value,
    );
    const rows = byId("timeline").rows;
    for (const [i, branch] of [fresh, reused].entries()) {
      const values = branch.amounts;
      const column = i + 1;
      const amounts = [
        money(values[0]),
        money(values[1]),
        branch.checked ? money(quote) : "생략",
        branch.checked ? money(values[2]) : "생략",
      ];
      for (let j = 0; j < amounts.length; j++) {
        const cell = rows[j].cells[column];
        cell.textContent = amounts[j];
        cell.classList.toggle(
          "different",
          i === 1 && amounts[j] !== rows[j].cells[1].textContent,
        );
      }
    }
    byId("fresh").textContent = fresh.shown ? "첫 기회 알림" : "알림 보류";
    byId("reused").textContent =
      error === "wrong"
        ? "오알림"
        : error === "missed"
          ? "기회 누락"
          : reused.shown
            ? "첫 기회 알림"
            : "알림 보류";
    byId("reused").classList.toggle("different", error !== "none");
    byId("reason").textContent = note;
  }
  for (const field of [total, size, eligible, catalog])
    field.addEventListener("input", recalculate);
  presets.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    eligible.value = button.value === "all" ? total.value : button.value;
    recalculate();
  });
  byId("choices").addEventListener("change", inspect);
  byId("reset").addEventListener("click", () => {
    total.value = size.value = "100";
    eligible.value = "1";
    catalog.checked = false;
    byId("normal").checked = true;
    recalculate();
    inspect();
  });
  recalculate();
  inspect();
})();
