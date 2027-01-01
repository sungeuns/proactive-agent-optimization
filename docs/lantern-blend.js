// Local model. Only an explicit download exports the synthetic inputs.
(() => {
  "use strict";
  const catalog = Object.freeze(Array.from({ length: 20 }, (_, i) => 70 - i));
  const price = (id) => 104200 + (id - 51) * 100;
  const money = (amount) => amount.toLocaleString("ko-KR") + "원";
  function valid(order) {
    if (
      !Array.isArray(order) ||
      order.length < 2 ||
      order.length > 20 ||
      new Set(order).size !== order.length ||
      !Array.from(order).every((id) => catalog.includes(id))
    )
      throw new RangeError("서로 다른 맛을 두 개 이상 고르세요.");
  }
  function move(order, id, rank) {
    valid(order);
    if (
      !order.includes(id) ||
      !Number.isInteger(rank) ||
      rank < 1 ||
      rank > order.length
    )
      throw new RangeError("순위를 확인하세요.");
    const next = order.filter((item) => item !== id);
    next.splice(rank - 1, 0, id);
    return next;
  }
  function toggle(order, id) {
    valid(order);
    const next = order.includes(id)
      ? order.filter((item) => item !== id)
      : [...order, id];
    valid(next);
    return next;
  }
  function pair(order, i, j, limit) {
    const main = order[i],
      extra = order[j];
    const priceBefore = price(main) * 2 + price(extra);
    const discount = (limit || 3) * 5000;
    return {
      main,
      extra,
      rank: i * (order.length - 1) + j + (j < i ? 1 : 0),
      priceBefore,
      discount,
      total: priceBefore - discount,
    };
  }
  // Independent local enumeration, at most 380 possibilities. No cart calls here.
  function best(order, count, limit, budget) {
    for (let i = 0; i < order.length; i++) {
      if (order[i] >= 51 + count) continue;
      for (let j = 0; j < order.length; j++) {
        if (i === j || order[j] >= 51 + count) continue;
        const candidate = pair(order, i, j, limit);
        if (candidate.total <= budget) return candidate;
      }
    }
    return null;
  }
  function simulate({
    order,
    beforeCount,
    afterCount,
    beforeLimit,
    afterLimit,
    budget,
    event,
    approved,
  }) {
    valid(order);
    if (
      ![beforeCount, afterCount].every(
        (n) => Number.isInteger(n) && n >= 1 && n <= 20,
      ) ||
      ![beforeLimit, afterLimit].every((n) => [0, 2].includes(n)) ||
      !Number.isInteger(budget) ||
      budget < 1 ||
      budget > 999999999 ||
      !["first", "better"].includes(event) ||
      typeof approved !== "boolean"
    )
      throw new RangeError("실습 조건을 확인하세요.");
    const first = best(order, beforeCount, beforeLimit, budget);
    const last = best(order, afterCount, afterLimit, budget);
    const n = order.length;
    function check(known) {
      const quiet = (status) => ({
        status,
        carts: 0,
        shown: null,
        checked: null,
        http: approved ? 3 : 0,
      });
      if (!approved) return quiet("revoked");
      const possible = known ? first : best(order, beforeCount, 0, budget);
      const certain = known ? first : best(order, beforeCount, 2, budget);
      const candidate = known ? last : best(order, afterCount, 0, budget);
      if (!candidate) return quiet("none");
      if (event === "first" && possible)
        return quiet(certain ? "already" : "uncertain");
      if (event === "better") {
        if (!certain) return quiet(possible ? "uncertain" : "baseline");
        if (candidate.rank >= possible.rank)
          return quiet(
            candidate.rank < certain.rank ? "uncertain" : "unchanged",
          );
      }
      // A single cart confirms the actual discount. Failed budgets skip the final read.
      const checked = pair(
        order,
        order.indexOf(candidate.main),
        order.indexOf(candidate.extra),
        afterLimit,
      );
      if (checked.total > budget)
        return { status: "over", carts: 1, shown: null, checked, http: 5 };
      return { status: "shown", carts: 1, shown: checked, checked, http: 6 };
    }
    return {
      first,
      last,
      pairs: n * (n - 1),
      skuHttp: n * 3 + 3,
      groupHttp: 3 + 3,
      brief: check(false),
      html: check(true),
      json: check(true),
    };
  }
  function exportDemo(settings) {
    if (settings.approved !== true)
      throw new RangeError("모의 승인이 필요합니다.");
    simulate(settings);
    return {
      type: "offerwatch.blend.demo/1",
      order: Array.from(settings.order),
      budget: settings.budget,
      event: settings.event,
      before: { count: settings.beforeCount, limit: settings.beforeLimit },
      after: { count: settings.afterCount, limit: settings.afterLimit },
    };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { catalog, price, move, toggle, simulate, exportDemo };
    return;
  }

  const $ = (id) => document.getElementById(id);
  const sku = (id) => "TEA-" + id;
  const caption = (p) => sku(p.main) + " × 2 + " + sku(p.extra) + " × 1";
  const messages = {
    revoked: "승인 없음 · 카트와 공지를 확인하지 않습니다.",
    uncertain:
      "등록 때 이미 가능했는지 또는 순위가 올랐는지 확정할 수 없습니다.",
    none: "현재 예산에 맞는 조합이 없습니다.",
    already: "등록 당시 이미 예산을 충족했습니다.",
    baseline: "등록 때 가능했던 조합이 없어 순위 상승을 비교할 수 없습니다.",
    unchanged: "등록 때보다 선호 순위가 높아지지 않았습니다.",
    over: "카트에서 상한 초과 · 다음 조합은 확인하지 않습니다.",
    shown: "카트와 최종 공지를 확인한 뒤 한 번 표시합니다.",
  };
  let order = catalog.slice();

  function inputs() {
    const value = $("budget").value;
    return {
      order,
      budget: /^[1-9][0-9]{0,8}$/.test(value) ? Number(value) : null,
      event: $("event").value,
      approved: $("approve").checked,
      beforeCount: Number($("before-count").value),
      afterCount: Number($("after-count").value),
      beforeLimit: Number($("before-limit").value),
      afterLimit: Number($("after-limit").value),
    };
  }
  $("export").addEventListener("click", () => {
    let url;
    const link = document.createElement("a");
    try {
      const content = JSON.stringify(exportDemo(inputs()));
      url = URL.createObjectURL(
        new Blob([content], { type: "application/json" }),
      );
      link.href = url;
      link.download = "blend-demo.json";
      link.hidden = true;
      document.body.append(link);
      link.click();
      $("export-status").textContent =
        "다운로드를 요청했습니다. 저장된 파일 이름을 확인하세요.";
    } catch {
      $("export-status").textContent =
        "다운로드할 수 없습니다. 모의 승인과 입력값, 브라우저 다운로드 설정을 확인하세요.";
    } finally {
      link.remove();
      if (url) setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  });

  function render() {
    const settings = inputs();
    const ok = settings.budget !== null;
    $("export").disabled = !settings.approved || !ok;
    $("export-status").textContent = !settings.approved
      ? "모의 승인 후 내보낼 수 있습니다."
      : !ok
        ? "총예산을 확인하세요."
        : "";
    $("budget").setAttribute("aria-invalid", String(!ok));
    $("invalid").hidden = ok;
    $("dashboard").hidden = !ok;
    $("n").textContent = order.length;
    $("leaders").textContent =
      order.slice(0, 3).map(sku).join(" → ") + (order.length > 3 ? " …" : "");
    $("allowed").textContent = order.length * (order.length - 1);
    $("revoke").disabled = !$("approve").checked;
    $("sample").textContent =
      caption({ main: order[0], extra: order[1] }) + " 순서로 시작합니다.";
    if (!ok) return;
    const outcome = simulate(settings);
    for (const key of ["before", "after"]) {
      const choice = key === "before" ? outcome.first : outcome.last;
      $(key + "-best").textContent = choice
        ? choice.rank + "순위 · " + money(choice.total)
        : "가능한 조합 없음";
      $(key + "-sku").textContent = choice
        ? caption(choice)
        : "두 맛이 모두 대상이고 예산 안이어야 합니다.";
      $(key + "-total").textContent = choice
        ? money(choice.priceBefore) + " − " + money(choice.discount) + " 할인"
        : "";
    }
    for (const key of ["brief", "html", "json"]) {
      const result = outcome[key];
      const node = $(key);
      node.dataset.status = result.status;
      node.dataset.rank = result.shown ? String(result.shown.rank) : "";
      node.dataset.carts = String(result.carts);
      node.dataset.http = String(result.http);
      $(key + "-choice").textContent = result.shown
        ? result.shown.rank + "순위 · " + money(result.shown.total)
        : "표시 없음";
      $(key + "-note").textContent =
        result.status === "over"
          ? money(result.checked.total) + " · " + messages.over
          : messages[result.status];
      $(key + "-cost").textContent =
        "카트 " + result.carts + "회 · HTTP " + result.http + "회";
    }
    $("pairs").textContent = outcome.pairs;
    $("sku-http").textContent = outcome.skuHttp;
    $("group-http").textContent = outcome.groupHttp;
    $("formula").textContent =
      order.length +
      "종을 따로 보면 " +
      order.length +
      " × 3 + 3 = " +
      outcome.skuHttp +
      "회입니다. 한 공지를 함께 읽으면 3 + 3 = 6회입니다.";
  }
  function arrange() {
    const list = $("flavors");
    for (const id of [
      ...order,
      ...catalog.filter((item) => !order.includes(item)),
    ]) {
      const included = order.includes(id);
      const pick = $("rank-" + id);
      pick.replaceChildren();
      if (included) {
        for (let n = 1; n <= order.length; n++)
          pick.add(new Option(n + "순위", String(n)));
        pick.value = String(order.indexOf(id) + 1);
      } else pick.add(new Option("제외", ""));
      pick.disabled = !included;
      const button = $("exclude-" + id);
      button.disabled = included && order.length === 2;
      button.textContent = included ? "제외" : "복원";
      button.setAttribute(
        "aria-label",
        sku(id) + (included ? " 제외" : " 맨 뒤로 복원"),
      );
      const li = $("row-" + id);
      li.dataset.included = String(included);
      list.append(li);
    }
    render();
  }
  for (const id of catalog) {
    const li = document.createElement("li");
    li.id = "row-" + id;
    const name = document.createElement("b");
    name.textContent = sku(id);
    const unit = document.createElement("small");
    unit.textContent = money(price(id));
    name.append(unit);
    const pick = document.createElement("select");
    pick.id = "rank-" + id;
    pick.setAttribute("aria-label", sku(id) + " 선호 순위");
    pick.addEventListener("change", () => {
      order = move(order, id, Number(pick.value));
      $("preset").value = "custom";
      $("more").open = true;
      arrange();
      pick.focus();
    });
    const button = document.createElement("button");
    button.id = "exclude-" + id;
    button.type = "button";
    button.addEventListener("click", () => {
      const prior = order.indexOf(id);
      order = toggle(order, id);
      $("preset").value = "custom";
      arrange();
      const focus = prior < 0 ? id : order[Math.min(prior, order.length - 1)];
      $("rank-" + focus).focus();
    });
    li.append(name, pick, button);
    $("flavors").append(li);
  }
  for (let n = 1; n <= 20; n++) {
    for (const key of ["before-count", "after-count"])
      $(key).add(
        new Option(
          n + "종 · " + (n === 1 ? "51" : "51~" + (50 + n)),
          String(n),
        ),
      );
  }
  function init(preset) {
    $("preset").value = preset;
    $("event").value = preset;
    $("budget").value = preset === "first" ? "297700" : "302700";
    $("before-limit").value = "2";
    $("after-limit").value = "0";
    $("before-count").value = $("after-count").value = "20";
    order = catalog.slice();
    arrange();
  }
  function edit() {
    $("preset").value = "custom";
    render();
  }
  $("preset").addEventListener("change", () => init($("preset").value));
  $("budget").addEventListener("input", edit);
  for (const key of [
    "event",
    "before-limit",
    "after-limit",
    "before-count",
    "after-count",
  ])
    $(key).addEventListener("change", edit);
  $("approve").addEventListener("change", render);
  $("revoke").addEventListener("click", () => {
    $("approve").checked = false;
    render();
    $("approve").focus();
  });
  $("reset").addEventListener("click", () => init("first"));
  $("approve").checked = true;
  init("first");
})();
