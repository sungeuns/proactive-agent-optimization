"use strict";

// A what-if calculation for one physical item and one public fixed amount.
// No coupon code, customer, URL, storage or network is needed.
const Voucher = (() => {
  const browser = typeof module === "undefined";
  const catalog = browser ? Twin : require("./twin.js");
  const budget = browser ? Patience : require("./patience.js");
  const check = (ok) => {
    if (!ok) throw new Error("상품가, 쿠폰액, 배송료, 무료 기준과 한도를 확인하세요.");
  };
  function rules({ currency, amount, fee, threshold, ceiling }) {
    const { parse, print } = budget.money(currency);
    const d = parse(amount),
      f = parse(fee),
      t = parse(threshold),
      cap = parse(ceiling);
    check(d > 0n && t > 0n && cap > 0n);
    return (price) => {
      const p = parse(price);
      if (p < d) return null;
      const plain = p + (p < t ? f : 0n);
      const net = p - d;
      const after = net + (net < t ? f : 0n);
      const before = plain - d;
      // Free delivery for discounts in [1,p-t], paid for all larger ones.
      // Find the first feasible value on each interval. Never binary search
      // across the jump or assume the biggest coupon is the best choice.
      const target = plain <= cap ? plain - 1n : cap;
      function first(min) {
        const free = p - target > min ? p - target : min;
        if (free <= p - t) return free;
        const paid = p + f - target > min ? p + f - target : min;
        return paid > p ? null : paid;
      }
      const raised = first(d),
        low = first(1n);
      return {
        plain: print(plain),
        after: print(after),
        before: print(before),
        extra: raised === null ? null : print(raised - d),
        smallest: low === null ? null : print(low),
        lower:
          after <= target ? print(0n) : net > 0n && net < t && net <= cap ? print(t - net) : null,
        loss: after > plain,
        afterHit: after <= target,
        beforeHit: before <= target,
      };
    };
  }
  function quote(options) {
    const result = rules(options)(options.price);
    check(result);
    return result;
  }
  function audit(csv, options) {
    const evaluate = rules(options);
    const { parse, print } = budget.money(options.currency);
    const next = parse(options.threshold) - parse(options.amount);
    const shifted = next > 0n ? rules({ ...options, threshold: print(next) }) : null;
    const { total, products, reasons } = catalog.merchant(csv, options.currency, options.confirmed);
    const report = {
      total,
      checked: 0,
      skipped: 0,
      loss: 0,
      flat: 0,
      shiftedLoss: shifted ? 0 : null,
      afterHit: 0,
      beforeHit: 0,
      reasons: { ...reasons, amount: 0 },
    };
    const prices = [];
    for (const [, price] of products) {
      const row = evaluate(price);
      if (!row) {
        report.reasons.amount++;
        continue;
      }
      prices.push(parse(price));
      report.checked++;
      if (shifted && !row.loss && shifted(price).loss) report.shiftedLoss++;
      report.flat += Number(row.after === row.plain);
      for (const key of ["loss", "afterHit", "beforeHit"]) report[key] += Number(row[key]);
    }
    // For fee > discount, price p rules out thresholds in (p-d,p].
    // Sweep down once. At each conflict the entire interval above p-d
    // is infeasible, and no previously visited price can conflict again.
    const d = parse(options.amount),
      t = parse(options.threshold);
    let safe = t;
    if (report.loss) {
      prices.sort((a, b) => (a > b ? -1 : a < b ? 1 : 0));
      for (const p of prices) {
        if (p >= safe && p - d < safe) safe = p - d;
      }
    }
    report.safeThreshold = safe > 0n && prices.length ? print(safe) : null;
    report.newFree =
      report.safeThreshold === null ? null : prices.filter((p) => p - d < t && p - d >= safe).length;
    report.skipped = total - report.checked;
    return report;
  }
  // Seller-side check for a fixed coupon on one eligible public price.
  // The interval is half-open. At its right boundary shipping is still free.
  function risk({ currency, price, amount, fee, threshold }) {
    const { parse } = budget.money(currency);
    const p = parse(price),
      d = parse(amount),
      f = parse(fee),
      t = parse(threshold);
    check(p > 0n && d > 0n && t > 0n);
    return d > p ? null : f > d && p >= t && p - d < t;
  }
  return Object.freeze({ quote, audit, risk });
})();
if (typeof module !== "undefined") module.exports = Voucher;
