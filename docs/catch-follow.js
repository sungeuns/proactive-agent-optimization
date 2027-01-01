// A complete, append-only Pages-1 file in a trusted local session. The host
// supplies its own clock and latest confirmed end. No storage, timers or I/O.
(() => {
  "use strict";

  const common = typeof module !== "undefined" && module.exports;
  const pages = common ? require("./catch-pages.js") : window.CatchPages;
  const carry = common ? require("./catch-carry.js") : window.CatchCarry;
  const SKU = /^[A-Z0-9][A-Z0-9_.-]{0,49}$/;
  const MAX_SKUS = 2000;
  const MAX_PAGES = 168;
  const MIB = 1024 * 1024;

  function check(ok) {
    if (!ok) throw new TypeError("Invalid follow input");
  }

  function time(n) {
    return Number.isInteger(n) && n > 0 && n <= 9_999_999_999;
  }

  function exportCSV(series, first, raw) {
    check(time(first) && typeof raw === "string");
    // A valid ledger is ASCII except for an optional three-byte UTF-8 BOM.
    const bom = raw.startsWith("\uFEFF");
    check(raw.length + (bom ? 2 : 0) <= 8 * MIB);
    const lines = /([^\r\n]*)(?:\r\n?|\n|$)/g;
    lines.lastIndex = bom ? 1 : 0;
    check(lines.exec(raw)[1] === "hour,sku,total");
    const hours = new Map();
    const names = new Set();
    while (lines.lastIndex < raw.length) {
      const row =
        /^(0|[1-9][0-9]{0,2}),(?:([A-Z0-9][A-Z0-9_.-]{0,49}),([1-9][0-9]{0,11})|,)$/.exec(
          lines.exec(raw)[1],
        );
      check(row && Number(row[1]) < MAX_PAGES);
      const [, h, sku, total] = row;
      const hour = Number(h);
      const board = hours.get(hour);
      check(board !== null && (!board || (sku && !Object.hasOwn(board, sku))));
      if (!sku) {
        hours.set(hour, null);
        continue;
      }
      names.add(sku);
      check(names.size <= MAX_SKUS);
      const next = board || {};
      next[sku] = Number(total);
      hours.set(hour, next);
    }
    check(
      names.size &&
        hours.size >= 4 &&
        Math.max(...hours.keys()) === hours.size - 1,
    );
    check(time(first + 3600 * (hours.size - 1)));
    const output = [];
    let last;
    for (let h = 0; h < hours.size; h++) {
      const current = [first + 3600 * h, hours.get(h) || {}];
      output.push(
        pages.publish({ series, tables: h ? [last, current] : [current] }),
      );
      last = current;
    }
    return output.join("\n") + "\n";
  }

  function tuple(value, length) {
    check(Array.isArray(value) && value.length === length);
    return value;
  }

  // CatchPages.inspect accepts bounded batches and projects just one SKU.
  // Validate the full catalogue here, including edits hidden by that projection.
  function readPage(line, watch, base, board, observations) {
    let data;
    try {
      data = JSON.parse(line);
    } catch {
      throw new TypeError("Invalid follow input");
    }
    const [tag, series, start, end, edits] = tuple(data, 5);
    check(tag === "OfferWatch-Pages-1" && series === watch.series);
    check(start === base && time(end) && end > base);
    const opening = base === 0;
    check(
      Array.isArray(edits) &&
        (opening ? edits.length === 1 : edits.length <= 127),
    );
    let last = base,
      count = 0;
    for (const edit of edits) {
      const [t, rows] = tuple(edit, 2);
      check(time(t) && t > last && t <= end && Array.isArray(rows));
      check(
        opening
          ? t === end && rows.length <= MAX_SKUS
          : rows.length > 0 && rows.length <= 2 * MAX_SKUS,
      );
      count += rows.length;
      check(count <= 10000);
      let previous = "";
      for (const row of rows) {
        const [sku, total] = tuple(row, 2);
        check(typeof sku === "string" && SKU.test(sku) && sku > previous);
        if (total === null) {
          check(!opening && board.delete(sku));
        } else {
          check(
            Number.isInteger(total) && total > 0 && total <= 999_999_999_999,
          );
          check(board.get(sku) !== total);
          board.set(sku, total);
        }
        if (sku === watch.sku) observations.push([t, total]);
        previous = sku;
      }
      // A simultaneous replacement may sort the new SKU before the deletion.
      check(board.size <= MAX_SKUS);
      last = t;
    }
    check(JSON.stringify(data) === line);
    if (observations.at(-1)?.[0] !== end)
      observations.push([end, board.get(watch.sku) ?? null]);
    return end;
  }

  function observe(old, watch, now, at, total) {
    const previous = old && !old.closed;
    const times = previous ? [old.at, at] : [at];
    const values = previous ? old.prices.slice(-1) : [];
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

  function wrap(session, result) {
    if (result.state.closed) return result;
    return { state: { ...session, inner: result.state }, reply: result.reply };
  }

  // Pass null once, then the previous state or its trusted JSON round-trip.
  // Copy the board before validating the suffix so failures leave no edits.
  function step(old, watch, event) {
    check(
      Array.isArray(event) &&
        typeof watch?.sku === "string" &&
        SKU.test(watch.sku),
    );
    const session = old && !old.closed ? old : null;
    const inner = session ? session.inner : old;
    if (event[0] !== "sync")
      return wrap(session, carry.step(inner, watch, event));
    const [, now, at, raw] = tuple(event, 4);
    check(time(now) && time(at) && at <= now);
    check(
      typeof raw === "string" &&
        raw.length > 0 &&
        raw.length <= 32 * MIB &&
        raw.endsWith("\n"),
    );
    if (session) {
      check(raw.startsWith(session.raw));
      if (raw === session.raw) {
        check(at === inner.at);
        return wrap(
          session,
          carry.step(inner, watch, ["sync", now, at, inner.body]),
        );
      }
    }
    let base = session ? inner.at : 0;
    let count = session?.count ?? 0;
    const board = new Map(session?.board);
    const observations = [];
    let offset = session?.raw.length ?? 0;
    while (offset < raw.length) {
      const lf = raw.indexOf("\n", offset);
      check(++count <= MAX_PAGES && lf > offset && lf - offset <= 2 * MIB);
      base = readPage(raw.slice(offset, lf), watch, base, board, observations);
      offset = lf + 1;
    }
    check(base === at);
    // All observations arrive at the same trusted "now". An earlier listing
    // can establish registration even when absent at the end of the first
    // file, but a drop from before registration can never become a review.
    let result;
    for (const [t, total] of observations) {
      result = observe(result ? result.state : inner, watch, now, t, total);
      if (result.state.closed) return result;
    }
    check(session || result.state.pending === null);
    return wrap({ raw, count, board: Array.from(board) }, result);
  }

  const api = Object.freeze({ step, exportCSV });
  if (typeof window !== "undefined") window.CatchFollow = api;
  if (common) module.exports = api;
})();
