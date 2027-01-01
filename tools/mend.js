"use strict";
// A replacement is self-contained relative to the initial public edition.
// Requiring the original prevents an unrelated SKU from entering the series.
const Mend = (() => {
  const W = typeof module === "undefined" ? When : require("./when.js");
  function check(ok) {
    if (!ok) throw Error("최초 일정, 정정 시각과 철회할 상품을 확인하세요.");
  }
  function original(text, scope) {
    check(typeof text === "string" && text.length <= 524288);
    const { created, windows } = JSON.parse(text);
    check(text === W.publish({ scope, created, windows, approved: true }));
    return { created, windows };
  }
  function review({ base, scope, created, windows }) {
    const first = original(base, scope);
    check(
      Number.isSafeInteger(created) &&
        created > first.created &&
        created < first.created + 60 * 86400,
    );
    check(Array.isArray(windows));
    if (windows.length) W.publish({ scope, created: first.created, windows, approved: true });
    const old = new Map(first.windows.map((row) => [row[0], row]));
    const current = new Set();
    let changed = 0;
    for (const [id, a, b] of windows) {
      const prior = old.get(id);
      check(prior && b > created);
      current.add(id);
      if (prior[1] !== a || prior[2] !== b) changed++;
    }
    const withdrawn = first.windows.filter(([id]) => !current.has(id)).map((row) => row[0]);
    return { series: first.created, changed, withdrawn };
  }
  function publish(input) {
    const { scope, created, windows, approved, confirmWithdrawal } = input;
    const { series, withdrawn } = review(input);
    check(approved === true && (!withdrawn.length || confirmWithdrawal === true));
    return JSON.stringify({
      v: "mend-1",
      scope: W.context(scope),
      series,
      created,
      windows,
      withdrawn,
    });
  }
  function read(text, base, scope) {
    check(typeof text === "string" && text.length <= 524288);
    const { created, windows } = JSON.parse(text);
    check(
      text === publish({ base, scope, created, windows, approved: true, confirmWithdrawal: true }),
    );
    return { created, windows };
  }
  // The host supplies remaining personal items. A cancellation removes the
  // scheduling hint only. Periodic checks remain subject to the original grant.
  function remaining({
    slots,
    budget,
    spent,
    now,
    windows,
    items,
    reserve = 0,
    preferStarts = false,
  }) {
    const candidates = slots.filter((t) => t > now);
    const own = new Set(items);
    const n = Math.min(budget - spent, candidates.length);
    check(
      Number.isSafeInteger(now) &&
        now >= 0 &&
        Number.isSafeInteger(spent) &&
        spent >= 0 &&
        spent <= budget,
    );
    if (!own.size || !n) return [];
    return W.plan({
      slots: candidates,
      budget: n,
      windows: windows.filter((row) => own.has(row[0])),
      reserve,
      preferStarts,
    }).times;
  }
  return Object.freeze({ original, review, publish, read, remaining });
})();
if (typeof module !== "undefined") module.exports = Mend;
