"use strict";

// Local replay of store_clock's numeric public hints, with one successful
// same-visit quote whenever a method requests one. Row numbers start at one.
const OfferAudit = (() => {
  function positive(value) {
    if (typeof value !== "string" || !/^[1-9][0-9]{0,11}$/.test(value)) {
      throw new Error("12자리 이내의 양의 정수를 입력하세요.");
    }
    return Number(value);
  }

  function parse(raw) {
    if (typeof raw !== "string") throw new Error("금액 기록이 필요합니다.");
    const lines = raw.split(/\r?\n/);
    if (lines.at(-1) === "") lines.pop();
    if (lines.length < 2 || lines.length > 240) {
      throw new Error("등록을 포함해 2~240행을 입력하세요.");
    }
    return lines.map((line) => {
      const pair = /^[ \t]*([0-9]+)[ \t]+([0-9]+)[ \t]*$/.exec(line);
      if (!pair)
        throw new Error(
          "한 행마다 공개 합계와 카트 합계를 공백으로 구분하세요.",
        );
      return [positive(pair[1]), positive(pair[2])];
    });
  }

  function run(raw, cap, budget, finalVisit) {
    const limit = positive(cap);
    const allowed = positive(budget);
    if (allowed > 100) throw new Error("카트 확인 예산은 1~100회입니다.");
    if (typeof finalVisit !== "boolean")
      throw new Error("마지막 방문 여부를 확인하세요.");
    const rows = parse(raw);
    let windows = 0,
      mismatch = 0;
    for (const [i, [shown, actual]] of rows.entries()) {
      if (shown !== actual) mismatch++;
      if (i && rows[i - 1][1] > limit && actual <= limit) windows++;
    }

    function replay(method) {
      const checks = [],
        notices = [];
      let under = null,
        disputed = null;
      for (const [i, [shown, actual]] of rows.entries()) {
        if (checks.length >= allowed || notices.length >= 2) break;
        const hint = method === "current" ? actual : shown;
        const indicated = hint <= limit;
        const crossing = under === null || indicated !== under;
        const retry =
          method === "reconcile" && disputed !== null && hint !== disputed;
        const last =
          method === "last" &&
          under === false &&
          finalVisit &&
          i === rows.length - 1;
        if (!crossing && !retry && !last) continue;

        checks.push(i + 1);
        if (under === false && actual <= limit) notices.push(i + 1);
        under = actual <= limit;
        disputed = hint !== actual ? hint : null;
      }
      // A new notice requires a confirmed above-cap visit between notices,
      // so each notice belongs to a different actual entry window.
      return { quotes: checks.length, hits: notices.length, checks, notices };
    }
    return {
      n: rows.length,
      windows,
      mismatch,
      auto: replay("auto"),
      reconcile: replay("reconcile"),
      last: replay("last"),
      current: replay("current"),
    };
  }

  return { run };
})();
if (typeof module !== "undefined") module.exports = OfferAudit;
