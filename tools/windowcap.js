"use strict";

// An optional join for two sources explicitly confirmed by the shop operator.
// Input IDs stay in this process. No match grants permission to send an alert.
const WindowCap = (() => {
  const browser = typeof module === "undefined";
  const shop = browser ? Twin : require("./twin.js");
  const google = browser ? Launch : require("./launch.js");
  const check = (ok) => {
    if (!ok) throw new Error("상품 파일의 형식과 기준 시각을 확인하세요.");
  };
  const key = (id) =>
    id
      .normalize("NFKC")
      .replace(/\p{Cf}/gu, "")
      .trim()
      .toLowerCase();
  const valid = (id) =>
    typeof id === "string" &&
    id.length <= 50 &&
    id.trim() === id &&
    !/[\p{C}\ufffd]/u.test(id) &&
    id !== "";

  function windows(feed, kind, currency, at) {
    check(Number.isSafeInteger(at) && at >= 0 && ["csv", "tsv"].includes(kind));
    check(
      typeof feed === "string" &&
        feed.length <= google.limit &&
        new TextEncoder().encode(feed).length <= google.limit &&
        !/[\0\ufffd]/.test(feed),
    );
    // Strict subset, a single canonical heading per field. Avoid interpreting a
    // shadow availability, disclosure date or price column as an unrelated field.
    const raw = feed.split(/[\r\n]/, 1)[0].replace(/^\uFEFF/, "");
    // One physical header row only. The regular CSV parser handles multiline
    // data cells, but a quoted line break must never hide a competing heading.
    const columns = raw.split(kind === "csv" ? "," : "\t");
    check(columns.length <= 256 && columns.every((h) => /^(?:[^"]+|"[^"]+")$/.test(h)));
    const headers = columns.map((s) => s.replace(/^"([^"]*)"$/, "$1"));
    const required = ["id", "price", "sale_price", "sale_price_effective_date", "availability"];
    const protectedFields = [...required, "disclosure_date", "feed_label", "content_language"];
    const folded = new Map(protectedFields.map((h) => [h.replaceAll("_", ""), h]));
    check(required.every((h) => headers.includes(h)));
    for (const h of headers) {
      const canon = folded.get(
        h
          .normalize("NFKC")
          .toLowerCase()
          .replace(/[^a-z]/g, ""),
      );
      if (canon) check(canon === h);
    }
    const rows = google.merchant(feed, kind);
    // Refuse mixed market/language feeds. The source still needs human scoping.
    const scopes = new Set(rows.map((r) => JSON.stringify([r.feedLabel, r.contentLanguage])));
    check(scopes.size === 1);
    const ids = new Map();
    for (const row of rows) {
      const k = key(row.offerId);
      ids.set(k, ids.has(k) ? null : row);
    }
    const result = new Map();
    for (const row of ids.values()) {
      if (!row || !valid(row.offerId)) continue;
      const a = row.productAttributes;
      if (a.disclosureDate || !["in_stock", "in stock"].includes(a.availability)) continue;
      try {
        const start = google.time(a.salePriceEffectiveDate.startTime);
        const end = google.time(a.salePriceEffectiveDate.endTime);
        if (start > at || at >= end) continue;
        const price = (text) => {
          const m = /^(\d+(?:\.\d{1,2})?) ([A-Z]{3})$/.exec(text);
          check(m && m[2] === currency);
          return m[1];
        };
        result.set(row.offerId, { regular: price(a.price), sale: price(a.salePrice), end });
      } catch {
        // A malformed date or amount excludes this offer from the ordering.
      }
    }
    return result;
  }
  function join(before, after, currency, feed, kind, at) {
    return shop.compare(before, after, currency, windows(feed, kind, currency, at));
  }
  function inspect(...args) {
    const { summary, priorities } = join(...args);
    const eligible = summary.candidates,
      matched = priorities.length;
    return { eligible, matched, unlinked: eligible - matched, priorities };
  }
  return Object.freeze({ inspect, join, windows });
})();
if (typeof module !== "undefined") module.exports = WindowCap;
