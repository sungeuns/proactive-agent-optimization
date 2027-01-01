"use strict";
// Local replay of a deliberately narrow US/USD, single-seller JSONL subset.
// No merchant identifiers or content leave parse(). This does not validate
// upstream registration, public URL reachability or a checkout total.
const PatrolFeed = (() => {
  const { merchant } = typeof Launch !== "undefined" ? Launch : require("./launch.js");
  const maxFile = 4 * 1024 * 1024,
    maxTotal = 16 * 1024 * 1024;
  const allowed = new Set([
    "item_id",
    "title",
    "description",
    "url",
    "brand",
    "seller_name",
    "image_url",
    "availability",
    "price",
    "target_countries",
    "shipping_price",
    "sale_price",
    "offer_id",
    "is_eligible_search",
    "listing_has_variations",
  ]);
  const stock = new Set(["in_stock", "out_of_stock", "backorder", "pre_order", "unknown"]);
  const missing = (v) => v == null || v === "";
  const label = (v) =>
    typeof v === "string" &&
    v.trim().length > 0 &&
    !/^(?:null|unknown|n\/a)$/i.test(v.trim()) &&
    !/[\u0000\uD800-\uDFFF]/u.test(v);
  const identifier = (v) =>
    typeof v === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$/.test(v) && label(v);

  function parseLine(line, check) {
    let row;
    try {
      // Launch.merchant checks duplicate keys after decoding JSON escapes.
      // A JSONL line must itself be a product, never its enclosing envelope.
      const value = JSON.parse(line);
      if (
        !value ||
        Array.isArray(value) ||
        typeof value !== "object" ||
        Object.hasOwn(value, "products")
      )
        throw Error();
      // Use the reader's null-prototype record. A missing charge must stay
      // unknown even if another script has added a property to Object.prototype.
      [row] = merchant(line, "json");
    } catch {
      check(false, "JSON 한 행에 중복 키 없이 상품 하나를 입력하세요.");
    }
    check(
      Object.keys(row).every((k) => allowed.has(k) && row[k] !== undefined),
      "지원하지 않는 필드나 배송 방식이 있습니다.",
    );
    check(
      identifier(row.item_id) && (missing(row.offer_id) || identifier(row.offer_id)),
      "상품 또는 오퍼 ID를 확인하세요.",
    );
    check(
      [row.title, row.description, row.brand, row.seller_name].every(label),
      "상품명·설명·브랜드·판매자 값을 확인하세요.",
    );
    check(
      Array.isArray(row.target_countries) &&
        row.target_countries.length === 1 &&
        row.target_countries[0] === "US",
      "미국 단일 대상만 지원합니다.",
    );
    check(
      row.listing_has_variations == null || row.listing_has_variations === false,
      "옵션이 없는 단품만 지원합니다.",
    );
    check(
      row.is_eligible_search == null || typeof row.is_eligible_search === "boolean",
      "검색 허용 여부를 확인하세요.",
    );
    check(stock.has(row.availability), "재고 상태를 확인하세요.");
    return row;
  }
  function address(value, check) {
    let key;
    if (label(value) && /^https:\/\/[^/]/i.test(value) && !/[\\\s#\x00-\x1f\x7f]/.test(value)) {
      try {
        const u = new URL(value);
        if (
          u.protocol === "https:" &&
          !u.username &&
          !u.password &&
          !/^https:\/\/[^/?]*@/i.test(value)
        ) {
          key = decodeURI(u.href);
        }
      } catch {
        // Native errors can include the input URL. Only emit a local message.
      }
    }
    check(key, "상품과 이미지에 올바른 HTTPS 주소가 필요합니다.");
    return key;
  }
  function cents(value, check) {
    const parts = typeof value === "string" && /^(0|[1-9][0-9]{0,9})\.([0-9]{2}) USD$/.exec(value);
    check(parts, "금액은 소수점 두 자리와 USD로 입력하세요.");
    return Number(parts[1]) * 100 + Number(parts[2]);
  }
  function observation(row, counts, check) {
    const regular = cents(row.price, check);
    const sale = missing(row.sale_price) ? null : cents(row.sale_price, check);
    const fee = missing(row.shipping_price) ? null : cents(row.shipping_price, check);
    check(
      regular > 0 && (sale === null || (sale > 0 && sale < regular)),
      "정상가와 할인가는 양수이며 할인가는 정상가보다 낮아야 합니다.",
    );
    const unit = sale ?? regular;
    check(unit + (fee ?? 0) < 1e12, "배송 포함 금액이 지원 범위를 넘습니다.");
    if (row.is_eligible_search === false || !["in_stock", "unknown"].includes(row.availability)) {
      counts.unavailable++;
      return null;
    }
    if (row.availability === "unknown") {
      counts.unknown++;
      return "?";
    }
    if (fee === null) counts.missingFee++;
    if (sale === null) counts.regular++;
    else counts.sale++;
    return [unit, fee];
  }
  function parse(texts) {
    let file = 1,
      line = 1;
    const check = (pass, message) => {
      if (!pass) throw Error("파일 " + file + " · " + line + "행 · " + message);
    };
    check(
      Array.isArray(texts) && texts.length >= 2 && texts.length <= 32,
      "전체 파일 2~32개를 시간순으로 선택하세요.",
    );
    const encoder = new TextEncoder();
    let bytes = 0;
    for (const text of texts) {
      check(
        typeof text === "string" && text.length <= maxFile,
        "파일당 최대 4 MiB의 텍스트를 사용하세요.",
      );
      const size = encoder.encode(text).length;
      check(size > 0 && size <= maxFile, "빈 파일 또는 4 MiB 초과 파일입니다.");
      bytes += size;
      check(bytes <= maxTotal, "전체 파일 크기가 16 MiB를 넘습니다.");
      file++;
    }
    const frames = [],
      counts = { regular: 0, sale: 0, unavailable: 0, unknown: 0, missingFee: 0 };
    const catalog = new Map(),
      ids = new Map(),
      urls = new Set();
    let seller;
    for (file = 1; file <= texts.length; file++) {
      const text = texts[file - 1],
        frame = [],
        seen = new Set();
      let start = 0;
      line = 0;
      while (start < text.length) {
        line++;
        check(line <= 2000, "파일당 상품은 최대 2,000개입니다.");
        const lf = text.indexOf("\n", start);
        const end = lf < 0 ? text.length : lf;
        const record = text.slice(
          start,
          lf >= 0 && end > start && text[end - 1] === "\r" ? end - 1 : end,
        );
        start = end + 1;
        check(
          !record.includes("\r") && record.trim().length > 0,
          "공백 행과 잘못된 줄바꿈은 허용하지 않습니다.",
        );
        const row = parseLine(record, check);
        const { item_id: id, url, seller_name: name } = row;
        const offer = missing(row.offer_id) ? null : row.offer_id;
        const key = address(url, check);
        address(row.image_url, check);
        if (seller === undefined) seller = name;
        check(name === seller, "한 판매자의 파일만 비교할 수 있습니다.");
        check(!seen.has(id), "같은 상품이 두 번 나옵니다.");
        seen.add(id);
        if (file === 1) {
          for (const token of [id, offer]) {
            if (token === null) continue;
            const normalized = token.toLowerCase();
            check(
              !ids.has(normalized) || ids.get(normalized) === id,
              "상품 또는 오퍼 ID가 서로 겹칩니다.",
            );
            ids.set(normalized, id);
          }
          check(!urls.has(key), "상품 주소가 서로 겹칩니다.");
          urls.add(key);
          catalog.set(id, { index: catalog.size, url, offer });
        }
        const original = catalog.get(id);
        check(
          original && original.url === url && original.offer === offer,
          "첫 파일과 상품·주소·오퍼가 다릅니다.",
        );
        frame[original.index] = observation(row, counts, check);
      }
      check(seen.size === catalog.size, "첫 파일의 상품이 빠졌습니다.");
      frames.push(frame);
    }
    return { frames, counts };
  }
  return Object.freeze({ parse });
})();
if (typeof module !== "undefined") module.exports = PatrolFeed;
