"use strict";
// Local lab adapter for one trusted, settled, daily list. No network or dispatch.
const OfferBank = (() => {
  const check = (ok) => {
    if (!ok) throw Error("hold");
  };
  const money = (x) => Number.isSafeInteger(x) && x > 0 && x <= 1e12;
  const id = (x) =>
    typeof x === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$/.test(x);
  const modes = ["expire", "save", "excess", "joint"];
  function scope(x) {
    check(
      x &&
        id(x.shop) &&
        typeof x.zone === "string" &&
        /^[0-9]{5}$/.test(x.zone) &&
        x.currency === "KRW",
    );
  }
  function unique(a) {
    check(
      Array.isArray(a) &&
        a.length <= 256 &&
        a.every(id) &&
        new Set(a).size === a.length,
    );
  }
  function start(config) {
    scope(config);
    const { shop, zone, days, mode, limit, items, consent } = config;
    check(
      Number.isInteger(days) &&
        days >= 7 &&
        days <= 366 &&
        money(limit) &&
        consent === true &&
        modes.includes(mode),
    );
    unique(items);
    check(items.length > 0);
    return {
      shop,
      zone,
      days,
      currency: "KRW",
      mode,
      limit,
      items: items.slice(),
      consent,
      day: 0,
      grants: 0,
      spent: 0,
      left: items.map(() => 0),
      pool: 0,
      pending: [],
    };
  }
  function rows(x) {
    scope(x);
    check(
      Number.isInteger(x.day) &&
        x.day >= 1 &&
        x.day <= 366 &&
        Array.isArray(x.rows) &&
        x.rows.length <= 256,
    );
    for (const row of x.rows)
      check(
        Array.isArray(row) &&
          row.length === 3 &&
          id(row[0]) &&
          money(row[1]) &&
          money(row[2]),
      );
    unique(x.rows.map((r) => r[0]));
    return [["OfferBank1", x.shop, x.zone, x.day, x.currency], ...x.rows];
  }
  function encode(x, format) {
    const data = rows(x);
    if (format === "json") return JSON.stringify(data);
    check(format === "html");
    return (
      "<table>" +
      data
        .map(
          (r) => "<tr>" + r.map((v) => "<td>" + v + "</td>").join("") + "</tr>",
        )
        .join("") +
      "</table>"
    );
  }
  function decode(text) {
    check(typeof text === "string" && text.length > 0 && text.length < 65536);
    const html = text.startsWith("<table>");
    const list = html
      ? text
          .slice(11, -13)
          .split("</tr><tr>")
          .map((row, i) =>
            row
              .slice(4, -5)
              .split("</td><td>")
              .map((v, j) => ((i ? j > 0 : j === 3) ? Number(v) : v)),
          )
      : JSON.parse(text);
    check(Array.isArray(list) && Array.isArray(list[0]));
    const [, shop, zone, day, currency] = list[0];
    const packet = { shop, zone, day, currency, rows: list.slice(1) };
    check(encode(packet, html ? "html" : "json") === text);
    return packet;
  }
  function balance(s) {
    const funds = s.pool + s.left.reduce((a, b) => a + b, 0);
    check(
      s.spent >= 0 &&
        s.spent + funds <= s.grants &&
        s.pool >= 0 &&
        s.left.every((v) => v >= 0 && v <= 2),
    );
    return funds;
  }
  function advance(s, today) {
    const q = Math.min(Math.ceil(today / 7), Math.floor(s.days / 7)),
      n = s.items.length;
    // Expire the previous block even if no packet arrived at the boundary.
    while (s.grants < q * n) {
      s.grants += n;
      if (s.mode === "joint") s.pool = Math.min(2 * n, s.pool + n);
      else
        for (let i = 0; i < n; i++) {
          if (s.mode === "excess" && s.left[i] === 2)
            s.pool = Math.min(2, s.pool + 1);
          s.left[i] = Math.min(s.mode === "expire" ? 1 : 2, s.left[i] + 1);
        }
    }
    if (s.mode === "expire" && today > 7 * Math.floor(s.days / 7))
      s.left.fill(0);
  }
  function same(s, today, x) {
    check(
      x.shop === s.shop &&
        x.zone === s.zone &&
        x.currency === "KRW" &&
        x.day === today,
    );
  }
  function step(previous, today, text) {
    check(Number.isInteger(today) && today > 0);
    if (!previous.consent)
      return { state: previous, status: "off", requests: [] };
    if (today <= previous.day)
      return { state: previous, status: "replay", requests: [] };
    if (today > previous.days)
      return { state: stop(previous), status: "ended", requests: [] };
    const p = decode(text);
    same(previous, today, p);
    const state = {
      ...previous,
      left: previous.left.slice(),
      pending: [],
      day: today,
    };
    advance(state, today);
    const map = new Map(p.rows.map((r) => [r[0], r]));
    const events = [],
      requests = [];
    for (const [i, sku] of state.items.entries()) {
      const row = map.get(sku);
      if (!row) continue;
      const [, before, total] = row;
      if (before <= state.limit || total > state.limit) continue;
      let source;
      if (state.left[i]) {
        state.left[i]--;
        source = "own";
      } else if (state.pool) {
        state.pool--;
        source = "pool";
      } else {
        events.push({ sku, status: "empty" });
        continue;
      }
      state.spent++;
      state.pending.push({ sku, total });
      requests.push({
        shop: state.shop,
        zone: state.zone,
        currency: state.currency,
        day: today,
        sku,
        quantity: 1,
      });
      events.push({ sku, status: source });
    }
    balance(state);
    return {
      state,
      status: requests.length ? "inspect" : "quiet",
      events,
      requests,
    };
  }
  function finish(previous, today, bills) {
    check(Number.isInteger(today) && today >= previous.day);
    if (!previous.consent || !previous.pending.length)
      return { state: previous, status: "hold", candidates: [], review: [] };
    const state = { ...previous, pending: [] },
      candidates = [],
      review = [];
    if (today > state.day) return { state, status: "late", candidates, review };
    check(Array.isArray(bills) && bills.length <= previous.pending.length);
    unique(bills.map((b) => b.sku));
    const wanted = new Set(previous.pending.map((p) => p.sku));
    const bySku = new Map();
    for (const b of bills) {
      same(state, today, b);
      check(wanted.has(b.sku));
      bySku.set(b.sku, b);
    }
    for (const { sku, total } of previous.pending) {
      const b = bySku.get(sku);
      let status = "candidate";
      if (!b || b.available !== true) status = "unavailable";
      else if (b.quantity !== 1 || b.total !== total || !money(b.total))
        status = "mismatch";
      else
        candidates.push({
          shop: state.shop,
          zone: state.zone,
          currency: "KRW",
          day: today,
          sku,
          total,
        });
      review.push({ sku, status });
    }
    return {
      state,
      status: candidates.length ? "candidate" : "hold",
      candidates,
      review,
    };
  }
  function stop(s) {
    return { day: s.day, consent: false, pending: [] };
  }
  return { start, encode, decode, step, finish, balance, stop, modes };
})();
if (typeof module !== "undefined") module.exports = OfferBank;
