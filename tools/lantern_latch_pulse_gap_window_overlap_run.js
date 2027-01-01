"use strict";

// Hourly observations for one store under fixed delivery terms, evaluated locally.
(() => {
  const WEEK = 168;
  const LIMIT = 8 * 1024 * 1024;
  const ROW =
    /^(0|[1-9][0-9]{0,2}),([A-Za-z0-9][A-Za-z0-9_.-]{0,49}),([1-9][0-9]{0,11})?$/;

  function need(ok) {
    if (!ok) throw new Error("hold");
  }

  function parse(text) {
    need(typeof text === "string" && text.length <= LIMIT);
    let start = text.startsWith("\uFEFF") ? 1 : 0;
    // The initial BOM is three UTF-8 bytes. The grammar permits ASCII elsewhere.
    need(text.length + 2 * start <= LIMIT);
    let header = true;
    const clocks = new Set();
    const prices = new Map();
    const spelling = new Set();
    while (start < text.length) {
      const lf = text.indexOf("\n", start);
      let end = lf < 0 ? text.length : lf;
      if (lf >= 0 && text[end - 1] === "\r") end--;
      need(end > start && end - start <= 67);
      const line = text.slice(start, end);
      start = lf < 0 ? text.length : lf + 1;
      if (header) {
        need(line === "hour,sku,total");
        header = false;
        continue;
      }
      const match = ROW.exec(line);
      need(match && Number(match[1]) < WEEK);
      const hour = Number(match[1]);
      const sku = match[2];
      clocks.add(hour);
      if (!prices.has(sku)) {
        const folded = sku.toLowerCase();
        need(prices.size < 2000 && !spelling.has(folded));
        spelling.add(folded);
        prices.set(sku, []);
      }
      // An explicit blank is still a record and must reject duplicate rows.
      const series = prices.get(sku);
      need(!Object.hasOwn(series, hour));
      series[hour] = match[3] === undefined ? null : Number(match[3]);
    }
    const hours = clocks.size;
    need(hours >= 4);
    for (let t = 0; t < hours; t++) need(clocks.has(t));
    const skus = [...prices.keys()].sort();
    for (const sku of skus) {
      const row = prices.get(sku);
      for (let t = 0; t < hours; t++) {
        if (!Object.hasOwn(row, t)) row[t] = null;
      }
    }
    return { hours, skus, prices };
  }

  function amount(n) {
    return Number.isSafeInteger(n) && n > 0 && n <= 999999999999;
  }

  function evaluate(prices, cap, delay) {
    need(Array.isArray(prices) && prices.length >= 4 && prices.length <= WEEK);
    need(amount(cap) && [1, 2, 3].includes(delay));
    for (const p of prices) need(p === null || amount(p));
    const events = [];
    const methods = {};
    const policies = ["opening", "waiting"];
    const modes = ["html", "json", "run"];
    for (const policy of policies) {
      for (const mode of modes) {
        methods[mode + "_" + policy] = {
          enrolled: false,
          reviews: 0,
          valid: 0,
          unproven: 0,
          visits: [],
          hits: [],
        };
      }
    }
    let previous = null,
      episode = null,
      reachable = 0;
    for (let t = 1; t < prices.length; t++) {
      // The hourly record defines the latest opportunity still open at a visit.
      const price = prices[t];
      if (price === null || price > cap) episode = null;
      else if (t >= 2 && prices[t - 1] !== null && prices[t - 1] > cap) {
        episode = t;
        events.push(t);
      }
      if ((t - 1) % delay !== 0) continue;
      const current = episode !== null && episode > previous;
      if (current) reachable++;

      // Independent seller evidence, restricted to readings since the last visit.
      let endpoint = false,
        history = false;
      if (
        previous !== null &&
        prices[previous] !== null &&
        price !== null &&
        price <= cap
      ) {
        endpoint = prices[previous] > cap;
        for (let h = t - 1; h >= previous && prices[h] !== null; h--) {
          if (prices[h] > cap) {
            history = true;
            break;
          }
        }
      }
      for (const policy of policies) {
        for (const mode of modes) {
          const arm = methods[mode + "_" + policy];
          if (!arm.enrolled) {
            if ((t === 1 || policy === "waiting") && price !== null)
              arm.enrolled = true;
            continue;
          }
          if (!(mode === "run" ? history : endpoint)) continue;
          arm.visits.push(t);
          arm.reviews++;
          if (current) {
            arm.hits.push(t);
            arm.valid++;
          } else arm.unproven++;
        }
      }
      previous = t;
    }
    return { target: events.length, reachable, methods, events };
  }

  const api = Object.freeze({ parse, evaluate });
  globalThis.OfferWatchRun = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
