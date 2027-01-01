"use strict";
// Merchant-only simulation. A single device follows each listed item.
const OfferWatchTopics = (() => {
  const hour = 3600000,
    week = 168 * hour,
    wait = 45 * 60000,
    limit = 8388608;
  const columns = [
    "item,low_krw,high_krw",
    "item,rev,at_ms,total_krw,in_stock",
  ];
  function need(value) {
    if (!value) throw new Error("hold");
  }
  function lines(raw) {
    need(
      typeof raw === "string" &&
        raw.length <= limit &&
        !raw.startsWith("\uFEFF\uFEFF"),
    );
    const text = raw.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
    need(/^[\x20-\x7e\n]+$/.test(text));
    const rows = text.split("\n");
    if (rows.at(-1) === "") rows.pop();
    const head = rows.shift(),
      n = columns.indexOf(head);
    need(n >= 0 && rows.length > 0 && rows.length <= (n === 0 ? 100 : 150000));
    const records = rows.map((line) => {
      need(line.length < 97);
      const row = line.split(",");
      need(row.length === (n ? 5 : 3) && /^[A-Z][A-Z0-9_]{0,31}$/.test(row[0]));
      return row;
    });
    return [n, records];
  }
  function num(s, zero = false) {
    need(/^(0|[1-9][0-9]{0,11})$/.test(s));
    const x = Number(s);
    need(x > 0 || zero);
    return x;
  }
  function costs(first, second) {
    const inputs = [lines(first), lines(second)].sort((a, b) => a[0] - b[0]);
    need(inputs[0][0] === 0 && inputs[1][0] === 1);
    const items = new Map();
    for (const [key, start, end] of inputs[0][1]) {
      const low = num(start),
        high = num(end);
      need(low <= high && !items.has(key));
      items.set(key, { i: items.size, low, high, rev: 0, t: -1, price: 0 });
    }
    const drops = [];
    for (const [key, revision, stamp, amount, stock] of inputs[1][1]) {
      const state = items.get(key),
        r = num(revision),
        t = num(stamp, true),
        price = num(amount);
      need(
        state &&
          state.rev + 1 === r &&
          stock === "1" &&
          t > state.t &&
          t <= week &&
          price !== state.price &&
          (r !== 1 || t === 0),
      );
      if (Math.max(price, state.low) <= Math.min(state.price - 1, state.high))
        drops.push([t, state.i]);
      state.price = price;
      state.t = t;
      state.rev = r;
    }
    need([...items.values()].every((state) => state.rev > 0));
    drops.sort((a, b) => a[0] - b[0]);
    let end = -1;
    const batches = [];
    for (const [t, i] of drops) {
      const applied = t + 5000;
      if (applied > week) break;
      if (applied > end) {
        end = Math.min(applied + wait, week);
        batches.push(new Set());
      }
      batches.at(-1).add(i);
    }
    const n = items.size,
      widths = {};
    for (const min of [1, 5, 10, 20, 100]) {
      const count = Math.max(1, Math.floor(n / min)),
        sizes = Array(count).fill(0);
      const group = (i) => Math.floor((i * count) / n);
      for (let i = 0; i < n; i++) sizes[group(i)]++;
      let deliveries = 0,
        filtered = 0;
      for (const batch of batches)
        for (const topic of new Set(Array.from(batch, group)))
          deliveries += sizes[topic];
      const slots = new Set();
      for (const [t, i] of drops) {
        const j = Math.floor((t + hour / 2 - 1) / hour);
        const topic = group(i),
          key = count * j + topic;
        if (j < 168 && !slots.has(key)) {
          filtered += sizes[topic];
          slots.add(key);
        }
      }
      widths[min] = {
        smallest: Math.min(...sizes),
        largest: Math.max(...sizes),
        deliveries,
        filtered,
        full: 1 + n + batches.length + deliveries,
        selective: 169 + n + filtered,
      };
    }
    return {
      items: n,
      publications: batches.length,
      hourly: (n + 1) * 169,
      three: (n + 1) * 57,
      widths,
      sent: false,
      scheduled: false,
      may_display: false,
    };
  }
  return Object.freeze({ costs, limit });
})();
if (typeof module !== "undefined" && module.exports)
  module.exports = OfferWatchTopics;
