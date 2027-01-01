// Offline price journal. Each page begins at the last complete observation.
// Its closing observation confirms the whole catalogue, even with no edits.
(() => {
  "use strict";

  const common = typeof module !== "undefined" && module.exports;
  const carry = common ? require("./catch-carry.js") : window.CatchCarry;
  const TAG = "OfferWatch-Pages-1";
  const MAX_BODY = 2 * 1024 * 1024;
  const MAX_CASE = 16 * 1024 * 1024;
  const MAX_SKUS = 2000;
  const MAX_EDITS = 10000;
  const SERIES = /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/;
  const SKU = /^[A-Z0-9][A-Z0-9_.-]{0,49}$/;

  function check(ok) {
    if (!ok) throw new TypeError("Invalid page input");
  }

  function record(value) {
    return Object.prototype.toString.call(value) === "[object Object]";
  }

  function exact(value, fields) {
    check(
      record(value) &&
        Object.keys(value).length === fields.length &&
        fields.every((key) => Object.hasOwn(value, key)),
    );
  }

  function pair(value) {
    check(Array.isArray(value) && value.length === 2);
    return value;
  }

  function time(n) {
    return Number.isInteger(n) && n > 0 && n <= 9_999_999_999;
  }

  function price(n) {
    return Number.isInteger(n) && n > 0 && n <= 999_999_999_999;
  }

  function publish(call) {
    exact(call, ["series", "tables"]);
    const { series, tables } = call;
    check(typeof series === "string" && SERIES.test(series));
    check(Array.isArray(tables) && tables.length >= 1 && tables.length <= 128);
    let base = 0,
      end = 0,
      count = 0;
    let before = new Map();
    const edits = [];
    for (const table of tables) {
      const [at, totals] = pair(table);
      check(time(at) && at > end && record(totals));
      const current = new Map(Object.entries(totals));
      check(current.size <= MAX_SKUS);
      const rows = [];
      for (const [sku, total] of current) {
        check(SKU.test(sku) && price(total));
        if (before.get(sku) !== total) rows.push([sku, total]);
      }
      for (const sku of before.keys())
        if (!current.has(sku)) rows.push([sku, null]);

      if (!end && tables.length > 1) base = at;
      else if (!end || rows.length) {
        count += rows.length;
        check(count <= MAX_EDITS);
        rows.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
        edits.push([at, rows]);
      }
      end = at;
      before = current;
    }
    const raw = JSON.stringify([TAG, series, base, end, edits]);
    check(raw.length <= MAX_BODY);
    return raw;
  }

  // Check every row, including other products, before projecting the one watch.
  function parse(raw, watch, at) {
    check(typeof raw === "string" && raw.length > 0 && raw.length <= MAX_BODY);
    const data = JSON.parse(raw);
    check(Array.isArray(data) && data.length === 5);
    const [tag, series, base, end, edits] = data;
    check(tag === TAG && series === watch.series && time(end) && end === at);
    check((base === 0 || time(base)) && base < end);
    const opening = base === 0;
    check(
      Array.isArray(edits) &&
        (opening ? edits.length === 1 : edits.length <= 127),
    );
    let last = base,
      count = 0;
    const target = [];
    for (const edit of edits) {
      const [t, rows] = pair(edit);
      check(time(t) && t > last && t <= end);
      check(Array.isArray(rows));
      if (opening) check(t === end && rows.length <= MAX_SKUS);
      else check(rows.length >= 1 && rows.length <= 2 * MAX_SKUS);
      count += rows.length;
      check(count <= MAX_EDITS);
      let previous = "";
      for (const row of rows) {
        const [sku, total] = pair(row);
        check(typeof sku === "string" && SKU.test(sku) && sku > previous);
        check(price(total) || (!opening && total === null));
        if (sku === watch.sku) target.push([t, total]);
        previous = sku;
      }
      last = t;
    }
    check(JSON.stringify(data) === raw);
    return { base, end, target };
  }

  function observe(old, watch, now, at, total) {
    const times = old ? [old.at, at] : [at];
    const values = old ? old.prices.slice(-1) : [];
    if (total !== null) values.push(total);
    const rows = total === null ? [] : [[watch.sku, values]];
    const body = JSON.stringify([
      "OfferWatch-Run-1",
      watch.series,
      times,
      rows,
    ]);
    return carry.step(old, watch, ["sync", now, at, body]);
  }

  function receive(old, watch, event, previousBody) {
    const [, now, at, raw] = event;
    check(event.length === 4 && time(now) && time(at) && at <= now);
    const { base, end, target } = parse(raw, watch, at);
    if (old) {
      if (old.closed || now >= watch.stop) return carry.step(old, watch, event);
      check(now >= old.now && end >= old.at);
      if (end === old.at) {
        // A conflicting price page may project to the same watched row.
        if (raw !== previousBody)
          return {
            state: { closed: "conflict" },
            reply: { status: "conflict" },
          };
        return carry.step(old, watch, ["sync", now, at, old.body]);
      }
      check(base === old.at);
    } else check(base === 0);

    let state = old;
    let total = old?.prices.at(-1) ?? null;
    let result;
    for (const [t, changed] of target) {
      check(changed !== total);
      total = changed;
      result = observe(state, watch, now, t, total);
      state = result.state;
    }
    // Other products' edits provide no additional observations of this SKU.
    if (state?.at !== end) result = observe(state, watch, now, end, total);
    return result;
  }

  function inspect(call) {
    try {
      exact(call, ["watch", "events"]);
      const { watch, events } = call;
      exact(watch, ["series", "sku", "cap", "stop"]);
      check(typeof watch.series === "string" && SERIES.test(watch.series));
      check(typeof watch.sku === "string" && SKU.test(watch.sku));
      check(time(watch.stop) && price(watch.cap));
      check(
        Array.isArray(events) && events.length >= 1 && events.length <= 128,
      );
      const text = JSON.stringify(call);
      check(
        text.length <= MAX_CASE &&
          (text.length * 3 <= MAX_CASE ||
            new TextEncoder().encode(text).length <= MAX_CASE),
      );
      const results = [];
      let state = null,
        previousBody = null;
      for (const event of events) {
        check(Array.isArray(event));
        const sync = event[0] === "sync";
        const next = sync
          ? receive(state, watch, event, previousBody)
          : carry.step(state, watch, event);
        state = next.state;
        if (sync) previousBody = event[3];
        results.push(next.reply);
      }
      return { status: "ok", results };
    } catch {
      return { status: "reject" };
    }
  }

  const api = Object.freeze({ publish, inspect });
  if (typeof window !== "undefined") window.CatchPages = api;
  if (common) module.exports = api;
})();
