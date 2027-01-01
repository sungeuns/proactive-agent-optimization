"use strict";
// Offline intake only. No account, submission, or alert authority.
const ShelfStart = ((parser) => {
  const check = (ok, msg) => {
    if (!ok) throw Error(msg);
  };
  const token = (s) =>
    typeof s === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(s);
  const money = (s) => /^[1-9]\d{0,9}$/.test(s);
  const amount = (n) => Number.isSafeInteger(n) && n >= 0 && n < 1e10;
  function ingest(files) {
    check(
      [1, 3].includes(files.length),
      "현재 파일 한 장 또는 같은 매장의 파일 세 장을 골라 주세요.",
    );
    const maps = files.map((raw) => {
      const map = parser.csv(raw);
      check(
        map.size <= 128,
        "한 매장에서 단순 상품을 최대 128개까지 골라 내보내세요.",
      );
      const seen = new Set();
      for (const [id, row] of map) {
        const sku = row[2];
        check(
          id < 1e10 && token(sku) && !seen.has(sku.toLowerCase()),
          "상품 번호와 SKU를 점검하세요. 중복과 비표준 문자는 보류합니다.",
        );
        seen.add(sku.toLowerCase());
      }
      return map;
    });
    const latest = maps.at(-1);
    check(
      maps.every((m) => m.size === latest.size),
      "각 시점의 상품 목록을 일치시켜 주세요.",
    );
    return [...latest]
      .map(([id, row]) => {
        const sku = row[2];
        const points = maps.map((m) => {
          const r = m.get(id);
          check(
            r?.[2] === sku,
            "상품 번호와 SKU가 바뀌었습니다. 승인 목록을 다시 확인하세요.",
          );
          const [
            ,
            type,
            ,
            published,
            visible,
            start,
            end,
            tax,
            available,
            stock,
            back,
            sale,
            regular,
            shipping,
            parent,
          ] = r;
          check(
            type === "simple" &&
              published === "1" &&
              visible === "visible" &&
              !start &&
              !end &&
              tax === "none" &&
              back === "0" &&
              !shipping &&
              !parent,
            "공개·비과세 단순 상품만 지원합니다. 예약 할인, 배송 등급, 예약 주문은 제외하세요.",
          );
          check(
            /^(0|[1-9]\d{0,9})$/.test(stock) &&
              ["0", "1"].includes(available) &&
              (available === "1") === Number(stock) > 0,
            "재고 수량과 판매 가능 표시가 일치하는지 확인하세요.",
          );
          check(
            money(regular) &&
              (!sale || (money(sale) && Number(sale) < Number(regular))),
            "정상가와 더 낮은 할인가를 정수 원으로 입력해 주세요.",
          );
          return { unit: Number(sale || regular), stock: available === "1" };
        });
        return { sku, id, points };
      })
      .sort((a, b) => a.id - b.id);
  }
  function region(costs) {
    const high = Math.max(-1, ...costs.slice(0, -1).filter((x) => x != null));
    const current = costs.at(-1);
    return current != null && current < high ? [current, high] : null;
  }
  function compare(items, rates, cap, carts = null) {
    check(
      amount(cap) && Array.isArray(rates) && rates.every(amount),
      "배송비와 한도는 0 이상 10자리 이하 정수로 입력하세요.",
    );
    return items.map(({ sku, id, points }) => {
      check(points.length === rates.length, "시점마다 배송비를 확인하세요.");
      const quotes = points.map((p, i) => (p.stock ? p.unit + rates[i] : null));
      const actual = carts?.[sku];
      if (carts)
        check(
          Array.isArray(actual) &&
            actual.length === 3 &&
            points.length === 3 &&
            actual.every((v) => v === null || amount(v)),
          "장바구니 기록이 부족합니다.",
        );
      function hit(arr) {
        if (arr.length < 2) return null;
        const band = region(arr);
        return !!band && band[0] <= cap && cap < band[1];
      }
      const band = region(quotes);
      return {
        sku,
        id,
        quotes,
        band,
        guessed: hit(quotes),
        finalOnly: actual ? hit([...quotes.slice(0, -1), actual.at(-1)]) : null,
        actual: actual || null,
        matched: actual ? hit(actual) : null,
        two: actual ? hit([actual[0], actual.at(-1)]) : null,
      };
    });
  }
  function approval(items, ids, shop, zone) {
    check(
      token(shop) && typeof zone === "string" && /^\d{5}$/.test(zone),
      "매장 별칭과 다섯 자리 실험 구역을 확인하세요.",
    );
    const selected = items.filter((x) => ids.has(x.id));
    check(
      ids.size > 0 && ids.size === selected.length && ids.size <= 128,
      "실험할 상품을 선택하세요.",
    );
    return (
      "shop,sku,zone,id\n" +
      selected
        .map(({ id, sku }) => {
          check(
            Number.isSafeInteger(id) && id > 0 && id < 1e10 && token(sku),
            "상품 번호와 SKU를 확인하세요.",
          );
          return [shop, sku, zone, id].join(",") + "\n";
        })
        .join("")
    );
  }
  return { ingest, region, compare, approval };
})(typeof module === "undefined" ? Lead : require("./lead.js"));
if (typeof module !== "undefined") module.exports = ShelfStart;
