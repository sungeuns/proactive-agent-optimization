"use strict";
// The input is a contiguous sequence of comparable observations, never a promise
// about events between them. All ordinals in the library are zero based.
const CatchProof = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const shop = node ? require("./twin.js") : Twin;
  const naver = node
    ? require("./catch-proof-naver.js")
    : globalThis.CatchProofNaver;
  const money = (node ? require("./patience.js") : Patience).money;
  const mib = 1024 * 1024;
  function check(ok, message = "같은 매장의 시점별 상품 파일을 확인하세요.") {
    if (!ok) throw Error(message);
  }
  function analyze(prices) {
    const n = prices.length;
    check(Array.isArray(prices) && n >= 2 && n <= 32);
    const last = n - 1;
    let high = prices[last],
      peak = last;
    const bands = [],
      keep = new Set([0, last]);
    check(typeof high === "bigint" && high > 0n);
    for (let i = last - 1; i >= 0; i--) {
      const p = prices[i];
      check(typeof p === "bigint" && p > 0n);
      if (p <= high) continue;
      // p is the last amount above each of these limits. Even on a plateau
      // the next observation's original ordinal is part of the evidence.
      bands.push({ lo: high, hi: p, at: i + 1 });
      keep.add(i);
      keep.add(i + 1);
      high = p;
      peak = i;
    }
    const hiddenFrom = prices[0] > prices[last] ? prices[0] : prices[last];
    const lateFrom =
      prices[last - 1] > prices[last] ? prices[last - 1] : prices[last];
    return {
      prices: prices.slice(),
      bands,
      keep: [...keep].sort((a, b) => a - b),
      suffix: n - peak,
      hidden: high > hiddenFrom ? [hiddenFrom, high] : null,
      late: prices[0] > lateFrom ? [lateFrom, prices[0]] : null,
    };
  }

  function compare(texts, source, currency, confirmed) {
    check(confirmed === true, "상품 조건과 파일 순서를 먼저 확인하세요.");
    check(source === "shopify" || (source === "naver" && currency === "KRW"));
    check(
      Array.isArray(texts) && texts.length >= 2 && texts.length <= 32,
      "2~32개 파일을 선택하세요.",
    );
    const { parse } = money(currency);
    const series = new Map();
    const checks = [];
    let bytes = 0;
    for (const [i, text] of texts.entries()) {
      const msg = i + 1 + "번째 파일";
      check(
        typeof text === "string" &&
          text.length <= 16 * mib &&
          !/[\u0000\ufffd]/u.test(text),
        msg + "의 UTF-8 인코딩과 크기를 확인하세요.",
      );
      const size = new TextEncoder().encode(text).length;
      bytes += size;
      check(
        size <= (source === "naver" ? 8 : 16) * mib && bytes <= 64 * mib,
        msg + "의 크기 또는 합계 64 MiB 제한을 확인하세요.",
      );
      let view;
      try {
        view =
          source === "naver"
            ? naver.parse(text)
            : shop.localSnapshot(text, currency, true);
      } catch {
        throw Error(
          msg +
            (source === "naver"
              ? "은 단일 페이지 상품 목록 응답이어야 합니다. 원상품·채널 번호, 중복 키와 페이지 정보를 확인하세요."
              : "의 Shopify 열 이름·따옴표·누락된 값을 확인하세요."),
        );
      }
      check(view.total <= 50000, msg + "에서 상품 5만 행을 초과했습니다.");
      checks.push({
        total: view.total,
        usable: view.products.length,
        reasons: view.reasons,
      });
      for (const [id, price, identity] of view.products) {
        if (i === 0) series.set(id, { identity, prices: [] });
        const row = series.get(id);
        if (!row || row.identity !== identity || row.prices.length !== i)
          continue;
        row.prices.push(parse(price));
      }
    }
    const rows = [],
      kept = new Set();
    let hidden = 0,
      late = 0,
      records = 0,
      active = 0;
    for (const [id, entry] of series) {
      if (entry.prices.length !== texts.length) continue;
      const row = analyze(entry.prices);
      rows.push({ id, ...row });
      if (row.bands.length) active++;
      if (row.hidden) hidden++;
      if (row.late) late++;
      records += row.keep.length;
      for (const i of row.keep) kept.add(i);
    }
    // Count exclusions relative to the final export. Discontinued items
    // present only in older files cannot be treated as current offers.
    const total = checks.at(-1).total;
    return {
      rows,
      checks,
      currency,
      source,
      total,
      held: total - rows.length,
      hidden,
      late,
      active,
      records,
      files: [...kept].sort((a, b) => a - b),
    };
  }

  function replay(row, cap) {
    check(typeof cap === "bigint" && cap > 0n);
    const p = row.prices,
      last = p.length - 1;
    return {
      endPoints: p[0] > cap && p[last] <= cap ? last : null,
      all: row.bands.find((b) => b.lo <= cap && cap < b.hi)?.at ?? null,
    };
  }
  return Object.freeze({ analyze, compare, replay, money });
})();
if (typeof module !== "undefined" && module.exports)
  module.exports = CatchProof;
