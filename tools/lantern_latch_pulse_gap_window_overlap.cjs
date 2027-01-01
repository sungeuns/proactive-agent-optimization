"use strict";

// Seller observations. No private watch, halt time or cap as input.
(() => {
  function need(x) {
    if (!x) throw new Error("hold");
  }
  function natural(n, last) {
    need(Number.isSafeInteger(n) && n >= 1 && n <= last);
  }
  function seriesID(s) {
    return typeof s === "string" && /^[a-zA-Z][a-zA-Z0-9_.-]{0,47}$/.test(s);
  }
  function peaks(values) {
    const points = [];
    for (const [i, v] of values.entries()) {
      natural(v, 999999999999);
      while (points.length && points.at(-1)[1] <= v) points.pop();
      points.push([i, v]);
    }
    return points;
  }
  function publish(series, times, items) {
    need(
      seriesID(series) &&
        Array.isArray(times) &&
        times.length >= 2 &&
        times.length <= 33,
    );
    for (const [i, t] of times.entries()) {
      natural(t, 9999999999);
      need(!i || t > times[i - 1]);
    }
    need(Array.isArray(items) && items.length >= 1 && items.length <= 2000);
    const keys = new Set();
    const rows = Array.from(items, (item) => {
      need(Array.isArray(item) && item.length === 2);
      const [id, totals] = item;
      need(
        typeof id === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/.test(id),
      );
      need(!keys.has(id.toLowerCase()));
      keys.add(id.toLowerCase());
      need(Array.isArray(totals) && totals.length === times.length);
      return [id, peaks(totals)];
    }).sort(([a], [b]) => (a < b ? -1 : 1));
    const packet = JSON.stringify([
      "OfferWatch-Trail-1",
      series,
      Array.from(times),
      rows,
    ]);
    need(packet.length <= 2 * 1024 * 1024);
    return packet;
  }
  function fromReport(series, report) {
    return publish(
      series,
      report.times,
      report.valid.map(({ row, totals }) => [row.id, totals]),
    );
  }

  // Return the last *over-budget observation*. Never claim the start of a sale.
  function lastAbove(times, points, cursor, cap, now) {
    natural(cap, 999999999999);
    natural(now, 9999999999);
    need(
      times.includes(cursor) && cursor < times.at(-1) && now >= times.at(-1),
    );
    if (points.at(-1)[1] > cap) return null;
    const point = points.findLast(
      ([index, price]) =>
        times[index] >= Math.max(cursor, now - 10800) && price > cap,
    );
    return point ? times[point[0]] : null;
  }
  function sample() {
    const times = [100, 200, 300, 400, 500, 600, 700].map(
      (s) => s + 1700000000,
    );
    const price = [99000, 120000, 99000, 101000, 99000, 99000, 99000];
    const build = (start, stop) =>
      publish("Trial", times.slice(start, stop), [
        ["BOOK", price.slice(start, stop)],
        ["PEN", price.map(() => 99000).slice(start, stop)],
      ]);
    return {
      first: build(0, 2),
      second: build(0, 3),
      latest: build(0, 5),
      repeated: build(1, 6),
      final: build(3, 7),
    };
  }
  const api = Object.freeze({
    seriesID,
    publish,
    fromReport,
    lastAbove,
    sample,
  });
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.OfferWatchTrail = api;
})();
