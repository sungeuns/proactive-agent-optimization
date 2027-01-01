"use strict";

// Local seller audit of delivered totals. No private caps, users or alerts.
(() => {
  const HOUR = 3600000,
    WEEK = 168 * HOUR,
    GUARD = 4630;
  const MAX = 999999999999,
    LIMIT = 8 * 1024 * 1024;
  const CATALOG = "item,low_krw,high_krw";
  const APPLIED = "item,rev,at_ms,total_krw,in_stock";
  const SKU = /^[A-Z][A-Z0-9_]{0,31}$/;

  function need(ok) {
    if (!ok) throw new Error("hold");
  }

  function integer(n, lo = 1, hi = MAX) {
    need(Number.isSafeInteger(n) && !Object.is(n, -0) && n >= lo && n <= hi);
    return n;
  }

  function decimal(s, lo, hi) {
    need(/^(0|[1-9][0-9]{0,11})$/.test(s));
    return integer(Number(s), lo, hi);
  }

  function* rows(text, header, maxRows) {
    need(typeof text === "string" && text.length <= LIMIT);
    let start = text.startsWith("\uFEFF") ? 1 : 0;
    // The optional first BOM occupies three UTF-8 bytes. Everything else is ASCII.
    need(text.length + 2 * start <= LIMIT);
    let count = 0;
    const width = header.split(",").length;
    while (start < text.length) {
      const lf = text.indexOf("\n", start);
      let end = lf < 0 ? text.length : lf;
      if (lf >= 0 && text[end - 1] === "\r") end--;
      need(count <= maxRows && start < end && end - start <= 96);
      const line = text.slice(start, end);
      if (count === 0) need(line === header);
      else {
        need(!/[^\x20-\x7e]/.test(line));
        const fields = line.split(",");
        need(fields.length === width && SKU.test(fields[0]));
        yield fields;
      }
      count++;
      start = lf < 0 ? text.length : lf + 1;
    }
    need(count >= 2);
  }

  function parse(catalogText, appliedText) {
    const products = new Map();
    for (const [sku, a, b] of rows(catalogText, CATALOG, 100)) {
      const low = decimal(a),
        high = decimal(b, low);
      need(!products.has(sku));
      products.set(sku, { sku, low, high, path: [] });
    }
    for (const [sku, rev, stamp, value, stock] of rows(
      appliedText,
      APPLIED,
      150000,
    )) {
      need(stock === "1" && products.has(sku));
      const { path } = products.get(sku);
      const t = decimal(stamp, 0, WEEK),
        price = decimal(value);
      need(decimal(rev) === path.length + 1);
      appendable(path.at(-1), t, price);
      path.push([t, price]);
    }
    const result = [...products.values()];
    need(result.every((item) => item.path.length > 0));
    return result;
  }

  function appendable(last, t, price) {
    need(last ? last[0] < t && last[1] !== price : t === 0);
  }

  function validate({ sku, low, high, path }) {
    need(typeof sku === "string" && SKU.test(sku));
    integer(high, integer(low));
    need(Array.isArray(path) && path.length >= 1 && path.length <= 150000);
    let last;
    for (const row of path) {
      need(Array.isArray(row) && row.length === 2);
      appendable(last, integer(row[0], 0, WEEK), integer(row[1]));
      last = row;
    }
  }

  // Difference events over integer caps. No amount is multiplied by the width
  // of a public band. Per-cap totals are bounded by the milliseconds in a week.
  function counters(low, high) {
    const deltas = new Map();
    function at(cap) {
      if (!deltas.has(cap)) deltas.set(cap, [0, 0, 0, 0]);
      return deltas.get(cap);
    }
    at(low);
    at(high + 1);
    function add(a, b, key, weight) {
      const start = Math.max(a, low),
        stop = Math.min(b, high + 1);
      if (start >= stop) return;
      at(start)[key] += weight;
      at(stop)[key] -= weight;
    }
    function bands() {
      const totals = [0, 0, 0, 0],
        result = [];
      const caps = [...deltas.keys()].sort((a, b) => a - b);
      for (let i = 0; i + 1 < caps.length; i++) {
        const change = deltas.get(caps[i]);
        const end = caps[i + 1] - 1;
        if (i && change.every((x) => x === 0)) {
          result.at(-1).high = end;
          continue;
        }
        for (let k = 0; k < totals.length; k++) totals[k] += change[k];
        const [entries, current, history, same] = totals;
        const extra = history - current;
        need(same <= extra && extra >= 0 && history <= entries * HOUR);
        result.push({
          low: caps[i],
          high: end,
          entries,
          current,
          history,
          extra,
          same,
        });
      }
      return result;
    }
    return { add, bands };
  }

  function analyze(item) {
    validate(item);
    const { sku, low, high, path } = item;
    const { add, bands } = counters(low, high);
    let edits = 0,
      drops = 0,
      left = 0,
      head = 0;
    const queue = [];
    // Each integer poll time q belongs to one phase q % HOUR. Sweep only
    // changes to the current price, lagged price, peak or quote stability.
    for (let i = 0; i < path.length; i++) {
      const [when, now] = path[i];
      if (when === WEEK) break;
      if (i > 0) {
        edits++;
        const before = path[i - 1][1];
        if (before > now) {
          drops++;
          add(now, before, 0, 1);
        }
      }
      // Keep the maximum over *all* edits, even when an intermediate price
      // never stayed stable long enough to support a quote at that price.
      while (head < queue.length && path[queue.at(-1)][1] <= now) queue.pop();
      queue.push(i);
      const stop = (path[i + 1]?.[0] ?? WEEK) - GUARD;
      let q = when;
      while (q < stop) {
        while (left < i && path[left + 1][0] + HOUR <= q) left++;
        while (queue[head] < left) head++;
        const end = left < i ? Math.min(stop, path[left + 1][0] + HOUR) : stop;
        const previous = path[left][1],
          peak = path[queue[head]][1];
        add(now, previous, 1, end - q);
        add(now, peak, 2, end - q);
        if (now === previous) add(now, peak, 3, end - q);
        q = end;
      }
    }
    return { sku, low, high, edits, drops, bands: bands() };
  }

  function sample() {
    return {
      catalog: CATALOG + "\nBOOK,95000,105000\nPEN,2500,3200\n",
      applied: [
        APPLIED,
        "BOOK,1,0,99000,1",
        "PEN,1,0,3200,1",
        "BOOK,2,900000,102000,1",
        "BOOK,3,1800000,99000,1",
        "BOOK,4,2700000,98000,1",
        "PEN,2,3600000,2800,1",
        "",
      ].join("\n"),
    };
  }

  const api = Object.freeze({ parse, analyze, sample });
  globalThis.OfferWatchPriority = api;
  if (typeof module === "undefined" || !module.exports) return;
  module.exports = api;
  if (typeof require !== "function" || require.main !== module) return;
  if (typeof process === "undefined" || !process.versions?.node) return;

  function read(file) {
    const fs = require("node:fs");
    const stat = fs.statSync(file);
    need(stat.isFile() && stat.size <= LIMIT);
    const bytes = fs.readFileSync(file);
    need(bytes.length <= LIMIT);
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
      bytes,
    );
  }
  try {
    const args = process.argv.slice(2);
    let input;
    if (args.length === 1 && args[0] === "demo") input = sample();
    else {
      need(args.length === 2);
      input = { catalog: read(args[0]), applied: read(args[1]) };
    }
    const results = parse(input.catalog, input.applied).map(analyze);
    process.stdout.write(JSON.stringify(results) + "\n");
  } catch {
    process.stderr.write(
      "Expected demo or valid catalog.csv and applied.csv\n",
    );
    process.exitCode = 1;
  }
})();
