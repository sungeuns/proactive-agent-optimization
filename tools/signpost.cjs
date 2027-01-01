"use strict";

// Local Prices trial only. The caller supplies an independently chosen watch
// and the attribute maps of <head> links. This adapter never fetches or enrolls.
(() => {
  const origin = "http://offerwatch.invalid";
  const roots = [
    origin + "/index.php?rest_route=/offerwatch/v1/",
    origin + "/wp-json/offerwatch/v1/",
  ];
  const common = [
    "rel",
    "type",
    "href",
    "data-offerwatch",
    "data-coverage",
    "data-prices",
    "data-until",
  ];
  const description = {
    format: "offerwatch-signpost-1",
    mode: "snapshot",
    method: "GET",
    representation: "ow-lab/1",
    market: "lab-kr",
    currency: "KRW",
    quote: "separate",
  };
  const natural = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const product = (id) => natural(id) && id >= 1 && id <= 1e12;
  const skuCode = (x) => typeof x === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(x);

  function dataField(record, key) {
    const field = Object.getOwnPropertyDescriptor(record, key);
    return field?.enumerable && Object.hasOwn(field, "value");
  }
  function record(obj, keys) {
    if (!obj || typeof obj !== "object" || Object.getPrototypeOf(obj) !== Object.prototype)
      return false;
    const names = Reflect.ownKeys(obj);
    return keys
      ? names.length === keys.length && keys.every((k) => dataField(obj, k))
      : names.every(
          (k) => typeof k === "string" && dataField(obj, k) && typeof obj[k] === "string",
        );
  }
  function list(array, length) {
    if (
      !Array.isArray(array) ||
      array.length !== length ||
      Reflect.ownKeys(array).length !== length + 1
    )
      return false;
    for (let i = 0; i < length; i++) if (!dataField(array, i)) return false;
    return true;
  }

  // Keep the grant-free discovery result bound to the original watch, even if
  // callers copy or edit JSON. Re-discover after a reload or a realm change.
  const issued = new WeakMap();
  const current = (plan, now) =>
    natural(now) && issued.has(plan) && issued.get(plan) <= now && now < plan.until;

  function identity(watch) {
    if (!record(watch, ["origin", "id", "sku"])) return null;
    const { id, sku } = watch;
    if (watch.origin !== origin || !product(id) || !skuCode(sku)) return null;
    return { origin, id, sku };
  }

  function issue(item, href, endpoint, until, coverage, now) {
    const plan = Object.freeze({ ...item, href, endpoint, until, coverage });
    issued.set(plan, now);
    return plan;
  }

  // A store endpoint can be reused, but product membership never transfers.
  function reuse(plan, watch, now) {
    if (!current(plan, now)) return null;
    const item = identity(watch);
    if (!item || item.id === plan.id || item.sku.toLowerCase() === plan.sku.toLowerCase())
      return null;
    return issue(item, plan.href, plan.endpoint, plan.until, "store", now);
  }

  function discover(watch, links, now) {
    const item = identity(watch);
    if (!natural(now) || !item || !list(links, links?.length)) return null;
    const { id, sku } = item;
    let link;
    for (let i = 0; i < links.length; i++) {
      const candidate = links[i];
      if (!record(candidate)) return null;
      if (!Object.hasOwn(candidate, "data-offerwatch")) continue;
      if (link) return null;
      link = candidate;
    }
    if (!link) return null;
    const coverage = link["data-coverage"];
    if (coverage !== "item" && coverage !== "store") return null;
    const fields = coverage === "item" ? [...common, "data-id", "data-sku"] : common;
    if (
      !record(link, fields) ||
      link["data-offerwatch"] !== "v1" ||
      link.rel !== "service-desc" ||
      link.type !== "application/json"
    )
      return null;
    if (coverage === "item" && (link["data-id"] !== String(id) || link["data-sku"] !== sku))
      return null;
    const href = link.href,
      endpoint = link["data-prices"];
    // Literal matching also rejects redirects encoded as extra query fields,
    // URL credentials, alternate ports and path normalization tricks.
    if (!roots.some((root) => href === root + "signpost" && endpoint === root + "prices"))
      return null;
    const until = Number(link["data-until"]);
    if (
      !natural(until) ||
      String(until) !== link["data-until"] ||
      until <= now ||
      until - now > 1800
    )
      return null;
    return issue(item, href, endpoint, until, coverage, now);
  }

  function verify(plan, doc, now) {
    if (!current(plan, now)) return false;
    const expected = { ...description, endpoint: plan.endpoint, until: plan.until };
    return (
      record(doc, Object.keys(expected)) &&
      Object.keys(expected).every((key) => doc[key] === expected[key])
    );
  }

  function pick(plan, snapshot, now) {
    if (
      !current(plan, now) ||
      !record(snapshot, ["format", "currency", "market", "observed", "until", "items"])
    )
      return null;
    const { format, currency, market, observed, until, items } = snapshot;
    if (
      format !== description.representation ||
      currency !== description.currency ||
      market !== description.market ||
      !natural(observed) ||
      !natural(until) ||
      observed > now ||
      now >= until ||
      until > plan.until ||
      until - observed > 30 ||
      !Array.isArray(items) ||
      items.length < 1 ||
      items.length > 100 ||
      !list(items, items.length)
    )
      return null;
    const seen = new Set();
    let previous = 0,
      match = null;
    // The PHP snapshot is a complete, ascending, case-insensitively unique
    // selection. Validate all rows even when an early match exists.
    for (let i = 0; i < items.length; i++) {
      const row = items[i];
      if (!list(row, 4)) return null;
      const [id, sku, unit, available] = row;
      if (
        !product(id) ||
        id <= previous ||
        !skuCode(sku) ||
        seen.has(sku.toLowerCase()) ||
        !natural(unit) ||
        unit < 1 ||
        unit >= 1e12 ||
        !natural(available) ||
        available > 1
      )
        return null;
      previous = id;
      seen.add(sku.toLowerCase());
      if (id === plan.id && sku === plan.sku && available === 1)
        match = { id, sku, unit, quote: "separate" };
    }
    return match;
  }

  // Public operations fail closed even on non-JSON objects supplied by callers.
  const guard =
    (fn, fallback) =>
    (...args) => {
      try {
        return fn(...args);
      } catch {
        return fallback;
      }
    };
  const api = Object.freeze({
    discover: guard(discover, null),
    reuse: guard(reuse, null),
    verify: guard(verify, false),
    pick: guard(pick, null),
  });
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.Signpost = api;
})();
