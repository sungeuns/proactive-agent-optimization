"use strict";
// Offline research interface for one complete price board. A digest identifies
// the starting snapshot, but does not authenticate the seller or the clock.
const { createHash } = require("node:crypto");
const index = require("./catch-share-index.js");
const V = "offerwatch-board-1",
  MAX = 1e12,
  SPAN = 180;
const check = (yes) => {
  if (!yes) throw new Error("Invalid or incomplete price board");
};
const int = (x, lo = 0, hi = MAX) =>
  check(Number.isSafeInteger(x) && x >= lo && x <= hi);
const key = (s) =>
  check(typeof s === "string" && /^[A-Za-z0-9_.:-]{1,96}$/.test(s));
const tuple = (r, n) => check(Array.isArray(r) && r.length === n);
function inspect(base) {
  tuple(base, 4);
  const [version, scope, when, items] = base;
  check(version === V);
  key(scope);
  int(when);
  check(Array.isArray(items));
  int(items.length, 1, 20000);
  let prior = "";
  for (const item of items) {
    tuple(item, 2);
    key(item[0]);
    check(item[0] > prior);
    prior = item[0];
    int(item[1]);
  }
  return {
    scope,
    when,
    items,
    ref: createHash("sha256").update(JSON.stringify(base)).digest("hex"),
  };
}
function enroll(scope, when, items) {
  const base = [V, scope, when, items];
  inspect(base);
  return [V, scope, when, items.map(([id, n]) => [id, n])];
}
function changes(items, when, through, edits) {
  check(Array.isArray(edits));
  int(edits.length, 0, 500000);
  let prior = when,
    slot = -1;
  const totals = items.map((i) => i[1]);
  for (const row of edits) {
    tuple(row, 3);
    const [at, i, v] = row;
    int(at, when + 1, through);
    int(i, 0, items.length - 1);
    int(v);
    check((at > prior || (at === prior && i > slot)) && totals[i] !== v);
    totals[i] = v;
    prior = at;
    slot = i;
  }
}
function publish(base, through, edits, format = "patch") {
  const { ref, items, when } = inspect(base);
  int(through, when + SPAN);
  changes(items, when, through, edits);
  const packet = (data) => [V, ref, through, format, data];
  if (format === "journal") return packet(edits.map((r) => [...r]));
  check(format === "board" || format === "patch");
  const indexes = new Map();
  for (const [at, i, v] of edits) {
    if (!indexes.has(i))
      indexes.set(i, index.create(items[i][0], [[when, items[i][1]]]));
    indexes.get(i).push(at, v);
  }
  const rows = [];
  for (let i = 0; i < items.length; i++) {
    const original = items[i][1];
    const { total, high } = indexes.has(i)
      ? indexes.get(i).at(through)
      : { total: original, high: original };
    if (format === "board") rows.push([total, high]);
    else if (high !== total) rows.push([i, total, high]);
    else if (total !== original) rows.push([i, total]);
  }
  return packet(rows);
}
function restore(base, packet, scope, now) {
  const b = inspect(base);
  check(scope === b.scope);
  int(now, b.when + SPAN);
  tuple(packet, 5);
  const [v, ref, at, format, data] = packet;
  check(v === V && b.ref === ref && now === at && Array.isArray(data));
  const pairs = b.items.map(([, n]) => [n, n]);
  if (format === "journal") {
    changes(b.items, b.when, at, data);
    for (const [t, i, p] of data) {
      const r = pairs[i];
      r[0] = p;
      r[1] = t <= at - SPAN ? p : Math.max(p, r[1]);
    }
  } else if (format === "board") {
    tuple(data, pairs.length);
    for (let i = 0; i < pairs.length; i++) {
      const e = data[i];
      tuple(e, 2);
      int(e[0]);
      int(e[1], e[0]);
      pairs[i] = [...e];
    }
  } else {
    check(format === "patch");
    int(data.length, 0, pairs.length);
    let prior = -1;
    for (const row of data) {
      check(Array.isArray(row) && (row.length === 2 || row.length === 3));
      const [i, total, high = total] = row;
      int(i, prior + 1, pairs.length - 1);
      int(total);
      int(high, total);
      check(row.length === 3 ? high > total : total !== b.items[i][1]);
      pairs[i] = [total, high];
      prior = i;
    }
  }
  return pairs;
}
// Limits never enter publish(). Use verified, current consent for each call.
// A review candidate is not a notification. See START.ko.md for limitations.
function local(base, packet, scope, now, watches) {
  const pairs = restore(base, packet, scope, now);
  const slots = new Map(base[3].map(([name], i) => [name, i]));
  check(Array.isArray(watches));
  int(watches.length, 0, slots.size);
  const chosen = [],
    seen = new Set();
  for (const row of watches) {
    tuple(row, 4);
    const [id, cap, since, active] = row;
    check(slots.has(id) && !seen.has(id) && typeof active === "boolean");
    seen.add(id);
    int(cap);
    int(since, base[2], now);
    if (!active) continue;
    const [total, high] = pairs[slots.get(id)];
    if (since > now - SPAN) chosen.push({ id, action: "history" });
    else if (total <= cap && cap < high)
      chosen.push({ id, action: "review", total });
  }
  return chosen;
}
module.exports = Object.freeze({ enroll, publish, restore, local });
