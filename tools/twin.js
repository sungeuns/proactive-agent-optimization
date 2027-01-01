"use strict";

// Read two local Shopify exports. No product identifiers leave this comparison.
const Twin = (() => {
  const limit = 16 * 1024 * 1024;
  const aliases = new Map([
    ["url handle", "handle"],
    ["published on online store", "published"],
    ["variant sku", "sku"],
    ["variant price", "price"],
    ["variant compare at price", "compare-at price"],
    ["variant inventory tracker", "inventory tracker"],
    ["variant inventory qty", "inventory quantity"],
    ["variant requires shipping", "requires shipping"],
    ["image src", "product image url"],
    ["variant barcode", "variant barcodes"],
    ["barcode", "variant barcodes"],
    ["variant grams", "weight value (grams)"],
    ...[1, 2, 3].map((n) => ["option" + n + " linkedto", "option" + n + " linked to"]),
  ]);
  const required = [
    "handle",
    "sku",
    "published",
    "price",
    "compare-at price",
    "option1 name",
    "option1 value",
  ];
  const dimensions = ["option1", "option2", "option3"];
  const common = [
    "status",
    "published",
    ...dimensions.flatMap((d) => [d + " name", d + " linked to"]),
  ];
  const packageFields = [
    "variant barcodes",
    "weight value (grams)",
    "unit price total measure",
    "unit price total measure unit",
    "unit price base measure",
    "unit price base measure unit",
  ];
  const specific = [
    "sku",
    "price",
    "compare-at price",
    "inventory tracker",
    "inventory quantity",
    ...packageFields,
    ...dimensions.map((d) => d + " value"),
  ];
  const kinds = [
    "sale",
    "drop",
    "badge",
    "hold",
    "unknown",
    "new",
    "missing",
    "identity",
    "bad",
    "up",
    "same",
  ];
  const fail = (message) => {
    throw new Error(message);
  };
  const csvError = () => fail("CSV의 따옴표와 열 수를 확인하세요.");
  const valid = (s) =>
    s !== "" &&
    s.trim() === s &&
    s.length <= 512 &&
    !/[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\ufffd]/u.test(s);

  // One logical record at a time. A comma or CRLF inside a quoted cell is data.
  function* records(text, delimiter = ",") {
    if (delimiter !== "," && delimiter !== "\t") csvError();
    if (
      typeof text !== "string" ||
      text.length > limit ||
      new TextEncoder().encode(text).length > limit
    )
      fail("파일당 16 MiB까지 가능합니다.");
    if (/[\0\ufffd]/u.test(text)) fail("UTF-8 원본을 사용하세요.");
    let i = text.charCodeAt(0) === 0xfeff ? 1 : 0;
    let count = 0;
    while (i < text.length) {
      const row = [];
      const start = i;
      while (true) {
        if (row.length === 512) fail("CSV는 최대 512열까지 지원합니다.");
        if (text[i] === '"') {
          const begin = ++i;
          for (;;) {
            i = text.indexOf('"', i);
            if (i < 0) csvError();
            if (text[++i] !== '"') break;
            i++;
          }
          row.push(text.slice(begin, i - 1).replaceAll('""', '"'));
        } else {
          const begin = i;
          while (i < text.length && text[i] !== delimiter && text[i] !== "\r" && text[i] !== "\n") {
            if (text[i] === '"') csvError();
            i++;
          }
          row.push(text.slice(begin, i));
        }
        if (text[i] !== delimiter) break;
        i++;
      }
      const empty = start === i;
      if (text[i] === "\r") i++;
      if (text[i] === "\n") i++;
      else if (i < text.length && text[i - 1] !== "\r") csvError();
      if (empty) continue;
      if (++count > 50001) fail("파일당 상품 데이터 50,000행까지 가능합니다.");
      yield row;
    }
  }

  function amount(s, currency) {
    const parts = /^(0|[1-9]\d{0,14})(?:\.(\d{1,2}))?$/.exec(s);
    if (!parts) return null;
    const [, whole, fraction = ""] = parts;
    const cents = fraction.padEnd(2, "0");
    const integral = currency === "KRW" || currency === "JPY";
    if ((integral && cents !== "00") || (whole === "0" && cents === "00")) return null;
    return integral ? whole : whole + "." + cents;
  }
  // Nonzero canonical amounts with fixed precision. Even >2^53 cents stay exact.
  const less = (a, b) => a.length < b.length || (a.length === b.length && a < b);
  // Folding may prevent a join, but never suffices to approve one.
  const fold = (s) =>
    s
      .normalize("NFKC")
      .replace(/\p{Cf}/gu, "")
      .trim()
      .toLowerCase();
  const inc = (m, k) => m.set(k, (m.get(k) || 0) + 1);

  function read(text, currency) {
    const iter = records(text);
    const cols = new Map();
    for (let col of iter.next().value || []) {
      col = col
        .trim()
        .toLowerCase()
        .replace(/\s+/g, " ")
        .replace(/^option (\d)/, "option$1");
      const key = aliases.get(col) || col;
      if (/^option\d/.test(key) && !/^option[123] (name|value|linked to)$/.test(key)) {
        fail("옵션 열 이름을 확인하세요. 세 가지 옵션까지 지원합니다.");
      }
      if (!key || cols.has(key)) fail("비어 있거나 중복된 열 제목을 확인하세요.");
      cols.set(key, cols.size);
    }
    if (required.some((key) => !cols.has(key))) fail("Shopify 상품 CSV의 필수 열을 확인하세요.");
    const rows = [],
      bySku = new Map(),
      unique = new Map(),
      variants = new Map();

    let line = 0,
      ignored = 0,
      group;
    for (const record of iter) {
      line++;
      if (record.length !== cols.size) csvError();
      const get = (key) => record[cols.get(key)] ?? "";
      const handle = get("handle");
      if (
        get("product image url") &&
        !specific.some((k) => get(k)) &&
        !common.some((k) => get(k)) &&
        !get("title")
      ) {
        if (group && group.handle !== handle) group = null;
        ignored++;
        continue;
      }
      // Never carry variant facts forward. Product metadata is anchored to
      // the first option of a contiguous handle. Reject a conflicting group.
      if (!group || group.handle !== handle) {
        group = {
          handle,
          fields: Object.fromEntries(common.map((k) => [k, get(k)])),
          invalid: !valid(handle),
        };
        inc(variants, fold(handle));
      } else if (common.some((k) => get(k) && get(k) !== group.fields[k])) {
        group.invalid = true;
      }
      const sku = get("sku"),
        key = fold(sku);
      const options = [],
        names = new Set();
      let invalid = !valid(sku);
      for (const d of dimensions) {
        const name = group.fields[d + " name"],
          value = get(d + " value");
        const link = group.fields[d + " linked to"];
        if (name || value || link) {
          if (
            !valid(name) ||
            !valid(value) ||
            (link && !valid(link)) ||
            names.has(fold(name)) ||
            d !== dimensions[options.length]
          )
            invalid = true;
          names.add(fold(name));
          options.push([name, value, link]);
        }
      }
      const optionKey = JSON.stringify([handle, ...options.map((o) => fold(o[1]))]);
      inc(unique, optionKey);
      const price = amount(get("price"), currency),
        ref = get("compare-at price");
      const list = ref ? amount(ref, currency) : null;
      const entry = {
        line,
        group,
        sku,
        key,
        physical: !cols.has("requires shipping") || get("requires shipping").toLowerCase() === "true",
        options,
        optionKey,
        price,
        pack: JSON.stringify(packageFields.map(get)),
        invalid: invalid || !options.length,
        bad: !price || (!!ref && !list),
        discounted: !!(list && price && less(price, list)),
        available:
          group.fields.status.toLowerCase() === "active" &&
          group.fields.published.toLowerCase() === "true" &&
          get("inventory tracker").toLowerCase() === "shopify" &&
          /^[1-9]\d{0,14}$/.test(get("inventory quantity")),
      };
      rows.push(entry);
      bySku.set(key, bySku.has(key) ? null : entry);
    }

    for (const row of rows) {
      if (
        row.group.invalid ||
        variants.get(fold(row.group.handle)) !== 1 ||
        unique.get(row.optionKey) !== 1
      )
        row.invalid = true;
    }
    if (!rows.length) fail("상품 옵션 행이 있는 파일을 선택하세요.");
    return { rows, bySku, ignored };
  }

  function classify(a, b) {
    if (a?.invalid || b?.invalid) return "identity";
    if (!a) return "new";
    if (!b) return "missing";
    if (
      a.sku !== b.sku ||
      a.group.handle !== b.group.handle ||
      a.pack !== b.pack ||
      JSON.stringify(a.options) !== JSON.stringify(b.options)
    )
      return "identity";
    if (a.bad || b.bad) return "bad";
    if (!b.available) return "hold";
    if (!a.available) return "unknown";
    if (less(b.price, a.price)) return b.discounted ? "sale" : "drop";
    if (less(a.price, b.price)) return "up";
    if (!a.discounted && b.discounted) return "badge";
    return "same";
  }

  function compare(before, after, currency, windows = null, rates = null, voucher = false) {
    if (!["KRW", "JPY", "USD", "EUR", "MYR"].includes(currency)) fail("가격 통화를 선택하세요.");
    const old = read(before, currency),
      current = read(after, currency);
    const counts = Object.fromEntries(kinds.map((k) => [k, 0]));
    const rows = [],
      priorities = [],
      costs = [];
    function add(a, b, kind) {
      // An optional hint can only annotate an independently verified price drop.
      // All three prices are normalized before the exact currency comparison.
      if (windows && (kind === "sale" || kind === "drop")) {
        const w = windows.get(b.sku);
        if (w && amount(w.regular, currency) === a.price && amount(w.sale, currency) === b.price) {
          priorities.push({ before: a.line, after: b.line, end: w.end });
        }
      }
      if (rates && (kind === "sale" || kind === "drop")) {
        const rate = rates.get(b.sku);
        if (rate && rate.price === b.price && (!rate.regular || rate.regular === a.price))
          costs.push({ before: a.line, price: b.price, minFee: rate.minFee, basis: rate.basis });
      }
      // No sale stacking or implicit expansion to non-physical options.
      const stable =
        voucher && kind === "same" && a.physical && b.physical && !a.discounted && !b.discounted;
      counts[kind]++;
      rows.push({
        before: a?.line ?? null,
        after: b?.line ?? null,
        kind,
        ...(stable ? { regular: true } : {}),
        from: a?.price ?? null,
        to: b?.price ?? null,
      });
    }
    const ambiguous = (key) => !key || old.bySku.get(key) === null || current.bySku.get(key) === null;
    for (const b of current.rows) {
      if (ambiguous(b.key)) add(null, b, "identity");
      else {
        const a = old.bySku.get(b.key);
        add(a, b, classify(a, b));
      }
    }
    for (const a of old.rows) {
      if (ambiguous(a.key)) add(a, null, "identity");
      else if (!current.bySku.has(a.key)) add(a, null, classify(a, null));
    }
    if (windows) priorities.sort((a, b) => a.end - b.end || a.before - b.before);
    return {
      ...(windows ? { priorities } : {}),
      ...(rates ? { costs } : {}),
      summary: {
        currency,
        before: old.rows.length,
        after: current.rows.length,
        ignored: old.ignored + current.ignored,
        counts,
        candidates: counts.sale + counts.drop,
      },
      rows,
    };
  }

  // Explicit merchant-only export, completely independent of comparisons,
  // requests, and the shopper's budget. Keep spreadsheet cells inert.
  function project(text, currency, confirmed, local) {
    if (confirmed !== true || !["KRW", "JPY", "USD", "EUR", "MYR"].includes(currency))
      fail("공개 가능한 상품 파일과 통화를 확인하세요.");
    const { rows, bySku } = read(text, currency);
    const products = [];
    const reasons = { identity: 0, unlisted: 0, inventory: 0, shipping: 0, price: 0, sku: 0 };
    // First failed check only. The sum explains every rejected option.
    for (const r of rows) {
      if (r.invalid || bySku.get(r.key) !== r) reasons.identity++;
      else if (
        r.group.fields.status.toLowerCase() !== "active" ||
        r.group.fields.published.toLowerCase() !== "true"
      )
        reasons.unlisted++;
      else if (!r.available) reasons.inventory++;
      else if (!r.physical) reasons.shipping++;
      else if (r.bad) reasons.price++;
      else if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(r.sku)) reasons.sku++;
      else {
        const row = [r.sku, r.price];
        // For comparing local exports only. Never include these fields in a public file.
        if (local) row.push(JSON.stringify([r.group.handle, r.options, r.pack]));
        products.push(row);
      }
    }
    return { products, total: rows.length, reasons };
  }
  function merchant(text, currency, confirmed) {
    return project(text, currency, confirmed, false);
  }
  function localSnapshot(text, currency, confirmed) {
    return project(text, currency, confirmed, true);
  }
  return Object.freeze({ compare, records, merchant, localSnapshot });
})();
if (typeof module !== "undefined" && module.exports) module.exports = Twin;
