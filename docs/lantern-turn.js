// Local teaching model. Each publication method has an independent two-visit grant.
(() => {
  "use strict";
  const presets = Object.freeze({
    ab: Object.freeze({ AB: 200000 }),
    aab: Object.freeze({ AAB: 300000 }),
    rank: Object.freeze({ AB: 200000, AA: 200000 }),
    cap: Object.freeze({ AAA: 300000, BBB: 303000 }),
    aaa: Object.freeze({ AAA: 300000 }),
    already: Object.freeze({ AAA: 303000 }),
    abb: Object.freeze({ ABB: 303000 }),
    bbbb: Object.freeze({ BBBB: 396800 }),
    abbb: Object.freeze({ ABBB: 396800 }),
    rank3: Object.freeze({ ABB: 303000, BBB: 303000 }),
    rank4: Object.freeze({ ABBB: 396800, AAAA: 406800 }),
  });
  const methods = Object.freeze(["targets", "stale", "manual", "html", "json"]);

  function baskets(preset, scope, limit) {
    if (
      typeof preset !== "string" ||
      !Object.hasOwn(presets, preset) ||
      !["same", "pool"].includes(scope) ||
      ![0, 2].includes(limit)
    )
      throw new RangeError("승인한 조합과 매장 조건을 확인하세요.");
    const rows = Object.entries(presets[preset]).map(([id, cap], index) => {
      const a = id.split("A").length - 1;
      const b = id.length - a;
      const accepted =
        id.length >= 2 && (scope === "pool" || a === 0 || b === 0);
      const discounted = accepted ? Math.min(id.length, limit || id.length) : 0;
      const price = id.length * 104200;
      const total = price - 5000 * discounted;
      const reason = !accepted ? "mixed" : total > cap ? "over" : "ok";
      return Object.freeze({
        id,
        rank: index + 1,
        a,
        b,
        cap,
        price,
        total,
        discounted,
        reason,
      });
    });
    return Object.freeze({
      rows: Object.freeze(rows),
      best: rows.find((r) => r.reason === "ok") || null,
    });
  }

  function eligible(consent, original, current) {
    if (!current || consent === "targets") return false;
    if (consent === "first") return original === null;
    return original !== null && current.rank < original.rank;
  }

  function experiment({
    preset,
    consent,
    beforeScope,
    beforeLimit,
    afterScope,
    afterLimit,
    event,
  }) {
    if (
      !["first", "better", "targets"].includes(consent) ||
      !["none", "revoke", "during", "rollback", "pause"].includes(event)
    )
      throw new RangeError("허용한 알림과 확인 상황을 지정하세요.");
    const initial = baskets(preset, beforeScope, beforeLimit);
    const changed = baskets(preset, afterScope, afterLimit);
    const permitted = eligible(consent, initial.best, changed.best);

    function agent(method) {
      let visits = 0;
      return function wake() {
        const finish = (status, carts = 0, display = null) =>
          Object.freeze({
            status,
            carts,
            display,
            alerts: display === null ? 0 : 1,
            visits,
          });
        // The third invocation is a replay of a completed grant, never a new visit.
        if (visits === 2) return finish("closed");
        visits++;
        if (
          visits === 1 &&
          event === "pause" &&
          method !== "manual" &&
          method !== "stale"
        )
          return finish("paused");
        if (visits === 2 && event === "revoke") return finish("revoked");
        const notice = visits === 1 || method === "stale" ? initial : changed;
        const rule = method === "targets" ? "targets" : consent;
        if (!eligible(rule, initial.best, notice.best)) {
          if (visits === 1) return finish("unchanged");
          if (rule === "targets") return finish("targets");
          if (method === "stale" && permitted)
            return finish(
              event === "rollback" || event === "during" ? "old" : "missed",
            );
          return finish("none");
        }
        // Only one fresh, private cart can be opened, at the second visit.
        const bill = changed.rows.find((row) => row.id === notice.best.id);
        if (event === "during") return finish("during", 1);
        if (!bill || bill.reason !== "ok" || bill.total !== notice.best.total)
          return finish("mismatch", 1);
        // If the store restores the initial terms, only the manually updated
        // page still describes the temporary change. Flag that stale display.
        const finalNotice =
          event === "rollback" && method !== "manual" ? initial : notice;
        if (finalNotice !== notice) return finish("hold", 1);
        return finish(event === "rollback" ? "wrong" : "shown", 1, bill);
      };
    }
    const agents = methods.map((id) => [id, agent(id)]);
    const results = Object.freeze(
      Object.fromEntries(
        agents.map(([id, wake]) => [id, Object.freeze([wake(), wake()])]),
      ),
    );
    return Object.freeze({
      initial,
      changed,
      permitted,
      results,
      replay: () =>
        Object.fromEntries(agents.map(([id, wake]) => [id, wake()])),
    });
  }
  function costs(n) {
    if (!Number.isInteger(n) || n < 0 || n > 100)
      throw new RangeError("0~100명 사이의 정수를 선택하세요.");
    const reads = 900 + n;
    const simple = reads + 200;
    const full = reads + n * 2;
    return { reads, simple, full, saved: ((simple - full) * 100) / simple };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { presets, methods, baskets, experiment, costs };
    return;
  }

  const $ = (id) => document.getElementById(id);
  const money = (amount) => amount.toLocaleString("ko-KR") + "원";
  const verdict = { ok: "예산 이내", over: "상한 초과", mixed: "혼합 불가" };
  const descriptions = {
    paused: "공개 보류",
    unchanged: "변화 없음",
    targets: "상품 추가 없음",
    missed: "이전 공지로 놓침",
    old: "이전 공지 유지",
    none: "알림 조건 미충족",
    revoked: "철회 · 확인 중단",
    during: "카트 중 철회",
    hold: "원복 감지 · 보류",
    mismatch: "카트 불일치",
    shown: "정확한 표시",
    wrong: "오표시 · 원복 누락",
  };
  const short = (row) => row.rank + "순위 " + row.id + " · " + money(row.total);
  let run;

  function billTable(initial, changed) {
    $("bills").replaceChildren();
    for (const row of initial.rows) {
      const rank = row.rank;
      const fragment = $("template").content.cloneNode(true);
      for (const node of fragment.querySelectorAll("[data-field]"))
        node.id = node.dataset.field + "-" + rank;
      const put = (key, value) => {
        fragment.querySelector('[data-field="' + key + '"]').textContent =
          value;
      };
      put("combo", rank + "순위 " + row.id);
      put("quantity", "A " + row.a + "개 · B " + row.b + "개");
      put("plain", money(row.price));
      put("cap", "상한 " + money(row.cap));
      for (const [key, stage] of [
        ["before", initial],
        ["after", changed],
      ]) {
        const entry = stage.rows[rank - 1];
        put(key, money(entry.total));
        put(
          key + "-note",
          entry.discounted + "개 할인 · " + verdict[entry.reason],
        );
        fragment.querySelector(
          '[data-field="' + key + '"]',
        ).parentElement.dataset.best = String(stage.best === entry);
      }
      $("bills").append(fragment);
    }
  }
  function render() {
    const consent = $("consent").value;
    const event = $("event").value;
    run = experiment({
      preset: $("preset").value,
      consent,
      event,
      beforeScope: $("before-scope").value,
      beforeLimit: Number($("before-limit").value),
      afterScope: $("after-scope").value,
      afterLimit: Number($("after-limit").value),
    });
    $("before-best").textContent = run.initial.best
      ? short(run.initial.best)
      : "가능한 조합 없음";
    $("after-best").textContent = run.changed.best
      ? short(run.changed.best)
      : "가능한 조합 없음";
    const why =
      consent === "targets"
        ? "대상 상품이 그대로여서 알림 대상이 아닙니다."
        : consent === "first"
          ? run.initial.best
            ? "등록 때 이미 가능한 조합이 있었습니다."
            : "이번에도 예산에 맞는 조합이 없습니다."
          : !run.initial.best
            ? "등록 당시 비교할 순위가 없습니다."
            : "사용자가 정한 순위가 더 높아지지 않았습니다.";
    $("verdict").textContent = !run.permitted
      ? why
      : event === "revoke"
        ? "두 번째 복귀 전 동의를 철회해 카트를 확인하지 않습니다."
        : event === "during"
          ? "카트를 확인하는 도중 동의를 철회해 표시하지 않습니다."
          : event === "rollback"
            ? "카트 확인 직후 조건이 원래대로 돌아갑니다. 수동 공지는 뒤늦은 변경을 놓칩니다."
            : consent === "first"
              ? "처음 예산 안에 든 조합입니다."
              : "등록 때보다 더 선호하는 조합이 가능합니다.";
    if (event === "pause")
      $("verdict").textContent +=
        " 첫 복귀 때 자동 공지가 일시 중단돼도 처음 등록한 기준은 유지합니다.";
    billTable(run.initial, run.changed);
    for (const id of methods) {
      const [first, second] = run.results[id];
      const panel = $(id);
      panel.dataset.status = second.status;
      panel.dataset.carts = String(first.carts + second.carts);
      panel.dataset.winner = second.display?.id || "";
      panel.dataset.alerts = String(first.alerts + second.alerts);
      $(id + "-first").textContent = descriptions[first.status];
      $(id + "-second").textContent = descriptions[second.status];
      $(id + "-carts").textContent = second.carts + "회";
      $(id + "-bill").textContent = second.display
        ? short(second.display)
        : "표시 없음";
    }
    $("repeat").textContent = "";
  }
  const defaults = {
    preset: "ab",
    consent: "first",
    event: "none",
    "before-scope": "same",
    "before-limit": "2",
    "after-scope": "pool",
    "after-limit": "2",
  };
  function calculate() {
    const n = Number($("qualifying").value);
    const { reads, simple, full, saved } = costs(n);
    $("people").textContent = n + "명 / 100명";
    $("qualifying").setAttribute("aria-valuetext", n + "명");
    $("simple-reads").textContent = $("full-reads").textContent =
      reads.toLocaleString("ko-KR");
    $("simple-total").textContent = simple.toLocaleString("ko-KR");
    $("full-total").textContent = full.toLocaleString("ko-KR");
    $("full-carts").textContent = n;
    $("savings").textContent =
      n === 100
        ? "두 방식 모두 100명의 카트를 확인하므로 요청 수가 같습니다."
        : "혼합 허용과 최저액만 볼 때보다 카트를 " +
          (100 - n) +
          "회 덜 엽니다. 전체 HTTP 요청은 " +
          saved.toFixed(1) +
          "% 줄어듭니다.";
  }
  $("qualifying").addEventListener("input", calculate);
  function reset() {
    $("qualifying").value = "1";
    calculate();
    for (const [key, value] of Object.entries(defaults)) $(key).value = value;
    render();
  }
  for (const key of Object.keys(defaults))
    $(key).addEventListener("change", render);
  $("reset").addEventListener("click", reset);
  $("replay").addEventListener("click", () => {
    const results = Object.values(run.replay());
    const sum = (key) => results.reduce((n, row) => n + row[key], 0);
    $("repeat").textContent =
      "두 번의 확인이 끝났습니다. 다섯 방식 합계 · 추가 카트 " +
      sum("carts") +
      "회 · 추가 표시 " +
      sum("alerts") +
      "건";
  });
  function showCalculator() {
    if (window.location.hash === "#scale") $("scale").open = true;
  }
  window.addEventListener("hashchange", showCalculator);
  reset();
  showCalculator();
})();
