"use strict";
// Local example contract. The host authenticates the seller and retains its own watches.
const offerWatchWake = (() => {
  const valid = (ok) => {
    if (!ok) throw new Error("hold");
  };
  const sku = (s) => typeof s === "string" && /^[a-zA-Z0-9_.-]{1,64}$/.test(s);
  const ms = (t) => Number.isSafeInteger(t) && t > 0;
  const money = (t) => ms(t) && t < 1e11;
  const nonce = (s) => typeof s === "string" && /^[0-9a-f]{24}$/.test(s);
  function choose(rows, watches, at, limit, consent) {
    valid(
      consent === true &&
        ms(at) &&
        Number.isInteger(limit) &&
        limit >= 1 &&
        limit <= 5,
    );
    valid(Array.isArray(rows) && rows.length <= 100 && watches instanceof Map);
    const seen = new Set(),
      picks = [];
    for (const row of rows) {
      valid(Array.isArray(row) && row.length === 5);
      const [name, unit, end, stamp, prior] = row;
      valid(sku(name) && !seen.has(name) && money(unit) && ms(end));
      seen.add(name);
      const current = stamp === null && prior === null;
      const start = ms(stamp) && prior === null;
      const absent = stamp === 0 && prior === 0;
      valid(current || start || absent || (ms(stamp) && money(prior)));
      if (!watches.has(name) || at >= end || absent) continue;
      const [since, cap] = watches.get(name);
      valid(ms(since) && since < at && money(cap));
      if (
        unit > cap ||
        (!current &&
          (stamp <= since || stamp > at || (!start && unit >= prior)))
      )
        continue;
      picks.push({ name, unit, end, cap });
    }
    return picks
      .sort((a, b) => a.unit - b.unit || (a.name < b.name ? -1 : 1))
      .slice(0, limit);
  }
  function request(item, token, at) {
    valid(
      nonce(token) && sku(item.name) && ms(at) && ms(item.end) && item.end > at,
    );
    return [
      "q1",
      item.name,
      "KR",
      "63122",
      1,
      token,
      Math.min(at + 10000, item.end),
    ];
  }
  function verify(item, ask, reply, before, after) {
    valid(
      Array.isArray(ask) && ask.length === 7 && ms(after) && before <= after,
    );
    const expected = request(item, ask[5], before);
    valid(expected.every((v, i) => v === ask[i]));
    valid(Array.isArray(reply) && reply.length === 9);
    const [kind, name, currency, unit, fee, total, ok, observed, ref] = reply;
    valid(
      kind === "q1" &&
        name === item.name &&
        currency === "KRW" &&
        ok === true &&
        ref === ask[5],
    );
    valid(
      unit === item.unit &&
        money(unit) &&
        Number.isSafeInteger(fee) &&
        fee >= 0 &&
        money(total) &&
        unit + fee === total &&
        money(item.cap) &&
        total <= item.cap,
    );
    valid(
      ms(observed) && before <= observed && observed <= after && after < ask[6],
    );
    return [name, total, ask[6]];
  }
  // The digest lists alternative single-item totals. They are never added into a basket.
  function message(verified, now, consent) {
    valid(
      consent === true &&
        ms(now) &&
        Array.isArray(verified) &&
        verified.length <= 5,
    );
    const unique = new Set(),
      lines = [];
    for (const row of verified) {
      valid(Array.isArray(row) && row.length === 3);
      const [name, total, end] = row;
      valid(sku(name) && money(total) && ms(end) && !unique.has(name));
      unique.add(name);
      if (end > now) lines.push(name + " " + total + "원");
    }
    return lines.length
      ? {
          title: "배송 포함 단품 " + lines.length + "개",
          body: lines.join(" · "),
        }
      : null;
  }
  return { choose, request, verify, message };
})();
if (typeof module === "object" && module.exports)
  module.exports = offerWatchWake;
