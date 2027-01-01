"use strict";

// A trusted host supplies a redacted checkout snapshot and the visible KRW total.
// No browser state, network, user data, order operations or notification sink.
(() => {
  const natural = (v) => Number.isSafeInteger(v) && v >= 0;
  const record = (v) => !!v && typeof v === "object" && !Array.isArray(v);

  function decide(input) {
    if (!record(input) || input.permitted !== true) return "withdrawn";
    const { start, now, until } = input;
    if (![start, now, until].every(natural) || now < start) return "recheck";
    if (now > until - 600) return "expired";
    if (now - start > 5000) return "recheck";
    const { data, same, expected, budget, total } = input;
    if (!record(data)) return "recheck";
    if (data.stockError === true) return "stock";
    const { items, count } = data;
    if (data.stockError !== false || !natural(count) || !Array.isArray(items))
      return "recheck";
    if (items.length !== 2 || count !== 3) return "quantity";
    for (const item of items) {
      if (
        !Array.isArray(item) ||
        item.length !== 4 ||
        typeof item[0] !== "string" ||
        !item[0] ||
        !natural(item[1]) ||
        !natural(item[2]) ||
        !natural(item[3])
      )
        return "recheck";
    }
    const a = items.find(([sku]) => sku === "TEA-51");
    const b = items.find(([sku]) => sku === "TEA-52");
    if (!a || !b || a[1] !== 2 || b[1] !== 1) return "quantity";
    if (same === false || data.destination === false) return "address";
    if (
      same !== true ||
      data.destination !== true ||
      data.clean !== true ||
      data.ready !== true ||
      data.free !== true ||
      data.currency !== "KRW" ||
      data.prec !== 0 ||
      data.shipping !== 0 ||
      data.fees !== 0 ||
      data.tax !== 0 ||
      typeof expected !== "string" ||
      !/^[a-z0-9]+$/.test(expected) ||
      data.code !== expected
    )
      return "recheck";
    const { gross, net, discount } = data;
    if (
      ![gross, net, budget, total].every(natural) ||
      (discount !== 10000 && discount !== 15000) ||
      a[2] < 5000 ||
      gross !== a[2] * 2 + b[2] ||
      b[2] - b[3] !== 5000 ||
      a[2] * 2 - a[3] !== discount - 5000 ||
      net !== gross - discount ||
      net !== a[3] + b[3] ||
      total !== net
    )
      return "recheck";
    return total <= budget ? "within" : "over";
  }

  const api = Object.freeze({ decide });
  if (typeof window !== "undefined") window.OfferWatchPorch = api;
  else if (typeof module === "object" && module.exports) module.exports = api;
})();
