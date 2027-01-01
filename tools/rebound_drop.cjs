"use strict";
// One product, scope and cohort. References predate every scheduled tick.
// No references are used as observations in the two-low history.
(() => {
  const money = (x) => Number.isSafeInteger(x) && x >= 0 && x < 1e12 && !Object.is(x, -0);
  function check(ok) {
    if (!ok) throw Error("금액, 기준 가격 목록과 할인 조건을 확인하세요.");
  }

  function highest(references, program) {
    check(program === "all" || program === "strict" || program === "five");
    check(Array.isArray(references) && references.length <= 100000);
    let max = null;
    for (let i = 0; i < references.length; i++) {
      const x = references[i];
      if (x === null) continue;
      check(money(x));
      if (max === null || x > max) max = x;
    }
    return max;
  }

  function ceiling(price, program) {
    if (price === null || program === "all") return Infinity;
    return program === "strict" || price === 0 ? price - 1 : Math.floor((price * 95) / 100);
  }

  // Seller side. The ceiling applies uniformly, including the first two
  // observations. A higher rejected price cannot dominate a retained price.
  function schedule(totals, references, program) {
    check(Array.isArray(totals) && totals.length <= 100000);
    const upper = ceiling(highest(references, program), program);
    const sent = [];
    let first = Infinity,
      second = Infinity;
    for (let i = 0; i < totals.length; i++) {
      const x = totals[i];
      if (x === null) continue;
      check(money(x));
      if (x > upper || x >= second) continue;
      sent.push(i);
      if (x < first) {
        second = first;
        first = x;
      } else {
        second = x;
      }
    }
    return sent;
  }

  // Device only. Keep both the private anchor and the effective cap local.
  function choose(references, program, anchor, cap) {
    const max = highest(references, program);
    check((anchor === null || money(anchor)) && money(cap));
    if (program === "all" || max === null || anchor === null || !references.includes(anchor))
      return "all";
    return cap <= ceiling(anchor, program) ? program : "all";
  }

  const api = Object.freeze({ schedule, choose });
  if (typeof module === "undefined" || !module.exports) {
    globalThis.OfferWatchDrop = api;
    return;
  }
  module.exports = api;
})();
