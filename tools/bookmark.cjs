"use strict";
// A saved item is a candidate for review, never permission to send a notification.
// All operations are local. A network adapter must independently authorize its origin.
(() => {
  const keys = ["origin", "root", "url", "id", "sku"];
  const fields =
    "id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder";
  const idOK = (x) => Number.isSafeInteger(x) && x > 0 && x <= 1e12;
  const skuOK = (x) =>
    typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(x);
  const valid = (b) => {
    if (!b) throw Error("unsupported input");
  };
  const one = (xs) => {
    valid(xs.length === 1);
    return xs[0];
  };
  const record = (x, names) =>
    x &&
    typeof x === "object" &&
    Object.getPrototypeOf(x) === Object.prototype &&
    (!names || Reflect.ownKeys(x).length === names.length) &&
    (names || Object.keys(x)).every(
      (k) =>
        Object.getOwnPropertyDescriptor(x, k)?.enumerable &&
        Object.hasOwn(Object.getOwnPropertyDescriptor(x, k), "value"),
    );
  // JSON.parse alone silently discards the first occurrence of a repeated key.
  function parse(s) {
    valid(typeof s === "string" && s.length <= 2000000);
    const data = JSON.parse(s);
    const stack = [];
    for (const [t] of s.matchAll(/"(?:[^"\\]|\\.)*"\s*:?|[\[\]{}]/g)) {
      if (t === "{" || t === "[") {
        valid(stack.length < 32);
        stack.push(t === "{" ? new Set() : null);
      } else if (t === "}" || t === "]") stack.pop();
      else if (t.endsWith(":")) {
        const key = JSON.parse(t.slice(0, -1)),
          seen = stack.at(-1);
        valid(!seen.has(key));
        seen.add(key);
      }
    }
    return data;
  }
  function canonical(value) {
    valid(typeof value === "string" && value.length <= 1400);
    const u = new URL(value);
    valid(
      u.protocol === "https:" &&
        u.href === value &&
        value.startsWith(u.origin + "/") &&
        !u.port &&
        /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*$/.test(
          u.hostname,
        ),
    );
    const parts = value.slice(u.origin.length);
    valid(
      /^\/\?product=[a-zA-Z0-9%_-]+$/.test(parts) ||
        /^\/(?:[a-zA-Z0-9%_-]+\/)*[a-zA-Z0-9%_-]+\/?$/.test(parts),
    );
    const decoded = decodeURIComponent(parts);
    valid(
      !/%[0-7][0-9a-f]/i.test(parts) &&
        /^[a-zA-Z0-9가-힣_/?=-]+$/.test(decoded),
    );
    return value.replace(/%[a-f\d]{2}/gi, (t) => t.toUpperCase());
  }
  function card(item) {
    valid(record(item, keys));
    const { origin, root, url, id, sku } = item;
    valid(
      typeof origin === "string" &&
        new URL(canonical(url)).origin === origin &&
        [origin + "/wp-json/", origin + "/index.php?rest_route=/"].includes(
          root,
        ),
    );
    valid(idOK(id) && skuOK(sku) && sku !== "0" && sku !== String(id));
    return { origin, root, url, id, sku };
  }
  function capture(doc, url) {
    try {
      const page = canonical(url),
        origin = new URL(page).origin;
      const only = (s) => one(doc.querySelectorAll(s));
      const link = (s) => only("head link" + s).getAttribute("href");
      const root = link('[rel="https://api.w.org/"]');
      valid(canonical(link('[rel="canonical"]')) === page);
      const button = only('button[name="add-to-cart"]');
      const id = Number(button.value);
      valid(
        button.value === String(id) &&
          doc.body.classList.contains("single-product") &&
          one(
            [...doc.body.classList].filter((x) => x.startsWith("postid-")),
          ) ===
            "postid-" + id,
      );
      valid(
        link('[rel="shortlink"]') === origin + "/?p=" + id &&
          link('[rel="alternate"][type="application/json"]') ===
            root + "wp/v2/product/" + id,
      );
      valid(
        !doc.querySelector(
          "form.variations_form, input[name=variation_id],select[name^=attribute_]",
        ),
      );
      const sku = only(".sku").textContent.trim();
      const products = [];
      function scan(node) {
        if (Array.isArray(node)) return node.forEach(scan);
        if (!node || typeof node !== "object") return;
        if (node["@type"] === "Product") products.push(node);
        if (Array.isArray(node["@type"]))
          valid(!node["@type"].includes("Product"));
        Object.values(node).forEach(scan);
      }
      for (const tag of doc.querySelectorAll(
        'script[type="application/ld+json"]',
      ))
        scan(parse(tag.textContent));
      const p = one(products),
        offer = one(p.offers);
      valid(
        p.sku === sku &&
          canonical(p.url) === page &&
          offer["@type"] === "Offer" &&
          (!Object.hasOwn(offer, "sku") || offer.sku === sku) &&
          (!Object.hasOwn(offer, "url") || canonical(offer.url) === page),
      );
      if (Object.hasOwn(p, "@id")) valid(p["@id"] === p.url + "#product");
      return card({ origin, root, url, id, sku });
    } catch {
      return null;
    }
  }
  // One origin and one REST root per batch. Do not silently split an ambiguous list.
  function plan(items) {
    try {
      valid(Array.isArray(items) && items.length >= 1 && items.length <= 100);
      const cards = Array.from(items, card);
      for (const fn of [
        (x) => x.id,
        (x) => x.sku.toLowerCase(),
        (x) => canonical(x.url),
      ])
        valid(new Set(cards.map(fn)).size === cards.length);
      const root = cards[0].root;
      valid(cards.every((x) => x.root === root));
      return (
        root +
        "wc/store/v1/products" +
        (root.includes("?") ? "&" : "?") +
        "include=" +
        cards.map((x) => x.id).join(",") +
        "&per_page=" +
        cards.length +
        "&orderby=include&_fields=" +
        fields
      );
    } catch {
      return null;
    }
  }
  function inspect(x, row) {
    if (!row) return { id: x.id, state: "missing" };
    try {
      valid(
        record(row, fields.split(",")) &&
          row.sku === x.sku &&
          canonical(row.permalink) === canonical(x.url) &&
          row.type === "simple",
      );
      const p = row.prices;
      valid(
        record(p) &&
          p.currency_code === "KRW" &&
          p.currency_minor_unit === 0 &&
          p.price_range === null &&
          typeof p.price === "string" &&
          /^[1-9][0-9]{0,11}$/.test(p.price),
      );
      for (const b of [
        row.is_purchasable,
        row.is_in_stock,
        row.is_on_backorder,
      ])
        valid(typeof b === "boolean");
      if (!row.is_purchasable || !row.is_in_stock || row.is_on_backorder)
        return { id: x.id, state: "unavailable" };
      return { id: x.id, state: "cart_needed", unit: Number(p.price) };
    } catch {
      return { id: x.id, state: "review" };
    }
  }
  function review(items, reply) {
    try {
      const target = plan(items);
      valid(
        target &&
          record(reply, ["url", "status", "rows"]) &&
          reply.status === 200 &&
          reply.url === target,
      );
      const rows = reply.rows;
      valid(Array.isArray(rows) && rows.length <= items.length);
      const ids = new Map();
      for (const row of rows) {
        valid(
          record(row) &&
            idOK(row.id) &&
            !ids.has(row.id) &&
            items.some((x) => x.id === row.id),
        );
        ids.set(row.id, row);
      }
      // Fail both sides of a collision, including a row whose own identity
      // appears right. A third, unrelated card should still be checkable.
      const conflict = new Set();
      for (const key of [
        (x) => x.sku.toLowerCase(),
        (x) => canonical(x.url ?? x.permalink),
      ]) {
        const owner = new Map(items.map((x) => [key(x), x.id]));
        for (const row of rows) {
          let k;
          try {
            k = key({ sku: row.sku, url: row.permalink });
          } catch {
            continue;
          }
          const id = owner.get(k);
          if (id !== undefined && id !== row.id) {
            conflict.add(id);
            conflict.add(row.id);
          }
          owner.set(k, row.id);
        }
      }
      return items.map((x) =>
        conflict.has(x.id)
          ? { id: x.id, state: "review" }
          : inspect(x, ids.get(x.id)),
      );
    } catch {
      return null;
    }
  }
  const api = Object.freeze({ capture, plan, review, parse });
  if (typeof module === "object" && module.exports) module.exports = api;
  else globalThis.OfferWatchBookmark = api;
})();
