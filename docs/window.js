/* One seller-declared interval. The host owns any decision to recheck. */
(function (root) {
  "use strict";
  const reader = typeof module === "object" ? require("./offer.js") : root.OfferReader;
  const schema = new Set(["https://schema.org", "https://schema.org/",
    "http://schema.org", "http://schema.org/"]);
  const plain = node => node !== null && typeof node === "object" &&
    Object.getPrototypeOf(node) === Object.prototype;
  const only = (node, fields) => plain(node) && Object.keys(node).every(k => fields.includes(k));
  const productFields = ["@context", "@type", "sku", "name", "description", "url", "offers"];
  const offerFields = ["@type", "sku", "priceCurrency", "validFrom", "validThrough",
    "price", "availability", "shippingDetails", "url"];

  function get(blocks, sku, currency, observed) {
    if (!Array.isArray(blocks) || blocks.length > 32 || !["USD","KRW"].includes(currency) ||
        !Number.isSafeInteger(observed) || observed < 0) return null;
    let match = null, count = 0;
    try {
      for (const block of blocks) {
        const graph = plain(block) && Object.hasOwn(block, "@graph");
        if (graph && (!only(block, ["@context", "@graph"]) || !schema.has(block["@context"]) ||
            !Array.isArray(block["@graph"]))) return null;
        const nodes = graph ? block["@graph"] : Array.isArray(block) ? block : [block];
        if ((count += nodes.length) > 1024) return null;
        for (const p of nodes) {
          if (!only(p, productFields) || p["@type"] !== "Product" ||
              typeof p.sku !== "string" || !p.sku) return null;
          const context = graph && !Object.hasOwn(p, "@context") ? block["@context"] : p["@context"];
          if (!schema.has(context)) return null;
          if (p.sku !== sku) {
            if (p.offers?.sku === sku) return null;
            continue;
          }
          if (match || !only(p.offers, offerFields) || p.offers["@type"] !== "Offer" ||
              p.offers.priceCurrency !== currency) return null;
          const {validFrom, ...offer} = p.offers;
          const start = reader.instant(validFrom), end = reader.instant(offer.validThrough);
          if (!(observed < start && start < end)) return null;
          for (const label of [p.name, p.description, p.url, offer.url]) {
            if (label !== undefined && typeof label !== "string") return null;
          }
          if (offer.shippingDetails !== undefined &&
              !only(offer.shippingDetails, ["@type", "shippingDestination", "shippingRate"])) return null;
          // Check optional commercial fields using the existing strict reader.
          // Missing price, stock or shipping is fine for timing. Discard the quote.
          reader.inspect([{...p, "@context":context, offers:offer}], sku, validFrom, currency);
          match = {start, end};
        }
      }
      return match;
    } catch { return null; }
  }

  function extract(raw, sku, currency, observed) {
    try { return get([reader.parse(raw)], sku, currency, observed); }
    catch { return null; }
  }

  const api = {get, extract};
  if (typeof module === "object") module.exports = api;
  else root.OfferWindow = api;
})(globalThis);
