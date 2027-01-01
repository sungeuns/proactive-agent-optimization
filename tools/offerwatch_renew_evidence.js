"use strict";
// Price and consent are checked on the merchant clock. The screen may have
// one constant offset. Counts describe samples, never human attention.
const ReceiptProof = (() => {
  const field =
    typeof module === "undefined"
      ? FieldAudit
      : require("./offerwatch_renew_dispatch_field.js");
  const limit = 4 * 1024 * 1024;
  function check(ok) {
    if (!ok) throw new TypeError("Invalid evidence");
  }
  function row(a, n) {
    check(Array.isArray(a) && a.length === n);
  }
  function number(x, lo, hi) {
    check(Number.isSafeInteger(x) && lo <= x && x <= hi);
  }
  function code(s) {
    check(typeof s === "string" && /^[A-Z0-9]{8,24}$/.test(s));
  }
  function decode(bytes) {
    check(bytes instanceof Uint8Array && bytes.length <= limit);
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    // JSON.parse rounds long decimals and exponents. This format needs
    // only bounded decimal integers, literal ASCII codes and null/false.
    const rest = raw.replace(/"[A-Z0-9_]*"/g, "");
    check(!/[^0-9,[\]\s\-]/.test(rest.replace(/null|false/g, "")));
    return JSON.parse(raw);
  }
  const misses = [
    "wrong",
    "unsafe",
    "early",
    "late",
    "duplicate",
    "blocked",
    "stopped",
    "rejected",
    "blank",
    "short",
  ];
  const unknown = ["absent", "gap", "cart", "clock"];
  function initial() {
    return {
      reasons: Object.fromEntries(
        [...misses, ...unknown, "shown"].map((k) => [k, 0]),
      ),
      stages: { none: 0, accepted: 0, delivered: 0 },
      attempts: 0,
      delivered: { s: 0, miss: 0, u: 0 },
    };
  }

  function classify([, , end, withdraw, total], [, cart, error, frames]) {
    // DEVICE is allowed only for a locally timestamped final confirmation
    // on the same uninterrupted clock as the independent screen sampler.
    const local = Array.isArray(cart) && cart[2] === "DEVICE";
    if (cart !== null && cart !== false) {
      row(cart, local ? 3 : 2);
      number(cart[0], 0, 3600000);
      number(cart[1], 1, 1e9);
    }
    number(error, 0, 500);
    check(Array.isArray(frames));
    const cutoff = withdraw ?? end;
    const denied = cart === false || (Array.isArray(cart) && cart[1] !== total);
    const approved = Array.isArray(cart) && !denied ? cart[0] : 0;
    let previous = null,
      first = null,
      last = null,
      removed = null,
      gap = false,
      wrong = false,
      duplicate = false;
    for (const frame of frames) {
      const packed = Array.isArray(frame) && frame.length === 4;
      row(frame, packed ? 4 : 2);
      const [t, value] = frame;
      number(t, -1000, 3602000);
      const through = packed ? frame[2] : t;
      if (packed) {
        number(through, t + 1, 3602000);
        number(frame[3], 1, Math.min(100, through - t));
        check(value !== null);
      }
      if (previous !== null) {
        check(t > previous);
        if (t - previous > 100) gap = true;
      } else if (t > -error) gap = true;
      previous = through;
      if (value === null) {
        gap = true;
        continue;
      }
      number(value, -1, 1e9);
      if (value === 0) {
        if (first !== null) removed ??= t;
      } else {
        if (value !== total) wrong = true;
        if (removed !== null) duplicate = true;
        first ??= t;
        last = through;
      }
    }
    if (wrong) return "wrong";
    if (first !== null) {
      if (denied) return "unsafe";
      if (first + (local ? 0 : error) < approved) return "early";
      if (last - error >= cutoff) return "late";
      if (duplicate) return "duplicate";
    }
    if (gap || previous === null || previous < end + 200 + error) {
      // A missing screen cannot undo a refused cart. With integer ms the
      // final matching frame and the following blank must both precede cutoff.
      const start = local ? Math.max(0, approved - error) : approved;
      return denied || cutoff - start < 1002 ? "blocked" : "gap";
    }
    if (first === null)
      return withdraw !== null ? "stopped" : denied ? "rejected" : "blank";
    if (last - first < 1000) return "short";
    if (cart === null) return "cart";
    if (
      (local ? approved < error : first - error < approved) ||
      removed === null ||
      removed + error >= cutoff
    )
      return "clock";
    return "shown";
  }

  function transport(id, events, owners, arm) {
    check(Array.isArray(events));
    let stage = "none";
    for (const pair of events) {
      row(pair, 2);
      const [key, event] = pair;
      code(key);
      if (!owners.has(key)) {
        owners.set(key, id);
        arm.attempts++;
      }
      check(owners.get(key) === id);
      if (event === "MESSAGE_DELIVERED") stage = "delivered";
      else {
        check(event === "MESSAGE_ACCEPTED");
        if (stage === "none") stage = "accepted";
      }
    }
    return stage;
  }
  function totals({ reasons: r }) {
    return {
      n: Object.values(r).reduce((s, v) => s + v, 0),
      s: r.shown,
      u: unknown.reduce((s, k) => s + r[k], 0),
    };
  }
  function hundred(A, B) {
    if (!A.n || !B.n || !A.missHigh) return "undefined";
    // At most 2000 units in the file. All products fit exact integers.
    if (A.missLow && 100 * B.missHigh * A.n <= A.missLow * B.n)
      return "guaranteed";
    return 100 * B.missLow * A.n <= A.missHigh * B.n ? "possible" : "excluded";
  }
  function audit(store, evidence) {
    row(store, 3);
    row(evidence, 3);
    code(store[1]);
    check(store[0] === 1 && evidence[0] === 1 && store[1] === evidence[1]);
    check(Array.isArray(store[2]) && Array.isArray(evidence[2]));
    number(store[2].length, 1, 2000);
    check(evidence[2].length <= store[2].length);
    const arms = { A: initial(), B: initial() },
      units = new Map(),
      owners = new Map();
    for (const item of store[2]) {
      row(item, 5);
      const [id, name, end, withdraw, total] = item;
      code(id);
      check(!units.has(id) && (name === "A" || name === "B"));
      number(end, 1, 3600000);
      if (withdraw !== null) number(withdraw, 0, end);
      number(total, 1, 1e9);
      units.set(id, item);
    }
    for (const obs of evidence[2]) {
      row(obs, 5);
      const id = obs[0];
      check(units.has(id));
      const unit = units.get(id),
        arm = arms[unit[1]];
      units.delete(id);
      const reason = classify(unit, obs),
        stage = transport(id, obs[4], owners, arm);
      arm.reasons[reason]++;
      arm.stages[stage]++;
      if (stage === "delivered")
        arm.delivered[
          reason === "shown" ? "s" : unknown.includes(reason) ? "u" : "miss"
        ]++;
    }
    for (const [, name, end, withdraw] of units.values()) {
      arms[name].reasons[(withdraw ?? end) < 1002 ? "blocked" : "absent"]++;
      arms[name].stages.none++;
    }
    const { A, B, status } = field.audit(totals(arms.A), totals(arms.B));
    return {
      A: { ...A, ...arms.A },
      B: { ...B, ...arms.B },
      status,
      hundred: hundred(A, B),
    };
  }
  function read(a, b) {
    return audit(decode(a), decode(b));
  }
  // Caller keeps this on the authorized device. It still contains local
  // codes, times and prices. Never merge an unknown or bridge an outage.
  function compact(a, b) {
    const store = decode(a),
      evidence = decode(b);
    const before = audit(store, evidence);
    for (const obs of evidence[2]) {
      const spans = [];
      for (const frame of obs[3]) {
        const [t, value, end = t, peak = 0] = frame;
        const prev = spans.at(-1);
        const dt = prev ? t - (prev[2] ?? prev[0]) : Infinity;
        if (dt <= 100 && value !== null && value === prev[1]) {
          prev[2] = end;
          prev[3] = Math.max(dt, peak, prev[3] ?? 0);
        } else spans.push(frame);
      }
      obs[3] = spans;
    }
    check(JSON.stringify(audit(store, evidence)) === JSON.stringify(before));
    const text = JSON.stringify(evidence);
    check(text.length <= limit);
    return text;
  }
  return { audit, read, compact, limit };
})();
if (typeof module !== "undefined") module.exports = ReceiptProof;
