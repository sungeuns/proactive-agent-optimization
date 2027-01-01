"use strict";

// One unit, one currency and no discounts outside the observed price.
// A floor must be unavoidable. Even a plausible estimate can hide a real offer.
const Patience = (() => {
  const catalog = typeof module === "undefined" ? Twin : require("./twin.js");
  const check = (ok) => {
    if (!ok) throw new Error("등록 행 번호, 통화, 총액 상한과 최소 비용을 확인하세요.");
  };
  const decimals = (currency) => {
    check(["KRW", "JPY", "USD", "EUR", "MYR"].includes(currency));
    return currency === "KRW" || currency === "JPY" ? 0 : 2;
  };
  function minor(raw, places) {
    check(typeof raw === "string");
    const m = /^(0|[1-9]\d{0,14})(?:\.(\d{1,2}))?$/.exec(raw);
    check(m);
    const fraction = (m[2] || "").padEnd(2, "0");
    check(places === 2 || fraction === "00");
    return BigInt(m[1] + (places ? fraction : ""));
  }
  function display(value, places) {
    if (!places) return String(value);
    const s = String(value).padStart(3, "0");
    return s.slice(0, -2) + "." + s.slice(-2);
  }
  function rule(currency, { ceiling, minFee = "0" }) {
    const d = decimals(currency),
      cap = minor(ceiling, d),
      fee = minor(minFee, d);
    check(cap > 0n && fee < cap);
    function amount(price) {
      const n = minor(price, d);
      check(n > 0n);
      return n;
    }
    const permits = (price) => amount(price) + fee <= cap;
    // Both values bound the same total of unavoidable extras. Never add the two.
    const permitsAt = (price, currentFloor) =>
      permits(price) && amount(price) + minor(currentFloor, d) <= cap;
    const minimum = (price) => display(amount(price) + fee, d);
    function minimumAt(price, currentFloor) {
      const other = minor(currentFloor, d);
      return display(amount(price) + (fee > other ? fee : other), d);
    }
    // Call only with a fresh quote for the exact authorized option. A lower
    // actual fee indicates the configured floor was wrong. Never invent one.
    function verify(price, quote) {
      try {
        const sale = amount(price);
        if (
          quote.currency !== currency ||
          quote.quantity !== 1 ||
          quote.available !== true ||
          amount(quote.price) !== sale
        )
          return false;
        const extra = minor(quote.extra, d),
          total = amount(quote.total);
        return total === sale + extra && total <= cap;
      } catch {
        return false;
      }
    }
    return Object.freeze({
      permits,
      permitsAt,
      minimum,
      minimumAt,
      verify,
      ceiling: display(cap, d),
      minFee: display(fee, d),
    });
  }
  function preview(before, after, currency, config) {
    check(
      config &&
        Array.isArray(config.approved) &&
        config.approved.length >= 1 &&
        config.approved.length <= 20,
    );
    const { approved } = config;
    check(new Set(approved).size === approved.length);
    const bound = rule(currency, config);
    const baseline = catalog.compare(before, before, currency);
    const allowed = new Set(baseline.rows.filter((r) => r.kind === "same").map((r) => r.before));
    const current = new Map(catalog.compare(before, after, currency).rows.map((r) => [r.before, r]));
    const result = { eligible: approved.length, recheck: 0, over: 0, other: 0, rows: [] };
    for (const id of approved) {
      check(Number.isSafeInteger(id) && allowed.has(id) && current.has(id));
      const r = current.get(id);
      const drop = r.kind === "sale" || r.kind === "drop";
      const kind = drop ? (bound.permits(r.to) ? "recheck" : "over") : "other";
      result[kind]++;
      result.rows.push({
        before: id,
        after: r.kind === "identity" ? null : r.after,
        to: drop ? r.to : null,
        minimum: drop ? bound.minimum(r.to) : null,
        kind,
      });
    }
    return result;
  }
  function money(currency) {
    const places = decimals(currency);
    return Object.freeze({
      parse: (raw) => minor(raw, places),
      print: (value) => display(value, places),
    });
  }
  return Object.freeze({ rule, preview, money });
})();
if (typeof module !== "undefined") module.exports = Patience;
