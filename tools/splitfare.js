"use strict";

// Fixed coupons on a single item. Each band has a constant shipping charge
// for a given buyer, so its order is independent of the actual flat rate.
const SplitFare = (() => {
  const relay = typeof module === "undefined" ? RelayTime : require("./relaytime.js");
  const money = (typeof module === "undefined" ? Patience : require("./patience.js")).money;
  const check = (ok) => {
    if (!ok) throw new Error("동일 상품, 정액 배송 규칙, 공개 원본과 제외 조건을 확인하세요.");
  };
  function names(ids) {
    check(Array.isArray(ids) && ids.length <= 50000);
    const seen = new Set();
    for (const id of ids) {
      check(typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$/.test(id));
      check(!seen.has(id.toLowerCase()));
      seen.add(id.toLowerCase());
    }
    return seen;
  }
  function bands(info, rows) {
    const { currency, price, threshold, reserve } = info;
    const { parse } = money(currency);
    check(Array.isArray(rows) && rows.length <= 50000);
    names(rows.map((r) => r.id));
    const boundary = parse(price) - parse(threshold);
    const groups = [[], []];
    for (const row of rows) groups[Number(parse(row.amount) > boundary)].push(row);
    // Zero shipping here keeps even currently unprofitable rows that can
    // win at another address. Discounts are strictly positive.
    return groups.map((offers) =>
      relay.compile(
        {
          currency,
          price,
          threshold,
          reserve,
          fee: "0",
          basis: "after",
          offers,
        },
        true,
      ),
    );
  }
  function retain(info, rows) {
    const keep = new Set();
    for (const { windows, alternatives } of bands(info, rows)) {
      for (const list of [windows, alternatives]) for (const r of list) keep.add(r.id);
    }
    // Never shorten retained rows to their winning intervals.
    return rows.filter((r) => keep.has(r.id));
  }
  function missing({ windows, alternatives }, blocked, from, stop) {
    let i = 0,
      j = 0;
    while (i < windows.length && j < alternatives.length) {
      const a = windows[i],
        b = alternatives[j];
      if (
        Math.max(from, a.start, b.start) < Math.min(stop, a.end, b.end) &&
        blocked.has(a.id.toLowerCase()) &&
        blocked.has(b.id.toLowerCase())
      )
        return true;
      if (a.end <= b.end) i++;
      if (b.end <= a.end) j++;
    }
    return false;
  }
  // Returned rows are valid only inside this local horizon. A hidden row
  // can never beat either visible leader while that leader is eligible.
  function details(info, rows, count, { fee, threshold, basis, exclude, ready, until }) {
    const { parse } = money(info.currency);
    const blocked = names(exclude);
    const groups = bands(info, rows);
    check(Number.isSafeInteger(count) && count >= rows.length && count <= 50000);
    check(Number.isSafeInteger(ready) && ready >= 0 && Number.isSafeInteger(until) && ready < until);
    check(parse(threshold) > 0n && ["before", "after"].includes(basis));
    parse(fee);
    return {
      blocked,
      groups,
      complete: count === rows.length,
      shifted: basis === "after" && parse(info.threshold) !== parse(threshold),
    };
  }
  function inspect(info, rows, count, q) {
    const { blocked, groups, complete, shifted } = details(info, rows, count, q);
    const needFull =
      !complete &&
      (shifted || groups.some((g) => missing(g, blocked, q.ready, q.until - info.reserve)));
    if (needFull) return { needFull, rows: null };
    return { needFull, rows: rows.filter((r) => !blocked.has(r.id.toLowerCase())) };
  }
  function demo({ fee = "12000", ceiling = "101000", exclude = [], allow = false } = {}) {
    const info = {
      currency: "KRW",
      price: "110000",
      threshold: "100000",
      basis: "after",
      reserve: 0,
      fee: "6000",
    };
    const rows = [18000, 17000, 16000, 10000, 9000, 8000].map((v, i) => ({
      id: "ABCDEF"[i],
      start: 0,
      end: 90,
      amount: String(v),
    }));
    const visible = retain(info, rows);
    const q = { ...info, fee, ceiling, exclude, ready: 0, until: 90 };
    const shared = relay.compile({ ...info, offers: rows }, true);
    const top = new Set([...shared.windows, ...shared.alternatives].map((r) => r.id));
    const short = rows.filter((r) => top.has(r.id));
    const result = inspect(info, visible, rows.length, q);
    const fullUsed = result.needFull && allow === true;
    const active = fullUsed ? inspect(info, rows, rows.length, q).rows : result.rows;
    function best(offers) {
      if (!offers) return null;
      const next = relay
        .compile({ ...info, fee, offers })
        .next({ ready: q.ready, until: q.until, ceiling });
      return next && { id: next.id, total: next.total, amount: next.amount };
    }
    return {
      plain: shared.plain,
      publicIds: visible.map((r) => r.id),
      needFull: result.needFull,
      fullUsed,
      selected: best(active),
      initial: best(inspect(info, short, short.length, q).rows),
    };
  }
  return Object.freeze({ retain, inspect, details, demo });
})();
if (typeof module !== "undefined") module.exports = SplitFare;
