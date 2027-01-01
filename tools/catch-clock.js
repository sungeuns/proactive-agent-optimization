"use strict";
// One watch list, one shop, one currency. Dates are local civil days.
const OfferClock = (() => {
  const modes = ["price", "return", "id", "start", "end", "lowerFirst"];
  const check = (ok) => {
    if (!ok) throw Error("Invalid dated price list");
  };
  const calendar = new Set();
  const iso = (d) => {
    if (calendar.has(d)) return true;
    if (
      typeof d !== "string" ||
      !/^20\d\d-\d\d-\d\d$/.test(d) ||
      !Number.isFinite(Date.parse(d)) ||
      new Date(d).toISOString().slice(0, 10) !== d
    )
      return false;
    calendar.add(d);
    return true;
  };
  const code = (k) =>
    typeof k === "string" && /^[A-Za-z0-9_.-]{1,100}$/.test(k);
  const cmp = (a, b) => (a === b ? 0 : a < b ? -1 : 1);
  function validate(days, inclusive = false) {
    check(
      Array.isArray(days) &&
        days.length >= 2 &&
        days.length <= 366 &&
        typeof inclusive === "boolean",
    );
    let prev = "",
      count = 0;
    for (const entry of days) {
      check(Array.isArray(entry) && entry.length === 2);
      const [day, rows] = entry;
      check(
        iso(day) &&
          day > prev &&
          Array.isArray(rows) &&
          (prev !== "" || rows.length > 0),
      );
      prev = day;
      const keys = new Set();
      count += rows.length;
      check(count <= 500000);
      for (const row of rows) {
        check(Array.isArray(row) && row.length === 5);
        const [sku, amount, id, start, end] = row;
        check(
          code(sku) &&
            code(id) &&
            !keys.has(sku) &&
            Number.isSafeInteger(amount) &&
            amount > 0,
        );
        check(
          iso(start) &&
            iso(end) &&
            start < end &&
            start <= day &&
            (day < end || (inclusive && day === end)),
        );
        keys.add(sku);
      }
    }
  }
  function project(row, mode) {
    check(modes.includes(mode));
    const [sku, amount, id, start, end] = row;
    const data = [sku, amount];
    if (mode === "id") data.push(id);
    if (mode === "start" || mode === "end" || mode === "lowerFirst")
      data.push(start);
    if (mode === "end" || mode === "lowerFirst") data.push(end);
    return data;
  }
  // This only reads the canonical, validated table we generate, never arbitrary web markup.
  function pair(rows) {
    for (const r of rows)
      check(
        r.length >= 2 &&
          r.length <= 4 &&
          r.every((v, i) =>
            i === 1 ? Number.isSafeInteger(v) && v > 0 : code(v),
          ),
      );
    const json = JSON.stringify(rows);
    const html =
      "<table>" +
      rows
        .map((r) => "<tr><td>" + r.join("</td><td>") + "</td></tr>")
        .join("") +
      "</table>";
    const restored = Array.from(
      html.matchAll(/<tr><td>([^]*?)<\/td><\/tr>/g),
      (match) => {
        const row = match[1].split("</td><td>");
        row[1] = Number(row[1]);
        return row;
      },
    );
    check(JSON.stringify(restored) === json);
    return { html, json, restored };
  }
  function agent(mode, limit, { lower = false, reverse = false } = {}) {
    check(modes.includes(mode) && Number.isSafeInteger(limit) && limit > 0);
    const seen = new Set(),
      caps = new Map();
    let anchor,
      last,
      previous = new Map(),
      queue = new Map();
    return function visit(day, rows) {
      check(!last || day > last);
      last = day;
      const current = new Map(),
        pending = new Map(),
        ready = [];
      for (const [sku, price, tag, until] of rows) {
        if (!anchor) caps.set(sku, price);
        if (!caps.has(sku)) continue;
        const prior = previous.get(sku);
        const run = prior && prior.price === price ? prior.run : day;
        current.set(sku, { price, run });
        const key =
          sku +
          "|" +
          (mode === "price" ? price : mode === "return" ? run : tag);
        if (!anchor) {
          seen.add(key);
          continue;
        }
        if (
          price > caps.get(sku) ||
          (lower && price === caps.get(sku)) ||
          seen.has(key)
        )
          continue;
        if (
          (mode === "start" || mode === "end" || mode === "lowerFirst") &&
          tag <= anchor
        )
          continue;
        const since = queue.get(key) || day;
        pending.set(key, since);
        ready.push({
          sku,
          price,
          key,
          since,
          until,
          equal: price === caps.get(sku),
        });
      }
      previous = current;
      queue = pending;
      if (!anchor) anchor = day;
      ready.sort(
        (a, b) =>
          (mode === "lowerFirst" ? cmp(a.equal, b.equal) : 0) ||
          (mode === "end" || mode === "lowerFirst"
            ? cmp(a.until, b.until)
            : 0) ||
          cmp(a.since, b.since) ||
          (reverse ? -1 : 1) * cmp(a.sku, b.sku),
      );
      const out = ready.slice(0, limit);
      for (const item of out) seen.add(item.key);
      return out.map((item) => item.sku);
    };
  }
  // Offline upper bound. Each event can be matched to any day it was observable.
  function maximum(windows, limit) {
    const slots = new Map();
    function place(event, visited) {
      for (const day of windows.get(event)) {
        if (visited.has(day)) continue;
        visited.add(day);
        if (!slots.has(day)) slots.set(day, []);
        const at = slots.get(day);
        if (at.length < limit) {
          at.push(event);
          return true;
        }
        for (let i = 0; i < at.length; i++)
          if (place(at[i], visited)) {
            at[i] = event;
            return true;
          }
      }
      return false;
    }
    let n = 0;
    for (const event of windows.keys()) if (place(event, new Set())) n++;
    return n;
  }
  function evaluate(
    days,
    limit,
    {
      lower = false,
      reverse = false,
      inclusive = false,
      formats = false,
      trace = false,
    } = {},
  ) {
    validate(days, inclusive);
    const agents = modes.map((mode) => agent(mode, limit, { lower, reverse }));
    const caps = new Map(),
      ids = new Map(),
      windows = new Map(),
      first = days[0][0];
    const done = modes.map(() => new Set());
    const details = {};
    for (const mode of modes)
      details[mode] = { hits: 0, old: 0, duplicates: 0, same: 0 };
    const visits = [];
    let late = 0,
      reused = 0,
      same = 0;
    for (const [day, rows] of days) {
      const events = new Map(),
        equal = new Set();
      for (const [sku, price, id, start] of rows) {
        if (day === first) caps.set(sku, price);
        const key = sku + "|" + start;
        const ref = sku + "|" + id;
        if (
          caps.has(sku) &&
          price <= caps.get(sku) &&
          (!lower || price < caps.get(sku)) &&
          start > first
        ) {
          if (!windows.has(key)) {
            windows.set(key, []);
            if (ids.has(ref) && ids.get(ref) !== start) reused++;
            if (day > start) late++;
            if (price === caps.get(sku)) same++;
          }
          windows.get(key).push(day);
          events.set(sku, key);
          if (price === caps.get(sku)) equal.add(sku);
        }
        ids.set(ref, start);
      }
      const today = { day, selected: {} };
      for (const [j, visit] of agents.entries()) {
        const mode = modes[j],
          score = details[mode];
        let data = rows.map((row) => project(row, mode));
        if (formats) data = pair(data).restored;
        const choices = visit(day, data);
        if (trace) today.selected[mode] = [];
        for (const sku of choices) {
          const key = events.get(sku);
          const status = !key
            ? "old"
            : done[j].has(key)
              ? "duplicates"
              : "hits";
          score[status]++;
          if (trace) today.selected[mode].push([sku, status]);
          if (status === "hits") {
            done[j].add(key);
            if (equal.has(sku)) score.same++;
          }
        }
      }
      if (trace) visits.push(today);
    }
    const best = maximum(windows, limit);
    const gained = [...done[4]].filter((k) => !done[3].has(k)).length;
    const lost = [...done[3]].filter((k) => !done[4].has(k)).length;
    check(details.end.hits === details.start.hits + gained - lost);
    for (const d of Object.values(details)) check(d.hits <= best);
    return {
      registered: caps.size,
      events: windows.size,
      late,
      same,
      reused,
      best,
      gained,
      lost,
      details,
      ...(trace ? { visits } : {}),
    };
  }
  return Object.freeze({
    validate,
    project,
    pair,
    agent,
    maximum,
    evaluate,
    modes: Object.freeze(modes),
  });
})();
if (typeof module !== "undefined") module.exports = OfferClock;
