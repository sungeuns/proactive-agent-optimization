"use strict";

// Local merchant capacity estimate. No budgets, output rows or notifications.
const PoolPlan = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const csv = node ? require("./twin.js") : Twin;
  const dates = node ? require("./launch.js") : Launch;
  const feed = node ? require("./lantern_latch_feed.js") : LatchFeed;
  const slots = [2, 4, 8, 32];
  const identity = new Set([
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
  ]);
  function check(value, message = "상품 파일의 형식과 필수 열을 확인하세요.") {
    if (!value) throw new Error(message);
  }
  function breaks(value) {
    let count = 0;
    for (let i = 0; i < value.length; i++) {
      if (value[i] === "\r") {
        count++;
        if (value[i + 1] === "\n") i++;
      } else if (value[i] === "\n") count++;
    }
    return count;
  }
  function stamp(text, now) {
    // Twin skips blank records. The complete-snapshot reader must reject
    // those but preserve embedded line breaks in quoted descriptions.
    const first = text.match(/^[^\r\n]*/)[0];
    const rows = csv.records(text, first.includes("\t") ? "\t" : ",");
    const header = rows.next().value;
    check(header);
    const index = header.indexOf("observed_at");
    check(index >= 0, "모든 파일에 observed_at 열이 필요합니다.");
    const keys = header.flatMap((field, i) => (identity.has(field) ? [i] : []));
    let time = null,
      count = 0,
      lines = 1;
    for (const cells of rows) {
      check(++count <= 2000 && cells.length === header.length);
      for (const i of keys) {
        // Match the Python seller reader's stripped, printable identity.
        const value = cells[i];
        check(
          value.trim() === value &&
            !/[\p{C}\p{Z}]/u.test(value.replaceAll(" ", "")),
          feed.reasons.identity,
        );
      }
      lines++;
      for (const cell of cells) lines += breaks(cell);
      let at;
      try {
        at = dates.time(cells[index]);
      } catch {
        throw new Error(feed.reasons.time);
      }
      check(
        at * 1000 <= now && (time === null || time === at),
        feed.reasons.time,
      );
      time = at;
    }
    check(
      time !== null && lines === breaks(text) + Number(!/[\r\n]$/.test(text)),
      "빈 파일과 빈 행을 확인하세요.",
    );
    return time;
  }
  function compute(texts) {
    check(
      Array.isArray(texts) &&
        texts.length >= 2 &&
        texts.length <= feed.maxFiles,
      "파일 2~33장을 선택하세요.",
    );
    const now = Date.now(),
      utf8 = new TextEncoder();
    let bytes = 0;
    const sheets = Array.from(texts, (text) => {
      check(
        typeof text === "string" &&
          text.length <= feed.limit &&
          !/[\uD800-\uDFFF]/u.test(text) &&
          text.indexOf("\uFEFF", 1) === -1,
        "파일 크기와 UTF-8 인코딩을 확인하세요.",
      );
      const size = utf8.encode(text).length;
      bytes += size;
      check(
        size <= feed.limit && bytes <= 4 * feed.limit,
        "파일당 4 MiB, 합계 16 MiB까지 지원합니다.",
      );
      return { text, at: stamp(text, now) };
    });
    sheets.sort((a, b) => a.at - b.at);
    check(
      sheets.every(({ at }, i) => !i || at !== sheets[i - 1].at),
      "서로 다른 관측 시각의 파일을 선택하세요.",
    );
    const products = feed.read(sheets.map((s) => s.text));
    const items = products.length,
      observations = sheets.length;
    const simultaneous = Array(observations).fill(0);
    let depth = 0;
    for (const product of products) {
      check(!product.reason, feed.reasons[product.reason]);
      const kept = [];
      product.totals.forEach((total, i) => {
        while (kept.length && kept.at(-1) <= total) kept.pop();
        kept.push(total);
        depth = Math.max(depth, kept.length);
        simultaneous[i] += kept.length;
      });
    }
    const uniform = depth * items,
      shared = Math.max(...simultaneous);
    const fit = (needed) => slots.find((k) => k * items >= needed) ?? null;
    const summary = {
      items,
      observations,
      fixed_required: uniform,
      shared_required: shared,
      fixed_slots: fit(uniform),
      shared_slots: fit(shared),
      sent: false,
      may_display: false,
    };
    return { summary, simultaneous };
  }
  function analyze(texts) {
    return compute(texts).summary;
  }
  // Until the first cut, the unrestricted peak and a real book agree.
  // Expose aggregate breakpoints only. No prices, SKU keys or timestamps.
  function trial(texts) {
    const { summary, simultaneous } = compute(texts);
    const checks = [];
    for (let n = 2; n < summary.observations; n++) {
      const peak = Math.max(...simultaneous.slice(0, n));
      const pos = slots.findIndex((s) => s * summary.items >= peak);
      check(pos >= 0);
      const compare = (k) => {
        const cut = simultaneous.findIndex((v) => v > k * summary.items);
        return { slots: k, first_cut: cut < 0 ? null : cut + 1 };
      };
      checks.push({
        initial: n,
        chosen: compare(slots[pos]),
        extra: pos + 1 < slots.length ? compare(slots[pos + 1]) : null,
      });
    }
    return { summary, checks };
  }
  return Object.freeze({ analyze, trial });
})();
if (typeof module !== "undefined" && module.exports) module.exports = PoolPlan;
