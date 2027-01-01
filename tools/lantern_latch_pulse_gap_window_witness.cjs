"use strict";

// Offline screening only. Each row covers one trusted store, shipping policy,
// and pair of observation times. Counts, caps and customer IDs aren't shared.
(() => {
  const WINDOW = 10800;
  const HEADER =
    "id,first_s,last_s,first_krw,last_krw,peak_krw,recent_peak_krw,recent_s";
  const SKU = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}$/;
  function need(ok) {
    if (!ok) throw new Error("hold");
  }
  function number(x, min = 1, max = 999999999999) {
    need(Number.isSafeInteger(x) && !Object.is(x, -0) && min <= x && x <= max);
  }
  function validate(r) {
    need(typeof r.id === "string" && SKU.test(r.id));
    number(r.start);
    number(r.end, r.start + 1);
    number(r.first);
    number(r.last);
    number(r.peak, r.first);
    number(r.recent, 0, r.peak);
    // Zero is reserved for the absence of a reading in the freshness window.
    if (r.recent === 0) need(r.at === 0);
    else number(r.at, Math.max(r.start, r.end + 1 - WINDOW), r.end - 1);
    if (r.at === r.start) need(r.recent === r.first);
    if (r.start >= r.end + 1 - WINDOW) need(r.recent === r.peak);
    return r;
  }
  function summarize(id, times, totals) {
    need(Array.isArray(times) && Array.isArray(totals));
    need(
      times.length === totals.length && times.length >= 2 && times.length <= 33,
    );
    let peak = 0,
      recent = 0,
      at = 0;
    const end = times.at(-1);
    number(end);
    for (let i = 0; i < times.length; i++) {
      const t = times[i],
        price = totals[i];
      number(t, i ? times[i - 1] + 1 : 1);
      number(price);
      if (i === times.length - 1) break;
      peak = Math.max(peak, price);
      if (t >= end + 1 - WINDOW && price >= recent) {
        at = t;
        recent = price;
      }
    }
    return validate({
      id,
      start: times[0],
      end,
      first: totals[0],
      last: totals.at(-1),
      peak,
      recent,
      at,
    });
  }
  function evaluate(r, cap) {
    validate(r);
    number(cap);
    const state =
      r.last > cap
        ? "above"
        : r.recent > cap
          ? "recent"
          : r.peak > cap
            ? "age_unknown"
            : "unobserved";
    return {
      state,
      hidden: r.first <= cap && r.last <= cap && r.peak > cap,
      may_display: false,
      scheduled: false,
      sent: false,
    };
  }
  function checkRows(rows) {
    need(Array.isArray(rows) && rows.length >= 1 && rows.length <= 2000);
    // All accepted products came from the same 2–33 synchronized sheets.
    const seen = new Set(),
      interior = new Set();
    let earlier = false;
    for (const r of rows) {
      validate(r);
      const key = r.id.toLowerCase();
      need(
        !seen.has(key) && r.start === rows[0].start && r.end === rows[0].end,
      );
      need((r.recent === 0) === (rows[0].recent === 0));
      if (r.at > r.start) interior.add(r.at);
      if (r.peak > Math.max(r.first, r.recent)) {
        need(r.start < r.end - WINDOW);
        earlier = true;
      }
      need(interior.size + Number(earlier) <= 31);
      seen.add(key);
    }
    return rows;
  }
  function encode(rows) {
    const lines = checkRows(rows).map((r) =>
      [r.id, r.start, r.end, r.first, r.last, r.peak, r.recent, r.at].join(","),
    );
    return HEADER + "\n" + lines.join("\n") + "\n";
  }
  function parse(csv) {
    need(
      typeof csv === "string" &&
        csv.length <= 512 * 1024 &&
        !/[^\x20-\x7e\n]/.test(csv),
    );
    const lines = csv.split("\n");
    need(
      lines.length <= 2002 && lines.shift() === HEADER && lines.pop() === "",
    );
    return checkRows(
      lines.map((line) => {
        const [id, ...cells] = line.split(",");
        need(
          cells.length === 7 &&
            cells.every((s) => /^(0|[1-9]\d{0,11})$/.test(s)),
        );
        const [start, end, first, last, peak, recent, at] = cells.map(Number);
        return { id, start, end, first, last, peak, recent, at };
      }),
    );
  }
  // The caller must bind its own trusted merchant, item, cursor and previous
  // price. Never treat an offline comparison as permission to send an alert.
  function review(csv, id, start, end, first, cap) {
    const row = parse(csv).find((r) => r.id === id);
    need(row && row.start === start && row.end === end && row.first === first);
    return evaluate(row, cap);
  }

  const api = Object.freeze({ summarize, evaluate, parse, encode, review });
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.OfferWatchWitness = api;
})();
