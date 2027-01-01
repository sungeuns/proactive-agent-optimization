/* Local shadow comparison only. No transmission, cart writes, or delivery. */
"use strict";
const OfferWatchFloor = (() => {
  const header =
    "count,cap_krw,item_krw,ship_krw,actual_krw,scope,age_ms,valid_ms";
  const scopes = new Set([
    "fixed",
    "estimate",
    "changed",
    "private",
    "unknown",
  ]);
  const isAmount = (x) => Number.isSafeInteger(x) && x >= 0 && x <= 1e9;
  function check(ok) {
    if (!ok) throw new TypeError("열 이름, 범위와 정수 형식을 확인하세요.");
  }
  function decision({ cap, item, shipping, scope, age, ttl }) {
    check(
      [cap, item, age, ttl].every(isAmount) &&
        item > 0 &&
        scopes.has(scope) &&
        (shipping === null || isAmount(shipping)),
    );
    if (
      shipping === null ||
      scope === "unknown" ||
      scope === "private" ||
      scope === "changed" ||
      age >= ttl
    )
      return "check";
    if (item + shipping <= cap) return "check";
    return scope === "fixed" ? "shadowSkip" : "shadowDelay";
  }
  function rows(csv) {
    check(typeof csv === "string" && csv.length <= 1000000);
    const lines = csv
      .replace(/^\ufeff/, "")
      .replace(/\r\n/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    check(
      lines.shift() === header && lines.length > 0 && lines.length <= 10000,
    );
    const amount = (s) => {
      check(/^(0|[1-9][0-9]{0,9})$/.test(s) && isAmount(+s));
      return +s;
    };
    return lines.map((line, i) => {
      try {
        const cols = line.split(",");
        check(cols.length === 8);
        const [n, c, p, s, x, scope, a, t] = cols;
        const r = {
          count: amount(n),
          cap: amount(c),
          item: amount(p),
          shipping: s === "?" ? null : amount(s),
          actual: x === "?" ? null : amount(x),
          scope,
          age: amount(a),
          ttl: amount(t),
        };
        check(r.count > 0 && r.count <= 1e6 && r.cap >= r.item);
        decision(r);
        return r;
      } catch {
        throw new TypeError(
          i + 2 + "행의 조건을 확인하세요. 예산은 상품가 이상이어야 합니다.",
        );
      }
    });
  }
  function audit(csv) {
    const r = {
      requests: 0,
      remain: 0,
      delayed: 0,
      skipped: 0,
      qualified: 0,
      lost: 0,
      unknown: 0,
      unchecked: 0,
      violations: 0,
      stale: 0,
    };
    for (const row of rows(csv)) {
      const { count, cap, actual, item, shipping, age, ttl, scope } = row;
      const k = decision(row),
        skip = k === "shadowSkip";
      r.requests += count;
      if (age >= ttl || scope === "changed") r.stale += count;
      if (skip) r.skipped += count;
      else r.remain += count;
      if (k === "shadowDelay") r.delayed += count;
      if (actual === null) {
        r.unknown += count;
        if (skip) r.unchecked += count;
      } else {
        if (actual <= cap) {
          r.qualified += count;
          if (skip) r.lost += count;
        }
        if (
          scope === "fixed" &&
          shipping !== null &&
          age < ttl &&
          item + shipping > actual
        )
          r.violations += count;
      }
    }
    const target = (f) =>
      r.qualified > 0 &&
      r.unknown === 0 &&
      r.violations === 0 &&
      r.remain * f <= r.requests;
    return {
      ...r,
      ten: target(10),
      hundred: target(100),
      status:
        r.violations > 0
          ? "stop"
          : r.unknown > 0 || r.qualified === 0
            ? "incomplete"
            : "observed",
    };
  }
  // Experimental local replay for a cohort of 2,000. No scheduler or network I/O.
  function slot(row, index, stagger = true) {
    check(
      Number.isSafeInteger(index) &&
        index >= 0 &&
        index < 2000 &&
        typeof stagger === "boolean",
    );
    const ordinary = Math.floor((391 * index) / 1999);
    if (
      decision(row) === "check" &&
      (row.shipping === null ||
        row.age >= row.ttl ||
        !["fixed", "estimate"].includes(row.scope))
    )
      return 100 + ordinary;
    const gap = Math.max(0, row.item + row.shipping - row.cap);
    if (stagger && gap * 100 > row.item) return 492 + ordinary;
    let tier = 0;
    while (tier < 13 && gap >= 2 ** tier) tier++;
    return 100 + tier * 28 + (index % 28);
  }
  return { header, decision, audit, slot };
})();
if (typeof module === "object" && module.exports)
  module.exports = OfferWatchFloor;
