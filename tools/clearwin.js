"use strict";

// A missing coupon is strictly behind the second visible coupon in its group.
// If even that second coupon cannot win, no missing row can win this instant.
const ClearWin = (() => {
  const split = typeof module === "undefined" ? SplitFare : require("./splitfare.js");
  const relay = typeof module === "undefined" ? RelayTime : require("./relaytime.js");
  const money = (typeof module === "undefined" ? Patience : require("./patience.js")).money;
  function check(ok) {
    if (!ok) throw Error("쿠폰 자료, 확인 시간과 판매 조건을 확인하세요.");
  }
  function time(n) {
    return Number.isSafeInteger(n) && n >= 0;
  }
  const earlier = (a, b) =>
    a.cost !== b.cost
      ? a.cost < b.cost
      : a.expires !== b.expires
        ? a.expires > b.expires
        : a.id < b.id;
  function compile(info, rows, count, q) {
    const { blocked, groups, complete, shifted } = split.details(info, rows, count, q);
    const { currency, price, reserve } = info;
    const { fee, threshold, basis, ceiling, ready, until } = q;
    const { parse, print } = money(currency),
      cap = parse(ceiling),
      p = parse(price),
      min = parse(threshold),
      f = parse(fee);
    check(cap > 0n);
    const allowed = rows.filter((r) => !blocked.has(r.id.toLowerCase()));
    const table = relay.compile({ currency, price, reserve, fee, threshold, basis, offers: allowed });
    const plain = parse(table.plain);
    const stop = until - reserve;
    // Scan the five sorted timelines once. No loop over elapsed seconds.
    const lists = [table.windows, ...groups.flatMap((g) => [g.windows, g.alternatives])];
    const pos = lists.map(() => 0),
      spans = [],
      confirmed = [];
    function cost(row) {
      const net = p - parse(row.amount);
      return net + ((basis === "before" ? p : net) < min ? f : 0n);
    }
    function add(start, end, state, row, bound, uncertain) {
      const last = spans.at(-1);
      if (
        last &&
        last.state === state &&
        last.id === row?.id &&
        last.bound === bound &&
        last.uncertain === uncertain
      ) {
        last.end = end;
        return;
      }
      const span = { start, end, state, bound, uncertain };
      if (row)
        Object.assign(span, {
          id: row.id,
          amount: row.amount,
          total: row.total,
          expires: row.expires,
        });
      spans.push(span);
      if (row) confirmed.push(span);
    }
    let start = ready;
    while (start < stop) {
      let end = stop;
      const active = lists.map((list, i) => {
        while (pos[i] < list.length && list[pos[i]].end <= start) pos[i]++;
        const row = list[pos[i]];
        if (!row) return;
        if (row.start > start) {
          end = Math.min(end, row.start);
          return;
        }
        end = Math.min(end, row.end);
        return row;
      });
      const best =
        active[0] && parse(active[0].total) <= cap
          ? { ...active[0], cost: parse(active[0].total) }
          : null;
      let border = null;
      if (!complete && !shifted) {
        for (const i of [1, 3]) {
          const a = active[i],
            b = active[i + 1];
          if (!a || !b || !blocked.has(a.id.toLowerCase()) || !blocked.has(b.id.toLowerCase()))
            continue;
          const rival = { ...b, cost: cost(b) };
          if (!border || earlier(rival, border)) border = rival;
        }
      }
      const unknown =
        (!complete && shifted) ||
        !!(border && border.cost < plain && border.cost <= cap && (!best || earlier(border, best)));
      add(
        start,
        end,
        unknown ? "unknown" : best ? "ready" : "none",
        unknown ? null : best,
        border ? print(border.cost) : null,
        (!complete && shifted) || !!border,
      );
      start = end;
    }
    const first = (a, n) => {
      let lo = 0,
        hi = a.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (a[mid].end <= n) lo = mid + 1;
        else hi = mid;
      }
      return a[lo];
    };
    function current(now) {
      check(time(now));
      const span = first(spans, now);
      if (!span || now < span.start) return null;
      return Object.freeze({ ...span });
    }
    function next(now) {
      check(time(now));
      const s = first(confirmed, now);
      return s
        ? Object.freeze({
            at: Math.max(now, s.start),
            id: s.id,
            total: s.total,
            amount: s.amount,
            expires: s.expires,
          })
        : null;
    }
    return Object.freeze({ current, next });
  }
  function demo({ fee = "12000", wake = 52, arrival = 60 } = {}) {
    check(time(wake) && time(arrival) && wake <= 60 && arrival <= 60);
    const info = {
      currency: "KRW",
      price: "110000",
      threshold: "100000",
      fee: "6000",
      basis: "after",
      reserve: 5,
    };
    const q = {
      fee,
      threshold: "100000",
      basis: "after",
      ceiling: "101000",
      exclude: ["A", "B"],
      ready: 0,
      until: 60,
    };
    const rows = [18000, 17000, 16000, 10000, 9000, 8000].map((v, i) => ({
      id: "ABCDEF"[i],
      amount: String(v),
      start: 0,
      end: 60,
    }));
    const short = compile(info, split.retain(info, rows), rows.length, q);
    const all = compile(info, rows, rows.length, q);
    function pick(r) {
      return r && { at: r.at, id: r.id, total: r.total };
    }
    const before = pick(all.next(Math.max(wake, arrival)));
    const current = short.next(wake);
    return {
      before,
      after: current && current.at < arrival ? pick(current) : before,
      bound: short.current(0).bound,
      stop: 60 - info.reserve,
    };
  }
  return Object.freeze({ compile, demo });
})();
if (typeof module !== "undefined") module.exports = ClearWin;
