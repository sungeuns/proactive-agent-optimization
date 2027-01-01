"use strict";
// First notices only. A missing product in this source is never a cancellation.
const Mixed = (() => {
  const L = typeof module === "undefined" ? Launch : require("./launch.js");
  const W = typeof module === "undefined" ? When : require("./when.js");
  const ok = (x, code = "format") => {
    if (!x) throw Error(code);
  };
  const own = (x, k) => Object.prototype.hasOwnProperty.call(x, k);
  const field = (s, re) => typeof s === "string" && re.test(s);
  const names = [
    "id",
    "price",
    "sale_price",
    "sale_price_effective_date",
    "availability",
    "feed_label",
    "content_language",
    "disclosure_date",
    "pause",
    "expiration_date",
    "excluded_destination",
    "included_destination",
    "item_group_id",
    "link",
    "gtin",
  ];
  const reserved = new Set(names.map((x) => x.replaceAll("_", "")));
  reserved.add("excludeddestinations");
  reserved.add("includeddestinations");
  const fold = (s) => s.toLowerCase().replace(/[^a-z]/g, "");
  const namespace = "http://base.google.com/ns/1.0";
  // Use the inert XML DOM only. No HTML insertion, URL inspection, stylesheet
  // loading, entity declarations or external document resolution.
  function rss(source) {
    ok(
      typeof DOMParser !== "undefined" &&
        !/<!(?:DOCTYPE|ENTITY)\b/i.test(source) &&
        !/<\?(?!xml\s)/i.test(source),
      "xml",
    );
    const doc = new DOMParser().parseFromString(source, "application/xml"),
      root = doc.documentElement;
    const plain = (x, name) => x.localName === name && !x.namespaceURI;
    ok(
      !doc.doctype &&
        !doc.querySelector("parsererror") &&
        plain(root, "rss") &&
        root.getAttribute("version") === "2.0" &&
        root.children.length === 1,
      "xml",
    );
    const channel = root.firstElementChild;
    ok(plain(channel, "channel"), "xml");
    const all = [...doc.getElementsByTagName("*")];
    ok(all.length <= 120000, "size");
    const items = all.filter((x) => x.localName.toLowerCase() === "item");
    ok(
      items.length &&
        items.length <= L.maximum &&
        items.every((x) => x.parentElement === channel && plain(x, "item")),
      "xml",
    );
    const rowSet = new Set(items);
    for (const e of all) {
      const key = fold(e.localName);
      if (key === "link" && /(?:^|\s)next(?:\s|$)/i.test(e.getAttribute("rel") || ""))
        throw Error("partial");
      if (reserved.has(key) && e.parentElement !== channel && !rowSet.has(e.parentElement))
        throw Error("xmlField");
      if (reserved.has(key) && e.parentElement === channel && !plain(e, "link"))
        throw Error("xmlField");
      if (fold(e.localName) === "nextpagetoken") throw Error("partial");
    }
    const quote = (v) => '"' + v.replaceAll('"', '""') + '"';
    const rows = items.map((item) => {
      const row = Object.create(null);
      for (const f of item.children) {
        const k = f.localName;
        if (!reserved.has(fold(k))) continue;
        ok(
          names.includes(k) &&
            (f.namespaceURI === namespace || (k === "link" && plain(f, "link"))) &&
            !own(row, k) &&
            !f.children.length,
          "xmlField",
        );
        row[k] = f.textContent;
      }
      return names.map((k) => quote(row[k] ?? "")).join("\t");
    });
    return [names.join("\t"), ...rows].join("\n");
  }
  function spellings(obj, keys) {
    if (!obj || typeof obj !== "object") return;
    const spell = new Set(keys.map(fold));
    for (const k of Object.keys(obj)) if (spell.has(fold(k))) ok(keys.includes(k), "spelling");
  }
  function amount(value, kind, unit) {
    const integral = unit === "KRW" || unit === "JPY";
    if (kind === "json") {
      spellings(value, ["amountMicros", "currencyCode"]);
      ok(value?.currencyCode === unit && field(value.amountMicros, /^[1-9]\d{0,17}$/), "price");
      const n = BigInt(value.amountMicros);
      ok(n % (integral ? 1000000n : 10000n) === 0n, "price");
      return n;
    }
    const m =
      typeof value === "string" && /^(0|[1-9]\d{0,11})(?:\.(\d{1,2}))? ([A-Z]{3})$/.exec(value);
    ok(m && m[3] === unit && (!integral || !Number(m[2])), "price");
    return BigInt(m[1]) * 1000000n + BigInt((m[2] || "").padEnd(6, "0"));
  }
  function inspect({ source, kind, scope, created, identity, saved = null, origin, language }) {
    ok(["same", "woo"].includes(identity) && ["json", "csv", "tsv", "xml"].includes(kind), "mode");
    ok(typeof source === "string" && new TextEncoder().encode(source).length <= L.limit, "size");
    ok(Number.isSafeInteger(created) && created >= 946684800 && created < 4102444800, "time");
    const market = W.context(scope);
    const woo = identity === "woo";
    if (woo)
      ok(typeof saved === "string" && market.currency === "KRW" && market.country === "KR", "saved");
    else ok(saved === null, "saved");
    if (kind === "xml") {
      source = rss(source);
      kind = "tsv";
    }
    if (kind !== "json") {
      const header = source
        .replace(/^\uFEFF/, "")
        .split(/[\n\r]/, 1)[0]
        .split(kind === "csv" ? "," : "\t");
      for (const value of header) {
        const k = value.replace(/^"([^"]+)"$/, "$1");
        ok(
          !k.includes('"') &&
            (!reserved.has(fold(k)) || names.includes(k)) &&
            fold(k) !== "nextpagetoken",
          "spelling",
        );
      }
    }
    const rows = L.merchant(source, kind);
    // The first-notice reader projects a few additional fields without
    // changing the previously measured Launch adapter or its bundled ZIP.
    if (kind !== "json") {
      const csv = typeof module === "undefined" ? Twin : require("./twin.js");
      const records = csv.records(source, kind === "csv" ? "," : "\t");
      const header = records.next().value;
      for (const row of rows) {
        const record = records.next().value;
        ok(
          record && record.length === header.length && record[header.indexOf("id")] === row.offerId,
          "columns",
        );
        const get = (key) => record[header.indexOf(key)];
        const x = row.productAttributes;
        if (get("pause")) x.pause = get("pause");
        if (get("expiration_date")) x.expirationDate = get("expiration_date");
        if (get("included_destination")) x.includedDestinations = [get("included_destination")];
        if (get("excluded_destination")) x.excludedDestinations = [get("excluded_destination")];
      }
      ok(records.next().done, "columns");
    }
    const counts = new Map();
    for (const r of rows) {
      if (kind === "json") {
        spellings(r, [
          "offerId",
          "contentLanguage",
          "feedLabel",
          "productAttributes",
          "productStatus",
        ]);
        spellings(r.productStatus, ["googleExpirationDate"]);
        spellings(r.productAttributes, [
          "price",
          "salePrice",
          "availability",
          "salePriceEffectiveDate",
          "disclosureDate",
          "pause",
          "expirationDate",
          "excludedDestinations",
          "includedDestinations",
          "itemGroupId",
          "link",
          "gtins",
        ]);
      }
      if (typeof r.offerId === "string") {
        const key = r.offerId.trim().toLowerCase();
        counts.set(key, (counts.get(key) || 0) + 1);
      }
    }
    const equal = new Map(),
      blocked = new Map();
    if (woo) {
      const match = L.audit({
        source,
        kind,
        saved,
        origin,
        language,
        label: market.country,
        now: created,
      });
      for (const row of match.approved) equal.set(row.number, row);
      for (const row of match.reasons) blocked.set(row.number, row.code);
    }
    const held = [],
      included = [];
    for (const [i, r] of rows.entries()) {
      const number = i + 1;
      try {
        const x = r.productAttributes,
          key = r.offerId;
        ok(field(key, /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/) && key !== "0", "id");
        ok(counts.get(key.toLowerCase()) === 1, "duplicate");
        ok(x && typeof x === "object" && !Array.isArray(x), "format");
        ok(!own(x, "disclosureDate") || L.time(x.disclosureDate) <= created, "embargo");
        ok(x.salePriceEffectiveDate, "missing");
        const { startTime, endTime } = x.salePriceEffectiveDate;
        spellings(x.salePriceEffectiveDate, ["startTime", "endTime"]);
        const start = L.time(startTime),
          end = L.time(endTime);
        ok(start < end, "order");
        ok(!own(x, "pause"), "paused");
        for (const name of ["includedDestinations", "excludedDestinations"]) {
          ok(!own(x, name) || (Array.isArray(x[name]) && x[name].length === 0), "destination");
        }
        if (own(x, "expirationDate")) ok(L.time(x.expirationDate) >= end, "expiration");
        if (own(r, "productStatus")) {
          ok(
            r.productStatus && typeof r.productStatus === "object" && !Array.isArray(r.productStatus),
            "format",
          );
          if (own(r.productStatus, "googleExpirationDate"))
            ok(L.time(r.productStatus.googleExpirationDate) >= end, "expiration");
        }
        ok(start > created, "active");
        ok(start <= created + 30 * 86400 && end <= created + 60 * 86400, "range");
        ok(
          r.feedLabel === undefined || (!woo && r.feedLabel === "") || r.feedLabel === market.country,
          "market",
        );
        if (language !== undefined && r.contentLanguage !== undefined)
          ok((!woo && r.contentLanguage === "") || language === r.contentLanguage, "market");
        ok(!own(x, "itemGroupId") && !own(x, "item_group_id"), "variant");
        ok(
          kind === "json"
            ? x.availability === "IN_STOCK"
            : ["in stock", "in_stock"].includes(x.availability),
          "stock",
        );
        const reg = amount(x.price, kind, market.currency),
          sale = amount(x.salePrice, kind, market.currency);
        ok(sale > 0n && reg > sale, "price");
        if (woo) ok(equal.has(number), blocked.get(number) ?? "mapping");
        else ok(!/^gla_/i.test(key), "mapping");
        const id = woo ? equal.get(number).sku : key;
        included.push({ number, id, start, end });
      } catch (e) {
        held.push({ number, code: e instanceof TypeError ? "format" : e.message });
      }
    }
    const windows = included.map(({ id, start, end }) => [id, start, end]);
    if (windows.length) W.publish({ scope: market, created, windows, approved: true });
    return { rows: rows.length, scope: market, created, windows, included, held };
  }
  function publish(report, { approved, confirmed = false } = {}) {
    ok(
      approved === true && report.windows.length > 0 && (!report.held.length || confirmed === true),
      "approval",
    );
    return W.publish({
      scope: report.scope,
      created: report.created,
      windows: report.windows,
      approved: true,
    });
  }
  // Only one or two daily checks. These are alternative timing assumptions,
  // never evidence that a promotion is active. No outcome history is used.
  function compare(text, settings) {
    const { slots, budget, reserve, items } = settings;
    ok(Array.isArray(slots) && slots.length === 14 && [1, 2].includes(budget), "daily");
    W.review(text, settings);
    ok(
      slots.every((n, i) => !i || n - slots[i - 1] === 86400),
      "daily",
    );
    const mine = new Set(items),
      spans = [];
    for (const [sku, start, end] of JSON.parse(text).windows) {
      if (!mine.has(sku)) continue;
      let mask = 0;
      for (let i = 0; i < 14; i++) if (slots[i] >= start && slots[i] < end - reserve) mask |= 1 << i;
      if (mask) spans.push(mask);
    }
    const best = {},
      out = {};
    function prefer(left, right) {
      if (!right) return true;
      const i = left.findIndex((n, j) => n !== right[j]);
      return i >= 0 && left[i] > right[i];
    }
    for (let i = 1; i <= 14; i++)
      for (let j = budget === 1 ? i : i + 1; j <= (budget === 1 ? i : 14); j++) {
        const mask = (1 << (i - 1)) | (1 << (j - 1));
        let a = 0,
          b = 0,
          c = 0,
          d = 0;
        for (const original of spans) {
          const late = (original << 1) & 16383;
          if (mask & original) a++;
          if (mask & original & -original) b++;
          if (mask & late) c++;
          if (mask & late & -late) d++;
        }
        const tie = [-(i ** 2 + (j - i) ** 2 + (15 - j) ** 2), -j, -i];
        for (const [method, score] of Object.entries({
          spread: [a, b, ...tie],
          hold: [a, c, b + d, ...tie],
          buffer: [a + c, b + d, ...tie],
        })) {
          if (prefer(score, best[method])) {
            best[method] = score;
            out[method] = {
              times: i === j ? [slots[i - 1]] : [slots[i - 1], slots[j - 1]],
              onTime: a,
              late: c,
              starts: b,
              lateStarts: d,
            };
          }
        }
      }
    return out;
  }
  return Object.freeze({ inspect, publish, compare });
})();
if (typeof module !== "undefined") module.exports = Mixed;
