"use strict";

// Local, one unit, one KR flat rate. The file order defines observation numbers,
// never store revision IDs or wall-clock delivery authority.
const LatchFeed = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const csv = node ? require("./twin.js") : Twin;
  const dates = node ? require("./launch.js") : Launch;
  const limit = 4 * 1024 * 1024,
    maxRows = 2000,
    maxFiles = 33;
  const reasons = {
    id: "상품 ID를 영문·숫자로 시작하는 50자 이내 영문·숫자·점·밑줄·하이픈으로 확인하세요.",
    duplicate: "중복 ID 또는 대소문자만 다른 ID를 분리하세요.",
    missing: "이 파일에 상품이 없습니다. 모든 시점에 같은 ID가 있어야 합니다.",
    identity: "링크·상품 식별자·언어·판매 지역이 유지되는지 확인하세요.",
    stock: "각 시점의 재고를 확인하세요. in_stock만 비교합니다.",
    shipping: "한국 단일 배송비를 명시하세요. 무료도 0 KRW가 필요합니다.",
    conditions:
      "조건부 배송·혜택 또는 지원하지 않는 열이 있습니다. 실제 결제 조건을 확인하세요.",
    price: "정가는 양의 정수 원화, 할인가는 정가 미만이어야 합니다.",
    time: "행사 기간과 각 관측 시각의 시간대·순서·종료 경계를 확인하세요.",
  };
  function check(test, message) {
    if (!test) throw new Error(message);
  }
  const identity = [
    "link",
    "gtin",
    "mpn",
    "brand",
    "item_group_id",
    "feed_label",
    "content_language",
    "size",
    "color",
    "condition",
    "target_country",
    "channel",
    "material",
    "pattern",
    "gender",
    "age_group",
    "identifier_exists",
    "mobile_link",
  ];
  const known = new Set([
    ...identity,
    "id",
    "price",
    "sale_price",
    "availability",
    "observed_at",
    "sale_price_effective_date",
    "shipping",
    "shipping(country:price)",
    "title",
    "description",
    "image_link",
    "google_product_category",
    "product_type",
    "additional_image_link",
    "custom_label_0",
    "custom_label_1",
    "custom_label_2",
    "custom_label_3",
    "custom_label_4",
  ]);
  const amount = (value) =>
    /^(0|[1-9]\d{0,11})(?:\.0{1,2})? KRW$/.test(value)
      ? Number(value.split(" ")[0])
      : null;
  function point(row, headers) {
    const id = row.id;
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/.test(id))
      return { id, reason: "id" };
    if (!/^in[ _]stock$/i.test(row.availability))
      return { id, reason: "stock" };
    if (headers.some((key) => !known.has(key) && row[key]))
      return { id, reason: "conditions" };
    const simple = row["shipping(country:price)"];
    const value =
      simple === undefined
        ? /^KR:::(.*)$/.exec(row.shipping)
        : /^KR:(.*)$/.exec(simple);
    const shipping = value && amount(value[1]);
    if (shipping === null) return { id, reason: "shipping" };
    let price = amount(row.price);
    const sale = row.sale_price ? amount(row.sale_price) : null;
    if (!price || (row.sale_price && (!sale || sale >= price)))
      return { id, reason: "price" };
    let stamp = null;
    try {
      if (row.observed_at) stamp = dates.time(row.observed_at);
      if (row.sale_price_effective_date) {
        const parts = row.sale_price_effective_date.split("/");
        if (!sale || stamp === null || parts.length !== 2)
          return { id, reason: "time" };
        const [from, to] = parts.map(dates.time);
        if (from >= to || stamp === to) return { id, reason: "time" };
        if (from <= stamp && stamp < to) price = sale;
      } else if (sale) price = sale;
    } catch {
      return { id, reason: "time" };
    }
    if (price + shipping >= 1e12) return { id, reason: "price" };
    if (
      (row.target_country && row.target_country !== "KR") ||
      (row.channel && row.channel.toLowerCase() !== "online")
    )
      return { id, reason: "identity" };
    return {
      id,
      stamp,
      identity: JSON.stringify(identity.map((k) => row[k] || "")),
      price,
      shipping,
      total: price + shipping,
    };
  }
  function table(text, all) {
    check(
      typeof text === "string" &&
        text.length <= limit &&
        new TextEncoder().encode(text).length <= limit,
      "파일당 최대 4 MiB입니다.",
    );
    const first = text.match(/^[^\r\n]*/)[0];
    const iter = csv.records(text, first.includes("\t") ? "\t" : ",");
    const headers = iter.next().value;
    check(
      headers &&
        headers.every((k) => /^[a-z][a-z0-9_]*(?:\([a-z_:]+\))?$/.test(k)) &&
        new Set(headers).size === headers.length,
      "영문 소문자 열 이름과 중복 열을 확인하세요.",
    );
    check(
      headers.includes("id") && headers.includes("price"),
      "id와 price 열이 필요합니다.",
    );
    check(
      headers.filter((k) => /^shipping(\(|$)/.test(k)).length <= 1,
      "여러 배송비 열은 비교할 수 없습니다.",
    );
    const rows = new Map();
    let count = 0;
    for (const cells of iter) {
      check(cells.length === headers.length, "열 개수가 다른 행이 있습니다.");
      check(++count <= maxRows, "파일당 최대 2,000행입니다.");
      const row = Object.fromEntries(headers.map((k, i) => [k, cells[i]]));
      check(
        row.id &&
          row.id.trim() === row.id &&
          row.id.length <= 128 &&
          !/[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/u.test(
            row.id,
          ),
        "빈 ID 또는 잘못된 공백·제어 문자가 있습니다.",
      );
      const key = row.id.toLowerCase();
      if (!all.has(key)) all.set(key, row.id);
      check(all.size <= maxRows, "서로 다른 상품은 최대 2,000개입니다.");
      rows.set(
        key,
        rows.has(key)
          ? { id: row.id, reason: "duplicate" }
          : point(row, headers),
      );
    }
    check(count, "상품 행이 없습니다.");
    return rows;
  }

  function history(id, points) {
    const timed = points.some((p) => p?.stamp != null);
    for (const [i, p] of points.entries()) {
      let reason = "";
      if (!p) reason = "missing";
      else if (p.id !== id) reason = "duplicate";
      else if (p.reason) reason = p.reason;
      else if (p.identity !== points[0].identity) reason = "identity";
      else if (
        timed &&
        (p.stamp === null || (i && p.stamp <= points[i - 1].stamp))
      )
        reason = "time";
      if (reason) return { id, reason, issueAt: i + 1, origin: null };
    }
    const stack = [];
    const totals = points.map((p) => p.total);
    totals.forEach((total, i) => {
      while (stack.length && stack.at(-1)[1] <= total) stack.pop();
      stack.push([i + 1, total]);
    });
    return {
      id,
      reason: "",
      totals,
      stamps: points.map((p) => p.stamp),
      stack,
      prices: points.map((p) => p.price),
      fees: points.map((p) => p.shipping),
    };
  }
  function read(files) {
    check(
      Array.isArray(files) && files.length >= 2 && files.length <= maxFiles,
      "파일 2~33장을 선택하세요.",
    );
    const all = new Map();
    let bytes = 0;
    const sheets = Array.from(files, (text, i) => {
      try {
        check(
          typeof text === "string" && text.length <= limit,
          "파일당 최대 4 MiB입니다.",
        );
        bytes += new TextEncoder().encode(text).length;
        check(bytes <= 4 * limit, "합계 16 MiB까지 지원합니다.");
        return table(text, all);
      } catch (e) {
        throw new Error(i + 1 + "번 파일 · " + e.message);
      }
    });
    return Array.from(all, ([key, id]) =>
      history(
        id,
        sheets.map((s) => s.get(key)),
      ),
    );
  }
  function score(products, cap, series) {
    check(
      Number.isSafeInteger(cap) && cap > 0 && cap < 1e12,
      "예산에 1~12자리 양의 정수를 입력하세요.",
    );
    check(
      typeof series === "string" &&
        /^[A-Za-z][a-zA-Z0-9_.-]{0,47}$/.test(series),
      "실습 식별자를 확인하세요.",
    );
    return products.map((p) => {
      if (p.reason) return p;
      const { id, totals, stack } = p;
      const seq = totals.length;
      const inside = totals.at(-1) <= cap;
      const over = stack.findLast((pair) => pair[1] > cap);
      const origin = inside && over ? over[0] + 1 : null;
      const latestOnly = inside && totals[0] > cap;
      const lastTwo = inside && totals.at(-2) > cap;
      const board = {
        first: 1,
        item: 1,
        peaks: [["00000", "99999", stack]],
        seq,
        series,
        sku: id,
      };
      const watch = {
        cap,
        code: "00000",
        expected: seq,
        item: 1,
        seq: 1,
        series,
        sku: id,
      };
      const publicHtml =
        "<table><caption>OfferWatch · KRW · " +
        series +
        " 1 " +
        id +
        " 1 " +
        seq +
        "</caption><tr><th>From</th><th>To</th><th>Revision and delivered total (KRW)</th></tr><tr><td>00000</td><td>99999</td><td>" +
        stack.map((pair) => pair.join("=")).join(" ") +
        "</td></tr></table>";
      return {
        ...p,
        origin,
        latestOnly,
        lastTwo,
        publicJson: JSON.stringify(board),
        publicHtml,
        watchJson: JSON.stringify(watch),
      };
    });
  }
  const compare = (files, cap, series) => score(read(files), cap, series);
  // A public file must never reflect ordering by a person's budget or interests.
  function catalog(rows) {
    const lines = rows
      .filter((p) => !p.reason)
      .sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
      .map((p) => p.publicJson);
    check(lines.length, "비교 가능한 상품이 없습니다.");
    return lines.join("\n") + "\n";
  }
  function watches(rows, raw) {
    check(
      typeof raw === "string" && raw.length <= 144000,
      "관심 목록이 너무 깁니다.",
    );
    const byId = new Map(rows.map((p) => [p.id, p]));
    const seen = new Set();
    const lines = raw.replace(/\r?\n$/, "").split(/\r?\n/);
    check(lines.length <= maxRows, "목록은 최대 2,000줄입니다.");
    return (
      lines
        .map((line, i) => {
          const m =
            /^([A-Za-z0-9][A-Za-z0-9._-]{0,49})[ \t]+([1-9]\d{0,11})$/.exec(
              line,
            );
          const row = m && byId.get(m[1]);
          check(
            row && !row.reason && !seen.has(row.id),
            i + 1 + "번째 줄의 상품 ID, 중복, 보류 여부와 예산을 확인하세요.",
          );
          seen.add(row.id);
          const watch = JSON.parse(row.watchJson);
          watch.cap = Number(m[2]);
          return JSON.stringify(watch);
        })
        .join("\n") + "\n"
    );
  }
  return Object.freeze({
    compare,
    read,
    score,
    reasons,
    maxFiles,
    limit,
    catalog,
    watches,
  });
})();
if (typeof module !== "undefined" && module.exports) module.exports = LatchFeed;
