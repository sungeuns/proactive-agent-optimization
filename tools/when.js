"use strict";
// All times use the caller's integer clock. An interval excludes its right end.
// Selection never authorizes an alert, a listing request, or a cart operation.
const When = (() => {
  const check = (ok) => {
    if (!ok) throw new Error("상품 ID, 공개 시각, 조회 후보와 횟수를 확인하세요.");
  };
  const id = (x) => typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(x);
  const clock = (n) => Number.isSafeInteger(n) && n >= 0;
  function plan({ slots, budget, windows, reserve = 0, preferStarts = false }) {
    check(typeof preferStarts === "boolean");
    check(Array.isArray(slots) && slots.length > 0 && slots.length <= 1024);
    const m = slots.length;
    for (let i = 0; i < m; i++) check(clock(slots[i]) && (!i || slots[i - 1] < slots[i]));
    check(clock(reserve) && clock(budget) && budget <= Math.min(m, 32));
    check(Array.isArray(windows) && windows.length <= 2000);
    const seen = new Set();
    const spans = [];
    // The count of exact starts cannot exceed the number of windows, so
    // one additional covered interval always outweighs every tie-break.
    const unit = windows.length + 1;
    const opening = new Uint16Array(m + 1);
    for (const w of windows) {
      check(Array.isArray(w) && w.length === 3);
      const [sku, start, end] = w;
      check(id(sku) && !seen.has(sku.toLowerCase()) && clock(start) && clock(end) && start < end);
      seen.add(sku.toLowerCase());
      const first = slots.findIndex((t) => t >= start);
      if (first < 0 || slots[first] >= end - reserve) continue;
      const last = slots.findLastIndex((t) => t < end - reserve);
      spans.push([sku, first + 1, last + 1]);
      if (preferStarts && slots[first] === start) opening[first + 1]++;
    }
    // For consecutive choices j < i, a window containing i is new exactly
    // when it starts after j. Precompute the corresponding suffix counts.
    const gains = [null];
    for (let i = 1; i <= m; i++) {
      const count = new Uint16Array(i + 1);
      for (const [, left, right] of spans) if (left <= i && i <= right) count[left]++;
      for (let j = i - 1; j >= 0; j--) count[j] += count[j + 1];
      gains.push(count);
    }
    const parent = [null];
    let prior = [{ score: 0, cost: 0 }];
    for (let b = 1; b <= budget; b++) {
      const next = [],
        back = new Int16Array(m + 1);
      for (let i = b; i <= m; i++) {
        let best = -1,
          cost = Infinity;
        for (let j = b - 1; j < i && j < prior.length; j++) {
          const score = prior[j].score + unit * gains[i][j + 1] + opening[i];
          const value = prior[j].cost + (i - j) ** 2;
          if (score > best || (score === best && value < cost)) {
            best = score;
            cost = value;
            back[i] = j;
          }
        }
        next[i] = { score: best, cost };
      }
      parent.push(back);
      prior = next;
    }
    let at = 0,
      count = -1,
      gap = Infinity;
    for (let i = budget; i < prior.length; i++) {
      const { score, cost } = prior[i];
      const value = cost + (m + 1 - i) ** 2;
      if (score > count || (score === count && value < gap)) {
        count = score;
        gap = value;
        at = i;
      }
    }
    const positions = [];
    for (let b = budget; b > 0; b--) {
      positions.unshift(at);
      at = parent[b][at];
    }
    const times = positions.map((i) => slots[i - 1]);
    const covered = spans
      .filter(([, l, r]) => positions.some((i) => l <= i && i <= r))
      .map((row) => row[0]);
    check(covered.length === Math.floor(count / unit));
    return { times, covered, gap, reachable: spans.length };
  }
  const adapter = typeof module === "undefined" ? Launch : require("./launch.js");
  const horizon = 30 * 86400;
  // Merchant IDs must already mean the same thing as local item codes.
  // Only import future scheduled sales. Discard names, prices and other columns.
  // Refuse ambiguous alternate spellings of market fields. Import simple
  // flat headers only. The shared reader still handles quoting in the rows.
  function marketKeys(keys, allowed) {
    for (const k of keys)
      if (
        ["feedlabel", "saleprice", "price", "currencycode"].includes(
          k.toLowerCase().replace(/[^a-z]/g, ""),
        )
      )
        check(allowed.includes(k));
  }
  function importRows(source, kind, created, scope) {
    const report = adapter.audit({ source, kind, now: created });
    check(report.rows === report.clock.length);
    const rows = adapter.merchant(source, kind);
    if (kind === "json") {
      for (const row of rows) {
        marketKeys(Object.keys(row), ["feedLabel"]);
        marketKeys(Object.keys(row.productAttributes), ["price", "salePrice"]);
        for (const value of [row.productAttributes.price, row.productAttributes.salePrice])
          if (value !== undefined && value !== null) marketKeys(Object.keys(value), ["currencyCode"]);
      }
    } else {
      const header = source
        .replace(/^\uFEFF/, "")
        .split(/[\r\n]/, 1)[0]
        .split(kind === "csv" ? "," : "\t");
      const keys = header.map((k) => k.replace(/^"([^"]+)"$/, "$1"));
      check(keys.every((k) => k && !k.includes('"')));
      marketKeys(keys, ["feed_label", "price", "sale_price"]);
    }
    const windows = rows.map(({ offerId, feedLabel, productAttributes: a }) => {
      if (feedLabel !== undefined) check(feedLabel === context(scope).country);
      for (const price of [a.price, a.salePrice])
        if (price !== undefined) {
          const currency = context(scope).currency;
          if (kind === "json") check(price && price.currencyCode === currency);
          else
            check(
              typeof price === "string" &&
                /^[0-9]+(?:[.][0-9]+)? [A-Z]{3}$/.test(price) &&
                price.endsWith(" " + currency),
            );
        }
      const term = a.salePriceEffectiveDate;
      return [offerId, adapter.time(term.startTime), adapter.time(term.endTime)];
    });
    validate(windows, created);
    return windows;
  }
  function validate(windows, created) {
    check(clock(created) && created >= 946684800 && created < 4102444800);
    check(Array.isArray(windows) && windows.length > 0 && windows.length <= 2000);
    const seen = new Set();
    for (const row of windows) {
      check(Array.isArray(row) && row.length === 3);
      const [sku, s, e] = row;
      check(id(sku) && !seen.has(sku.toLowerCase()) && clock(s) && clock(e));
      check(created < s && s <= created + horizon && s < e && e <= created + 2 * horizon);
      seen.add(sku.toLowerCase());
    }
  }
  function context(scope) {
    check(scope && Object.keys(scope).length === 4);
    const { store, country, currency, edition } = scope;
    check(
      id(store) &&
        id(edition) &&
        ["KR-KRW", "JP-JPY", "US-USD", "MY-MYR", "DE-EUR"].includes(country + "-" + currency),
    );
    check(
      typeof country === "string" &&
        country.length === 2 &&
        typeof currency === "string" &&
        currency.length === 3,
    );
    return { store, country, currency, edition };
  }
  function publish({ scope, created, windows, approved }) {
    check(approved === true);
    validate(windows, created);
    return JSON.stringify({ v: "when-1", scope: context(scope), created, windows });
  }
  function review(text, settings) {
    const { scope, created, items, approved, registeredAt, until, slots, budget, reserve } = settings;
    check(typeof text === "string" && text.length <= 512 * 1024 && approved === true);
    const data = JSON.parse(text);
    check(text === publish({ scope, created, windows: data.windows, approved: true }));
    check(
      clock(registeredAt) && clock(until) && registeredAt < until && until <= created + 2 * horizon,
    );
    check(Array.isArray(items) && items.length > 0 && items.length <= 2000);
    const own = new Set(items);
    check(
      own.size === items.length &&
        Array.from(items).every(id) &&
        new Set(items.map((x) => x.toLowerCase())).size === items.length,
    );
    check(
      clock(reserve) &&
        reserve > 0 &&
        Array.isArray(slots) &&
        slots.every((s) => s >= Math.max(created, registeredAt) && s < until - reserve),
    );
    const windows = data.windows.filter((row) => own.has(row[0]));
    const selected = plan({ slots, budget, reserve, windows, preferStarts: settings.preferStarts });
    return { ...selected, withoutNotice: items.length - windows.length };
  }
  return Object.freeze({ plan, importRows, publish, review, context });
})();
if (typeof module !== "undefined") module.exports = When;
