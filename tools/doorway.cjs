"use strict";
// Pure decisions for a fixed offline store. No HTTP client or registration side effects.
(() => {
  const Sign =
    typeof module === "object"
      ? require("./signpost.cjs")
      : globalThis.Signpost;
  const origin = "http://offerwatch.invalid";
  const modes = Object.freeze([
    "html",
    "schema",
    "learn",
    "link",
    "inline",
    "native",
  ]);
  const bases = ["/index.php?rest_route=/", "/wp-json/"].map(
    (p) => origin + p + "offerwatch/v1/",
  );
  const int = (n) => Number.isSafeInteger(n) && n > 0 && n < 1e12;
  const productId = (n) => int(n) || n === 1e12;
  const sku = (s) =>
    typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(s);
  function keys(x, names) {
    return (
      x &&
      Object.getPrototypeOf(x) === Object.prototype &&
      Object.keys(x).length === names.length &&
      names.every((k) => Object.hasOwn(x, k))
    );
  }
  // Only this small enum is remembered, never the page or a price response.
  function method(links) {
    if (!Array.isArray(links)) return null;
    const hints = links.filter((l) => l && Object.hasOwn(l, "data-doorway"));
    if (hints.length !== 1) return null;
    const h = hints[0];
    const direct = Object.hasOwn(h, "data-prices");
    const fields = ["rel", "type", "href", "data-doorway"];
    if (direct) fields.push("data-prices");
    if (
      !keys(h, fields) ||
      h.rel !== "service-desc" ||
      h.type !== "application/json" ||
      h["data-doorway"] !== "v1"
    )
      return null;
    const root = bases.findIndex(
      (b) =>
        b + "doorway" === h.href &&
        (!direct || b + "prices" === h["data-prices"]),
    );
    return root < 0 ? null : Object.freeze({ root, direct });
  }
  function verify(root, doc) {
    const expected = {
      format: "offerwatch-doorway-1",
      mode: "snapshot",
      method: "GET",
      endpoint: bases[root] + "prices",
      representation: "ow-lab/1",
      currency: "KRW",
      market: "lab-kr",
      quote: "separate",
    };
    return (
      [0, 1].includes(root) &&
      !!keys(doc, Object.keys(expected)) &&
      Object.entries(expected).every(([k, v]) => doc[k] === v)
    );
  }
  function snapshot(data, now) {
    if (
      !keys(data, [
        "format",
        "currency",
        "market",
        "observed",
        "until",
        "items",
      ]) ||
      data.format !== "ow-lab/1" ||
      data.currency !== "KRW" ||
      data.market !== "lab-kr" ||
      !int(now) ||
      !int(data.observed) ||
      !int(data.until) ||
      data.observed > now ||
      now >= data.until ||
      data.until - data.observed > 30 ||
      !Array.isArray(data.items) ||
      data.items.length < 1 ||
      data.items.length > 100
    )
      return null;
    const rows = new Map(),
      names = new Set();
    let previous = 0;
    for (const row of data.items) {
      if (!Array.isArray(row) || row.length !== 4) return null;
      const [id, code, unit, available] = row;
      if (
        !productId(id) ||
        id <= previous ||
        !sku(code) ||
        names.has(code.toLowerCase()) ||
        !int(unit) ||
        ![0, 1].includes(available)
      )
        return null;
      previous = id;
      names.add(code.toLowerCase());
      if (available) rows.set(id, { id, sku: code, unit });
    }
    return rows;
  }
  // An existing native reader with a known endpoint is the strong control.
  function native(data) {
    if (!Array.isArray(data) || data.length > 100) return null;
    const rows = new Map(),
      ids = new Set(),
      names = new Set();
    for (const p of data) {
      const price = p?.prices;
      if (
        !productId(p?.id) ||
        ids.has(p.id) ||
        !sku(p.sku) ||
        names.has(p.sku.toLowerCase()) ||
        p.type !== "simple" ||
        price?.currency_code !== "KRW" ||
        price.currency_minor_unit !== 0 ||
        price.price_range !== null ||
        typeof price.price !== "string" ||
        !/^[1-9][0-9]{0,11}$/.test(price.price) ||
        ![p.is_purchasable, p.is_in_stock, p.is_on_backorder].every(
          (v) => typeof v === "boolean",
        )
      )
        return null;
      ids.add(p.id);
      names.add(p.sku.toLowerCase());
      if (p.is_purchasable && p.is_in_stock && !p.is_on_backorder)
        rows.set(p.id, { id: p.id, sku: p.sku, unit: Number(price.price) });
    }
    return rows;
  }
  // DOMParser input is inert. Visible price and built-in Product JSON-LD are separate readers.
  function page(doc, watch, schema) {
    const links = Array.from(doc.head.querySelectorAll("link"), (el) =>
      Object.fromEntries(Array.from(el.attributes, (a) => [a.name, a.value])),
    );
    let unit = null;
    if (schema) {
      const products = [];
      for (const el of doc.querySelectorAll(
        'script[type="application/ld+json"]',
      )) {
        let data;
        try {
          data = JSON.parse(el.textContent);
        } catch {
          return { links, unit };
        }
        const graph = data?.["@graph"] || [data];
        if (!Array.isArray(graph)) return { links, unit };
        products.push(...graph.filter((p) => p?.["@type"] === "Product"));
      }
      const p = products[0],
        offer = p?.offers?.[0];
      const current = offer?.priceSpecification?.filter?.(
        (v) => v && !Object.hasOwn(v, "priceType"),
      );
      if (
        products.length === 1 &&
        p.sku === watch.sku &&
        p.url === watch.url &&
        p.offers.length === 1 &&
        offer?.url === watch.url &&
        offer["@type"] === "Offer" &&
        offer.availability === "https://schema.org/InStock" &&
        current?.length === 1 &&
        current[0].priceCurrency === "KRW" &&
        /^[1-9][0-9]{0,11}$/.test(current[0].price)
      )
        unit = Number(current[0].price);
    } else {
      const codes = doc.querySelectorAll(".sku"),
        block = doc.querySelector(".wp-block-woocommerce-product-price");
      const el = block?.querySelector("ins") || block;
      const amounts = Array.from(
        el?.querySelectorAll(".woocommerce-Price-amount") || [],
      ).filter((a) => !a.closest("del"));
      const plain = amounts[0]?.textContent.replace(/\s/g, "");
      if (
        codes.length === 1 &&
        codes[0].textContent.trim() === watch.sku &&
        amounts.length === 1 &&
        /^[1-9][0-9]{0,2}(,[0-9]{3})*₩$/.test(plain) &&
        !doc.querySelector("p.stock")
      )
        unit = Number(plain.replace(/[₩,]/g, ""));
    }
    return { links, unit };
  }
  // One public response per wake. Each instance is bound to an existing local consent.
  class Reader {
    constructor(mode, record, hint) {
      if (
        !modes.includes(mode) ||
        record?.origin !== origin ||
        record.approved !== true ||
        !int(record?.end) ||
        !int(record.limit) ||
        !int(record.coupon) ||
        !Array.isArray(record.items) ||
        record.items.length < 1 ||
        record.items.length > 100
      )
        throw Error("Invalid local watch");
      const seen = new Set(),
        names = new Set();
      for (const w of record.items) {
        if (
          !productId(w?.id) ||
          seen.has(w.id) ||
          !sku(w.sku) ||
          names.has(w.sku.toLowerCase()) ||
          typeof w.url !== "string" ||
          !w.url.startsWith(origin + "/") ||
          !/^(?:\?product=[a-z0-9-]+|product\/[a-z0-9-]+\/)$/.test(
            w.url.slice(origin.length + 1),
          )
        )
          throw Error("Invalid product");
        seen.add(w.id);
        names.add(w.sku.toLowerCase());
      }
      this.mode = mode;
      this.record = structuredClone(record);
      this.hint =
        keys(hint, ["root", "direct"]) &&
        [0, 1].includes(hint.root) &&
        typeof hint.direct === "boolean"
          ? { root: hint.root, direct: hint.direct }
          : null;
      this.granted = true;
      this.index = 0;
      this.shown = new Set();
      this.next = null;
      this.pending = null;
      this.reads = 0;
    }
    active(now) {
      return this.granted && int(now) && now < this.record.end;
    }
    revoke() {
      this.granted = false;
      this.next = this.pending = this.learned = this.hint = null;
    }
    request(now) {
      if (!this.active(now) || this.next || this.pending || this.reads >= 2)
        return null;
      this.reads++;
      let kind = "page";
      if (this.mode === "native") kind = "native";
      else if (this.learned && this.learned.until > now) kind = "prices";
      else if (["link", "inline"].includes(this.mode) && this.hint)
        kind = this.hint.direct ? "prices" : "doc";
      const index =
        kind === "page" ? this.index++ % this.record.items.length : null;
      const url =
        kind === "page"
          ? this.record.items[index].url
          : kind === "native"
            ? null
            : this.learned?.endpoint ||
              bases[this.hint.root] + (kind === "doc" ? "doorway" : "prices");
      this.next = { kind, index, url };
      return { ...this.next };
    }
    read(response, now) {
      if (!this.next || !this.active(now)) return null;
      const { kind, index, url } = this.next;
      this.next = null;
      if (response?.status !== 200 || response.url !== url) return null;
      const data = response.data;
      if (kind === "doc") {
        this.hint = verify(this.hint.root, data)
          ? { root: this.hint.root, direct: true }
          : null;
        return null;
      }
      let rows;
      const items = this.record.items;
      if (kind === "page") {
        const w = items[index];
        if (this.mode === "learn") {
          const plan = Sign.discover(
            { origin, id: w.id, sku: w.sku },
            data?.links,
            now,
          );
          if (plan) this.learned = plan;
        }
        rows = new Map([[w.id, { id: w.id, sku: w.sku, unit: data?.unit }]]);
      } else rows = kind === "native" ? native(data) : snapshot(data, now);
      if (!rows) return null;
      for (const w of items) {
        const row = rows.get(w.id);
        if (
          !row ||
          row.sku !== w.sku ||
          !int(row.unit) ||
          row.unit > this.record.limit + this.record.coupon ||
          this.shown.has(w.id)
        )
          continue;
        const until = Math.min(
          this.record.end,
          now + 30,
          kind === "prices" ? data.until : Infinity,
          this.learned?.until ?? Infinity,
        );
        this.pending = { ...row, until, at: now };
        return { ...row };
      }
      return null;
    }
    confirm(q, now) {
      const r = this.pending;
      this.pending = null;
      if (
        !r ||
        !this.active(now) ||
        now < r.at ||
        now >= r.until ||
        q?.status !== "ready" ||
        q.sku !== r.sku ||
        q.currency !== "KRW" ||
        q.decimals !== 0 ||
        q.count !== 1 ||
        q.coupon_applied !== true ||
        q.discount !== this.record.coupon ||
        q.tax !== 0 ||
        !Number.isSafeInteger(q.shipping) ||
        q.shipping < 0 ||
        !int(q.total) ||
        q.total !== r.unit - q.discount + q.shipping ||
        q.total > this.record.limit ||
        this.shown.has(r.id)
      )
        return null;
      this.shown.add(r.id);
      return { sku: r.sku, total: q.total };
    }
  }
  const api = Object.freeze({
    modes,
    origin,
    method,
    verify,
    snapshot,
    native,
    page,
    Reader,
  });
  if (typeof module === "object") module.exports = api;
  else globalThis.Doorway = api;
})();
