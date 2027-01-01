"use strict";
// Only supports the two measured, trusted WooCommerce renderings of one lab SKU.
const RoundTrip = (() => {
  const need = (x) => {
    if (!x) throw Error("unverified listing");
  };
  const amount = (n) => Number.isSafeInteger(n) && n > 0 && n <= 1000000000;
  function unit(raw, format) {
    need(typeof raw === "string" && raw.length > 0 && raw.length < 131072);
    let unit;
    if (format === "html") {
      // Require independent agreement of the marked display price and the screen-reader amount.
      need(
        raw.includes('<h1 class="product_title entry-title">Mug</h1>') &&
          raw.includes('<p class="stock in-stock">1 in stock</p>'),
      );
      const amounts = Array.from(
        raw.matchAll(/Current price is: &#8361;([0-9,]+)\./g),
      );
      const marked = Array.from(
        raw.matchAll(/<ins aria-hidden="true">([^]*?)<\/ins>/g),
      );
      need(amounts.length === 1 && marked.length === 1);
      const money = amounts[0][1];
      unit = Number(money.replaceAll(",", ""));
      need(
        money === unit.toLocaleString("en-US") &&
          marked[0][1].includes("&#8361;</span>" + money + "</bdi>"),
      );
    } else {
      need(format === "json");
      const p = JSON.parse(raw);
      need(p.sku === "Mug" && Array.isArray(p.offers) && p.offers.length === 1);
      const q = p.offers[0];
      need(
        q.priceCurrency === "KRW" &&
          q.availability === "https://schema.org/InStock",
      );
      unit = Number(q.price);
      need(q.price === String(unit));
    }
    need(amount(unit));
    return unit;
  }
  function listing(x) {
    need(
      x.sku === "Mug" &&
        x.zone === "63122" &&
        x.currency === "KRW" &&
        Number.isInteger(x.shipping) &&
        x.shipping >= 0 &&
        x.shipping < 1e7,
    );
    need(
      Number.isSafeInteger(x.rev) &&
        x.rev > 0 &&
        Number.isSafeInteger(x.until) &&
        x.until > 0,
    );
    const price = unit(x.raw, x.format);
    return {
      sku: x.sku,
      zone: x.zone,
      currency: x.currency,
      unit: price,
      shipping: x.shipping,
      total: price + x.shipping,
    };
  }
  function begin(policy, limit = 100000) {
    need(["early", "wait", "public", "cart"].includes(policy) && amount(limit));
    return { policy, limit, rev: 0, paid: 0, count: 0 };
  }
  function review(prev, x, now, consent) {
    const target = listing(x);
    need(Number.isSafeInteger(now) && now > 0 && typeof consent === "boolean");
    const policy = prev.policy;
    if (x.rev <= prev.rev) return { state: prev, status: "repeat" };
    const state = { ...prev, rev: x.rev, count: prev.count + 1 };
    const hold = (status) => ({ state, status });
    if (!consent) return hold("off");
    if (prev.paid) return hold("spent");
    if (target.total > prev.limit) return hold("high");
    if (policy === "early" || policy === "wait") {
      need(!Object.hasOwn(x, "previous"));
      if (state.count !== (policy === "early" ? 1 : 2)) return hold("skip");
    } else {
      need(
        Object.hasOwn(x, "previous") &&
          (x.previous === null || amount(x.previous)),
      );
      if (x.previous === null || x.previous <= prev.limit) return hold("same");
    }
    if (now + 1250 >= x.until) return hold("late");
    state.paid = 1;
    return {
      state,
      status: "inspect",
      request: { ...target, rev: x.rev, until: x.until, asked: now },
    };
  }
  function accept(request, answer, now, consent) {
    need(Number.isSafeInteger(now) && typeof consent === "boolean");
    if (!consent) return "off";
    if (
      !answer ||
      answer.rev !== request.rev ||
      answer.available !== true ||
      answer.status !== 201 ||
      answer.quantity !== 1 ||
      !Number.isSafeInteger(answer.at) ||
      answer.at < request.asked ||
      answer.at > now
    )
      return "reject";
    for (const k of ["sku", "zone", "currency", "unit", "shipping", "total"])
      if (answer[k] !== request[k]) return "reject";
    if (now + 1250 >= request.until) return "late";
    return "candidate";
  }
  return { unit, listing, begin, review, accept };
})();
if (typeof module !== "undefined") module.exports = RoundTrip;
