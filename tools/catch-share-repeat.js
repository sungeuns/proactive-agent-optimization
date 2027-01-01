"use strict";
// Event time for every ceiling, without telling the publisher which ceilings
// are watched. All state is proposal-only: no messages or orders are issued.
const board = require("./catch-share.js");
const fmt = "entries",
  span = 180;
function check(ok) {
  if (!ok) throw new Error("Invalid price history or local watch");
}
function exact(n, min = 0, max = 1e12) {
  check(Number.isSafeInteger(n) && n >= min && n <= max);
}
function publish(base, through, edits) {
  const [v, key, , , rows] = board.publish(base, through, edits, "journal");
  const updated = new Map(),
    before = [];
  for (const [, i, value] of rows) {
    before.push(updated.get(i) ?? base[3][i][1]);
    updated.set(i, value);
  }
  const out = new Map();
  for (let n = rows.length - 1; n >= 0; n--) {
    const [at, i] = rows[n];
    if (at <= through - span) break;
    const item = out.get(i) ?? [i, updated.get(i)];
    if (before[n] > item.at(-1)) {
      item.push(at, before[n]);
      out.set(i, item);
    }
  }
  for (const [i, value] of updated)
    if (!out.has(i) && value !== base[3][i][1]) out.set(i, [i, value]);
  return [v, key, through, fmt, [...out.values()].sort((a, b) => a[0] - b[0])];
}
function open(base, packet, scope, now) {
  check(Array.isArray(packet) && packet.length === 5 && packet[3] === fmt);
  const [v, key, through, , data] = packet;
  // Validate the starting board, its identity, the clock and scope.
  const initial = board.restore(
    base,
    [v, key, through, "patch", []],
    scope,
    now,
  );
  check(Array.isArray(data) && data.length <= initial.length);
  const slots = new Map(base[3].map(([id], i) => [id, i]));
  const prices = initial.map(([x], i) => [i, x]);
  let prior = -1;
  for (const r of data) {
    check(
      Array.isArray(r) &&
        r.length >= 2 &&
        r.length % 2 === 0 &&
        r.length <= 2 + span * 2,
    );
    const [i, total] = r;
    exact(i, prior + 1, initial.length - 1);
    exact(total);
    check(r.length > 2 || total !== initial[i][0]);
    for (let j = 2; j < r.length; j += 2) {
      exact(r[j], now - span + 1, j === 2 ? now : r[j - 2] - 1);
      exact(r[j + 1], r[j - 1] + 1);
    }
    // At the very first window the anchor is visible. If a retained
    // price ended one minute later it must be the opening price.
    if (now - span === base[2]) check(r.at(-1) >= initial[i][0]);
    if (r.length > 2 && r.at(-2) === base[2] + 1)
      check(r.at(-1) === initial[i][0]);
    prior = i;
    prices[i] = [...r];
  }
  function quote(id, limit) {
    exact(limit);
    check(slots.has(id));
    const r = prices[slots.get(id)],
      total = r[1],
      high = r.at(-1);
    if (total <= limit)
      for (let j = 2; j < r.length; j += 2)
        if (r[j + 1] > limit) return { total, high, entered: r[j] };
    return { total, high, entered: null };
  }
  const anchor = base[2];
  function decide(watch, previous = null) {
    const { id, limit, since, active } = watch;
    exact(since, 0, now);
    check(typeof active === "boolean");
    const { total, entered } = quote(id, limit);
    if (previous !== null) {
      check(
        previous.scope === scope &&
          previous.id === id &&
          previous.limit === limit &&
          previous.since === since,
      );
      exact(previous.checked, since, now);
      check(
        typeof previous.revoked === "boolean" && (!previous.revoked || !active),
      );
    }
    const state = { scope, id, limit, since, checked: now, revoked: !active };
    if (!active) return { action: "withdrawn", state };
    if (entered === null || entered <= since) return { action: "quiet", state };
    if (previous && entered <= previous.checked)
      return { action: "repeat", state };
    return { action: "review", total, entered, until: entered + span, state };
  }
  return Object.freeze({ quote, decide, scope, anchor, through });
}
module.exports = Object.freeze({ publish, open });
