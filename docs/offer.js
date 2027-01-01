/* Restricted single-shipment Product reader, shared by the browser and Node. */
(function (root) {
  "use strict";
  const api = typeof module === "object" ? require("./audit-core.js") : root.OfferAudit;
  const {object, token, positive, parseRows} = api.input;
  const day = 86400;
  const plain = v => !!v && typeof v === "object" && Object.getPrototypeOf(v) === Object.prototype;
  const reject = code => { throw Object.assign(new Error("Unsupported offer input"), {code}); };
  const one = value => Array.isArray(value) && value.length === 1 ? value[0] : value;
  const schema = value => ["https://schema.org","https://schema.org/","http://schema.org","http://schema.org/"].includes(value);
  const fragment = value => typeof value === "string" && /^#[A-Za-z0-9_.-]{1,128}$/.test(value);
  const keys = (v, allowed) => {
    if (!plain(v) || Object.keys(v).some(k => !allowed.includes(k))) reject("terms");
  };

  function instant(text) {
    // Explicit local calendar validation before applying the UTC offset.
    const m = typeof text === "string" && /^([1-9]\d{3}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d)(?::([0-5]\d))?(Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))$/.exec(text);
    if (!m || m[3] === "-00:00") reject("time");
    const local = m[1]+":"+(m[2] ?? "00");
    const date = new Date(local + "Z");
    if (!Number.isFinite(+date) || date.toISOString().slice(0,19) !== local) reject("time");
    return Date.parse(local + m[3]) / 1000;
  }
  function currencyScope(currency) {
    if (currency === "KRW") return "KR";
    if (currency === "USD") return "US";
    reject("scope");
  }
  function money(value, currency, free = false) {
    currencyScope(currency);
    if (Number.isSafeInteger(value) && !Object.is(value,-0)) value = String(value);
    if (typeof value !== "string" || !/^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/.test(value)) reject("amount");
    const [whole, fraction = ""] = value.split(".");
    if (currency === "KRW" && /[1-9]/.test(fraction)) reject("amount");
    const digits = currency === "USD" ? whole + fraction.padEnd(2,"0") : whole;
    const units = BigInt(digits);
    if (units > BigInt(Number.MAX_SAFE_INTEGER) || (!free && !units)) reject("amount");
    return Number(units);
  }
  function major(units,currency) {
    currencyScope(currency);
    if (!Number.isSafeInteger(units) || units < 0) reject("amount");
    if (currency === "KRW") return String(units);
    const digits = String(units).padStart(3,"0");
    return digits.slice(0,-2)+"."+digits.slice(-2);
  }
  const decimals = new Set(["price","value","shipping","total","ceiling"]);
  function parse(raw) {
    try { return parseRows(raw, 16, decimals); }
    catch (e) { reject(e.code === "size" ? "size" : "json"); }
  }

  function inspect(blocks, sku, at, currency = "KRW") {
    const country = currencyScope(currency);
    if (!token(sku)) reject("sku");
    const now = instant(at);
    if (!Array.isArray(blocks) || blocks.length > 32) reject("count");
    const products = [];
    let visited = 0;
    function visit(node, context, local, child = false) {
      if (++visited > 1024) reject("count");
      if (Array.isArray(node)) {
        for (const item of node) {
          if (Array.isArray(item)) reject("shape");
          visit(item, context, local, child);
        }
        return;
      }
      if (!plain(node)) reject("shape");
      if (Object.hasOwn(node, "@context")) context = node["@context"];
      if (Object.hasOwn(node, "@graph")) {
        if (!Array.isArray(node["@graph"]) || Object.hasOwn(node, "@type")) reject("shape");
        if (child) reject("shape");
        keys(node, ["@context","@graph"]);
        visit(node["@graph"], context, local);
        return;
      }
      const kind = node["@type"];
      if (typeof kind !== "string" || (child && kind !== "Product")) reject("shape");
      if (Object.hasOwn(node,"@id")) {
        const id = node["@id"];
        if (typeof id !== "string" || !id || local.has(id)) reject("reference");
        local.set(id, node);
      }
      if (["Product","ProductGroup","OfferShippingDetails","MerchantReturnPolicy"].includes(kind) &&
          !schema(context)) reject("context");
      if (kind === "ProductGroup") {
        keys(node, ["@context","@type","@id","name","description","url","brand","audience",
          "productGroupID","pattern","material","variesBy","hasVariant","image","color","size"]);
        if ("hasVariant" in node) visit(node.hasVariant, context, local, true);
        return;
      }
      if (kind === "OfferShippingDetails" || kind === "MerchantReturnPolicy") return;
      if (kind !== "Product") {
        if (!["WebPage","WebSite","BreadcrumbList","Organization","ImageObject","Person","Brand"].includes(kind) ||
            Object.hasOwn(node,"offers") || Object.hasOwn(node,"mainEntity")) reject("shape");
        return;
      }
      if (!("sku" in node) && !("offers" in node) && typeof node.url === "string" && "isVariantOf" in node) {
        keys(node, ["@context","@type","isVariantOf","url"]);
        return;
      }
      products.push({node,local});
    }
    for (const block of blocks) visit(block, undefined, new Map());
    const found = products.filter(p => p.node.sku === sku);
    if (!products.length) return {quote:"unreadable", issues:["absent"]};
    if (found.length !== 1 || products.some(p => !token(p.node.sku))) reject("variant");
    const {node:p,local} = found[0];
    const resolve = (ref, kind) => {
      if (!object(ref, ["@id"]) || !fragment(ref["@id"])) reject("reference");
      const target = local.get(ref["@id"]);
      if (target?.["@type"] !== kind) reject("reference");
      return target;
    };
    keys(p, ["@context","@type","@id","sku","name","image","description","url","brand","mpn",
      "gtin","gtin8","gtin12","gtin13","gtin14","category","aggregateRating","review","offers",
      "color","size","isVariantOf"]);
    if ("isVariantOf" in p) resolve(p.isVariantOf,"ProductGroup");
    const o = one(p.offers);
    if (o === undefined) return {quote:"unreadable", issues:["noOffer"]};
    if (!plain(o) || o["@type"] !== "Offer") reject("offer");
    if ("priceValidUntil" in o) reject("dateOnly");
    keys(o, ["@type","@id","url","price","priceCurrency","availability","validThrough","shippingDetails","sku",
      "itemCondition","hasMerchantReturnPolicy"]);
    if ("itemCondition" in o && o.itemCondition !== "https://schema.org/NewCondition") reject("terms");
    if ("hasMerchantReturnPolicy" in o) resolve(o.hasMerchantReturnPolicy,"MerchantReturnPolicy");
    if (o.sku !== undefined && o.sku !== sku) reject("variant");
    const issues = [];
    const required = (v, code, fn) => {
      if (v === undefined) { issues.push(code); return null; }
      return fn(v);
    };
    const price = required(o.price, "price", v => money(v,currency));
    if (o.priceCurrency === undefined) issues.push("currency");
    else if (o.priceCurrency !== currency) reject("scope");
    const stock = required(o.availability, "stock", value => {
      if (value === "https://schema.org/InStock") return true;
      if (value === "https://schema.org/OutOfStock") return false;
      if (value === "https://schema.org/BackOrder") {
        issues.push("backorder");
        return false;
      }
      reject("availability");
    });
    const end = required(o.validThrough, "end", instant);
    const fee = required(one(o.shippingDetails), "shipping", s => {
      if (object(s, ["@id"])) s = resolve(s,"OfferShippingDetails");
      keys(s, ["@id","@context","@type","shippingDestination","shippingRate","deliveryTime"]);
      if (s["@type"] !== "OfferShippingDetails" || ("@context" in s && !schema(s["@context"]))) reject("route");
      const d = one(s.shippingDestination), r = s.shippingRate;
      if (!object(d, ["@type","addressCountry"]) || d["@type"] !== "DefinedRegion" ||
          d.addressCountry !== country || !object(r, ["@type","currency","value"]) ||
          r["@type"] !== "MonetaryAmount" || r.currency !== currency) reject("route");
      return money(r.value, currency, true);
    });
    const total = fee === null || price === null ? null : price + fee;
    if (total !== null && !positive(total)) reject("amount");
    const quote = issues.some(code => code !== "shipping" && code !== "backorder") ? "unreadable" :
      {sku, currency, stock, total, valid_until:Math.max(0, end - now)};
    if (end !== null && end <= now) issues.push("expired");
    return {price, shipping:fee, stock, total, end, quote, issues};
  }

  // No checkout values, watch limits or merchant HTML enter this public fragment.
  function product(sku, terms, currency = "KRW") {
    const country = currencyScope(currency);
    if (!token(sku)) reject("sku");
    if (!object(terms, ["price","shipping","stock","until"]) || typeof terms.stock !== "boolean") reject("proposal");
    instant(terms.until);
    return {
      "@context":"https://schema.org", "@type":"Product", sku,
      offers:{
        "@type":"Offer", price:major(money(terms.price,currency),currency), priceCurrency:currency,
        availability:"https://schema.org/" + (terms.stock ? "InStock" : "OutOfStock"),
        validThrough:terms.until, shippingDetails:{
          "@type":"OfferShippingDetails",
          shippingDestination:{"@type":"DefinedRegion", addressCountry:country},
          shippingRate:{"@type":"MonetaryAmount", currency, value:major(money(terms.shipping,currency,true),currency)}
        }
      }
    };
  }
  function compare(input, index = 1) {
    const fields = ["sku","at","ceiling","current","proposed","checkout"];
    if (!object(input,fields) && !object(input,[...fields,"scope"])) reject("job");
    if ("scope" in input && !["USD-US-all-in","KRW-KR-all-in"].includes(input.scope)) reject("scope");
    const currency = input.scope === "USD-US-all-in" ? "USD" : "KRW";
    const {sku, at, ceiling, current, proposed, checkout} = input;
    const now = instant(at);
    const old = current === null ? {quote:null, issues:["unknown"]} : inspect(current, sku, at,currency);
    const item = product(sku, proposed, currency);
    const next = inspect([item], sku, at,currency);
    if (next.issues.length) reject("proposal");
    let windows = null;
    if (checkout === false) windows = [];
    else if (checkout !== null) {
      if (!object(checkout, ["total","until"])) reject("ledger");
      const end = instant(checkout.until) - now;
      if (end <= 0) reject("ledger");
      windows = [{start:0, end:Math.min(day, end), total:money(checkout.total,currency)}];
    }
    const row = {id:"sku-"+index, sku, currency, ceiling:money(ceiling,currency), intent:"watch",
      until:day, revoked_at:null, windows, checks:[{at:0,before:old.quote,after:next.quote}]};
    return {row, old, next, item};
  }
  function sample() {
    const at = "2030-01-01T09:00:00+09:00", until = "2030-01-01T09:30:00+09:00";
    const proposed = {price:680000,shipping:20000,stock:true,until};
    const first = product("Q1", proposed), second = product("Q2",{...proposed, shipping:0});
    delete first.offers.shippingDetails;
    return [
      {sku:"Q1",at,ceiling:700000,current:[first],proposed,checkout:{total:700000,until}},
      {sku:"Q2",at,ceiling:700000,current:[second],proposed:{...proposed,shipping:30000},checkout:{total:710000,until}}
    ];
  }
  function sampleUS() {
    const at = "2030-01-01T09:00:00-05:00", until = "2030-01-01T09:30:00-05:00";
    const proposed = {price:"39.99",shipping:"2.99",stock:true,until};
    const first = product("A1", proposed, "USD"), second = product("A2",proposed,"USD");
    delete first.offers.validThrough;
    const terms = {at,ceiling:"42.98",scope:"USD-US-all-in"};
    return [
      {...terms,sku:"A1",current:[first],proposed,checkout:{total:"42.98",until}},
      {...terms,sku:"A2",current:[second],proposed:{...proposed,shipping:"3.00"},checkout:{total:"42.99",until}}
    ];
  }
  const reader = {parse, inspect, compare, sample, sampleUS, instant, product, major};
  if (typeof module !== "undefined" && module.exports) module.exports = reader;
  else root.OfferReader = reader;
})(globalThis);
