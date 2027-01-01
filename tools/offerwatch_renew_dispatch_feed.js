"use strict";
// This is a literal product feed preflight. It neither executes HTML nor expands JSON-LD contexts.
const OfferTimes = (() => {
  const core =
    typeof module === "undefined"
      ? Dispatch
      : require("./offerwatch_renew_dispatch.js");
  const is = (o, kind) =>
    o?.["@type"] === kind ||
    (Array.isArray(o?.["@type"]) && o["@type"].includes(kind));
  function inspect(text, at) {
    if (
      typeof text !== "string" ||
      text.length > 1000000 ||
      !Number.isSafeInteger(at) ||
      at <= 0
    )
      throw Error("input");
    let data;
    try {
      data = JSON.parse(text.replace(/^\uFEFF/, ""));
    } catch {
      throw Error("json");
    }
    const products = [data]
      .flat()
      .flatMap((x) => (Array.isArray(x?.["@graph"]) ? x["@graph"] : [x]))
      .filter((x) => is(x, "Product"));
    if (!products.length || products.length > 2000) throw Error("products");
    const seen = new Set();
    const rows = products.map((p, index) => {
      const raw = p.sku,
        sku =
          typeof raw === "string" &&
          /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(raw)
            ? raw
            : null;
      const row = { index: index + 1, sku, due: null, status: "sku" };
      if (!sku) return row;
      if (seen.has(sku)) throw Error("duplicate");
      seen.add(sku);
      const offers = [p.offers].flat();
      const o = offers[0];
      if (offers.length !== 1 || !is(o, "Offer"))
        return { ...row, status: "ambiguous" };
      if (!Object.hasOwn(o, "validThrough")) {
        return { ...row, status: o.priceValidUntil ? "date" : "absent" };
      }
      if (
        typeof o.validThrough === "string" &&
        /^\d{4}-\d\d-\d\d$/.test(o.validThrough)
      )
        return { ...row, status: "date" };
      try {
        row.due = core.instant(o.validThrough);
        const from = Object.hasOwn(o, "validFrom")
          ? core.instant(o.validFrom)
          : null;
        if (from !== null && from >= row.due) throw Error();
        row.status =
          row.due <= at
            ? "expired"
            : from !== null && from > at
              ? "future"
              : "timed";
      } catch {
        return { ...row, due: null, status: "invalid" };
      }
      return row;
    });
    const summary = {};
    for (const r of rows) summary[r.status] = (summary[r.status] || 0) + 1;
    const order = rows
      .filter((r) => r.status === "timed")
      .sort((a, b) => a.due - b.due)
      .map((r) => ({ sku: r.sku, until: new Date(r.due).toISOString() }));
    return { at, products: rows.length, summary, order, rows };
  }
  return { inspect };
})();
if (typeof module !== "undefined") module.exports = OfferTimes;
