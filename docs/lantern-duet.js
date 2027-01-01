// Independent, deterministic one-cart simulations. No live orders or delivery.
(() => {
  "use strict";
  const presets = Object.freeze({
    pair: Object.freeze({ AB: 200000, AA: 200000, BB: 200000 }),
    triple: Object.freeze({ ABB: 303000, BBB: 303000, AAA: 303000 }),
    cap: Object.freeze({ AAA: 300000, BBB: 303000 }),
    both: Object.freeze({ AAB: 300000, AAA: 303000, BBB: 303000 }),
    single: Object.freeze({ A: 200000 }),
    mixed: Object.freeze({ AB: 200000 }),
    over: Object.freeze({ AAA: 300000, BBB: 300000 }),
  });
  const scopes = ["same", "pool"];
  const limits = ["2", "all"];
  const unitPrice = 104200;
  const discountPerUnit = 5000;
  const money = (value) => value.toLocaleString("ko-KR") + "원";

  function rules(scope, limit) {
    if (!scopes.includes(scope) || !limits.includes(limit))
      throw new RangeError("혼합 조건과 할인 개수를 확인하세요.");
  }
  function quote(combo, scope, limit) {
    rules(scope, limit);
    if (
      typeof combo !== "string" ||
      combo.length < 1 ||
      combo.length > 4 ||
      !/^A*B*$/.test(combo)
    )
      throw new RangeError("A와 B를 합쳐 1~4개까지 계산할 수 있습니다.");
    const count = combo.length;
    const a = combo.split("A").length - 1;
    const b = count - a;
    const rejected =
      count < 2 ? "short" : scope === "same" && a > 0 && b > 0 ? "mixed" : null;
    const discounted = rejected
      ? 0
      : limit === "2"
        ? Math.min(count, 2)
        : count;
    const price = count * unitPrice;
    const discount = discounted * discountPerUnit;
    return {
      a,
      b,
      count,
      rejected,
      discounted,
      price,
      discount,
      total: price - discount,
    };
  }
  // The seller's illustrative quantities are fixed, independent of private choices.
  function publicNotice(scope, limit) {
    const mixed = scope === "pool";
    const example = quote(mixed ? "ABB" : "BBB", scope, limit);
    const quantity = mixed ? "A 1개와 B 2개" : "B 3개";
    return [
      "A(TEA-51)와 B(TEA-52)의 정상가는 각각 개당 " +
        money(unitPrice) +
        "입니다. 한국 내 배송비는 무료입니다.",
      mixed
        ? "쿠폰을 쓰려면 대상 상품을 총 2개 이상 담아 주세요. A와 B를 섞어도 되고 한 종류만 담아도 됩니다."
        : "쿠폰을 쓰려면 A 또는 B 한 종류만 총 2개 이상 담아 주세요. 두 종류를 섞으면 쿠폰 전체가 적용되지 않습니다.",
      limit === "2"
        ? "장바구니당 최대 2개까지 개당 " +
          money(discountPerUnit) +
          "씩 할인합니다. 추가 수량은 정상가입니다."
        : "장바구니당 할인 수량 제한 없이 대상 상품을 모두 개당 " +
          money(discountPerUnit) +
          "씩 할인합니다.",
      "예를 들어 " +
        quantity +
        "를 담으면 " +
        example.discounted +
        "개에 총 " +
        money(example.discount) +
        "이 할인돼 배송 포함 " +
        money(example.total) +
        "입니다.",
    ].join("\n");
  }

  async function copyNotice(field, status, write) {
    const text = field.value;
    try {
      await write(text);
      if (field.value === text)
        status.textContent = "공지 초안을 복사했습니다.";
    } catch {
      if (field.value !== text) return;
      field.focus();
      field.select();
      status.textContent =
        "자동 복사를 사용할 수 없습니다. 위 문구를 선택한 뒤 기기의 복사 기능을 사용하세요.";
    }
  }
  function validate(preset, order) {
    if (typeof preset !== "string" || !Object.hasOwn(presets, preset))
      throw new RangeError("예시를 확인하세요.");
    const allowed = Object.keys(presets[preset]);
    if (
      !Array.isArray(order) ||
      order.length !== allowed.length ||
      !allowed.every((id) => order.includes(id))
    )
      throw new RangeError("허용된 조합의 순서만 바꿀 수 있습니다.");
  }
  function swap(preset, order, rank, combo) {
    validate(preset, order);
    if (
      !Number.isInteger(rank) ||
      rank < 1 ||
      rank > order.length ||
      !order.includes(combo)
    )
      throw new RangeError("순위와 조합을 확인하세요.");
    const result = order.slice();
    const prior = result.indexOf(combo);
    [result[prior], result[rank - 1]] = [result[rank - 1], result[prior]];
    return result;
  }
  function compare({ preset, order, scope, limit, consent }) {
    validate(preset, order);
    rules(scope, limit);
    if (typeof consent !== "boolean")
      throw new RangeError("확인 권한을 지정하세요.");
    const caps = presets[preset];
    const rows = order.map((combo, index) => {
      const bill = quote(combo, scope, limit);
      const cap = caps[combo];
      const reason = bill.rejected || (bill.total > cap ? "over" : "ok");
      return { combo, rank: index + 1, cap, ...bill, reason };
    });
    // Pick using only published terms. Consult the actual basket once, then stop.
    function attempt(possibleScopes, possibleLimits) {
      const idle = { checked: null, winner: null, carts: 0 };
      if (!consent) return { ...idle, status: "revoked" };
      const combo = order.find((id) =>
        possibleScopes.some((s) =>
          possibleLimits.some((l) => {
            const bill = quote(id, s, l);
            return !bill.rejected && bill.total <= caps[id];
          }),
        ),
      );
      if (!combo) return { ...idle, status: "none" };
      const row = rows.find((item) => item.combo === combo);
      return {
        checked: combo,
        winner: row.reason === "ok" ? combo : null,
        carts: 1,
        status: row.reason,
      };
    }
    return {
      rows,
      notice: publicNotice(scope, limit),
      brief: attempt(scopes, limits),
      mix: attempt([scope], limits),
      detail: attempt([scope], [limit]),
    };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      presets,
      quote,
      swap,
      compare,
      publicNotice,
      copyNotice,
    };
    return;
  }

  const $ = (id) => document.getElementById(id);
  const reasons = {
    short: "최소 수량 미달",
    mixed: "혼합 불가",
    over: "상한 초과",
    ok: "조건 충족",
  };
  let order = [];

  function card(id, result) {
    const outcome = result[id];
    const element = $(id);
    element.dataset.checked = outcome.checked || "";
    element.dataset.winner = outcome.winner || "";
    element.dataset.carts = String(outcome.carts);
    element.dataset.status = outcome.status;
    $(id + "-count").textContent = "카트 " + outcome.carts + "회";
    $(id + "-choice").textContent =
      outcome.winner ||
      (outcome.status === "revoked" ? "권한 없음" : "선택 없음");
    const row = result.rows.find((r) => r.combo === outcome.checked);
    let detail;
    if (!row)
      detail =
        outcome.status === "revoked"
          ? "허용을 끄면 카트를 확인하지 않습니다."
          : "조건을 충족할 가능성이 있는 조합이 없습니다.";
    else if (outcome.winner)
      detail =
        row.rank + "순위 · " + row.discounted + "개 할인 · " + money(row.total);
    else {
      const cause = row.rejected
        ? "혼합 불가로 쿠폰 거절"
        : money(row.total) +
          "으로 상한 " +
          money(row.total - row.cap) +
          " 초과";
      detail = row.rank + "순위 " + row.combo + " 확인 · " + cause;
    }
    $(id + "-note").textContent = detail;
  }
  function render() {
    const result = compare({
      preset: $("preset").value,
      order,
      scope: $("scope").value,
      limit: $("limit").value,
      consent: $("consent").checked,
    });
    for (const id of ["brief", "mix", "detail"]) card(id, result);
    if ($("notice").value !== result.notice) {
      $("notice").value = result.notice;
      $("copy-status").textContent = "";
    }
    for (const row of result.rows) {
      const { rank, combo } = row;
      $("pick-" + rank).value = combo;
      const put = (field, value) => {
        $(field + "-" + rank).textContent = value;
      };
      const item = $("row-" + rank);
      item.dataset.selected = String(combo === result.detail.winner);
      item.dataset.combo = combo;
      const units = $("units-" + rank);
      units.replaceChildren();
      for (const letter of combo) {
        const token = document.createElement("span");
        token.textContent = letter;
        token.className = "unit " + letter;
        units.append(token);
      }
      put("quantity", "A " + row.a + "개 · B " + row.b + "개");
      put("cap", money(row.cap));
      put("plain", money(row.price));
      put("discounted", row.discounted + "개 할인");
      put("amount", money(row.discount));
      put("total", money(row.total));
      put("why", row.rejected ? "쿠폰 미적용" : "쿠폰 적용");
      put(
        "verdict",
        combo === result.detail.winner ? "첫 적격" : reasons[row.reason],
      );
      $("verdict-" + rank).dataset.pass = String(row.reason === "ok");
    }
  }

  function choosePreset() {
    const preset = $("preset").value;
    order = Object.keys(presets[preset]);
    $("items").replaceChildren();
    for (let rank = 1; rank <= order.length; rank++) {
      const fragment = $("example-row").content.cloneNode(true);
      for (const node of fragment.querySelectorAll("[data-field]"))
        node.id = node.dataset.field + "-" + rank;
      const pick = fragment.querySelector("select");
      fragment.querySelector(".rank").textContent = rank + "순위";
      for (const combo of order) pick.add(new Option(combo, combo));
      pick.disabled = order.length === 1;
      pick.addEventListener("change", () => {
        order = swap(preset, order, rank, pick.value);
        render();
      });
      $("items").append(fragment);
    }
    render();
  }
  function reset() {
    $("scope").value = "pool";
    $("limit").value = "2";
    $("preset").value = "both";
    $("consent").checked = true;
    choosePreset();
  }
  for (const id of ["scope", "limit", "consent"])
    $(id).addEventListener("change", render);
  $("preset").addEventListener("change", choosePreset);
  $("copy-notice").addEventListener("click", () =>
    copyNotice($("notice"), $("copy-status"), (text) =>
      navigator.clipboard.writeText(text),
    ),
  );
  $("reset").addEventListener("click", reset);
  reset();
})();
