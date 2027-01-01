"use strict";
// A public group can announce a drop without knowing who watches a product.
// Every price in the packet comes from the current complete Aisle export.
const Carry = (() => {
  const A = typeof module === "undefined" ? Aisle : require("./aisle.js");
  const P = typeof module === "undefined" ? Patience : require("./patience.js");
  const limit = 3072;
  function check(ok) {
    if (!ok) throw Error("같은 매장·시장·버전의 전체 가격표와 발행 순서, 허용한 묶음을 확인하세요.");
  }
  function context(scope, parts) {
    const text = A.create({
      scope,
      parts,
      step: 0,
      observedAt: 0,
      validUntil: 1,
      prices: [],
      approved: true,
    });
    return A.read(text).scope;
  }
  function equal(spec, scope, parts) {
    check(
      spec.parts === parts && JSON.stringify(spec.scope) === JSON.stringify(context(scope, parts)),
    );
  }
  function encode(spec, index, kind, prices) {
    const { store, country, currency, edition } = spec.scope;
    return JSON.stringify([
      "carry-1",
      kind,
      [
        1,
        store,
        country,
        currency,
        edition,
        spec.step,
        spec.observedAt,
        spec.validUntil,
        spec.parts,
        index,
        prices,
      ],
    ]);
  }
  function read(text, expected) {
    check(typeof text === "string" && text.length <= limit && /^[ -~]+$/.test(text));
    const [v, kind, row] = JSON.parse(text);
    check(v === "carry-1" && ["group", "drops", "recent", "below", "once", "refresh"].includes(kind));
    const [, store, country, currency, edition, step, observedAt, validUntil, parts, index] = row;
    const spec = {
      scope: { store, country, currency, edition },
      step,
      observedAt,
      validUntil,
      parts,
    };
    equal(spec, expected.scope, expected.parts);
    check(index === expected.index);
    const prices = A.piece(spec, index, JSON.stringify(row));
    check((kind === "refresh") === !prices.length);
    check(encode(spec, index, kind, prices) === text);
    return { ...spec, index, kind, prices };
  }
  function issue(history, { approved, kind = "group", repeat = false, termsChanged = false } = {}) {
    check(
      approved === true &&
        ["group", "drops", "recent", "below", "once", "onceBelow", "refresh"].includes(kind) &&
        typeof repeat === "boolean" &&
        (!repeat || ["group", "recent", "once", "below"].includes(kind)) &&
        typeof termsChanged === "boolean" &&
        (!termsChanged || ["group", "below"].includes(kind)),
    );
    check(Array.isArray(history) && history.length >= 2 && history.length <= 16);
    let remaining = 32 * 1024 * 1024,
      previous,
      parse,
      prices,
      older,
      lower;
    const last = new Map(),
      letters = new Map(),
      high = new Map(),
      base = new Map(),
      emitted = new Set();
    for (const text of history) {
      check(typeof text === "string" && (remaining -= text.length) >= 0);
      const spec = A.read(text);
      if (previous) {
        equal(spec, previous.scope, previous.parts);
        check(spec.step > previous.step && spec.observedAt > previous.observedAt);
      } else parse = P.money(spec.scope.currency).parse;
      older = lower;
      lower = new Set();
      for (const [id, value] of spec.prices) {
        const key = id.toLowerCase();
        check(!letters.has(key) || letters.get(key) === id);
        letters.set(key, id);
        const amount = parse(value);
        if (!previous) base.set(id, amount);
        if (kind === "once" || kind === "onceBelow") {
          if (base.has(id) && !emitted.has(id) && amount < base.get(id)) {
            lower.add(id);
            emitted.add(id);
          }
        } else if (last.has(id) && amount < last.get(id)) lower.add(id);
        if (!high.has(id) || amount > high.get(id)) high.set(id, amount);
        last.set(id, amount);
      }
      prices = spec.prices;
      previous = spec;
    }
    const { parts, scope, step, observedAt, validUntil } = previous;
    const groups = Array.from({ length: parts }, () => []);
    for (const pair of prices) groups[A.group(pair[0], parts)].push(pair);
    const packets = [];
    for (const [index, rows] of groups.entries()) {
      const dropped = rows.filter(([id]) => lower.has(id));
      if (!termsChanged && !dropped.length && !(repeat && rows.some(([id]) => older.has(id))))
        continue;
      let payload = dropped;
      if (kind === "refresh") payload = [];
      if (kind === "group") payload = rows;
      if (kind === "recent" || (kind === "once" && repeat))
        payload = rows.filter(([id]) => lower.has(id) || older.has(id));
      if (kind === "below" || kind === "onceBelow")
        payload = rows.filter(([id]) => last.get(id) < high.get(id));
      if (kind !== "refresh" && !payload.length) continue;
      let type = kind === "onceBelow" ? "below" : kind;
      let text = encode(previous, index, type, payload);
      if (text.length > limit) {
        type = "refresh";
        payload = [];
        text = encode(previous, index, type, payload);
      }
      check(text.length <= limit);
      packets.push({ index, kind: type, text, count: payload.length, drops: dropped.length });
    }
    return { scope, parts, step, observedAt, validUntil, packets, declines: lower.size };
  }
  // Registration-only size screen. The next publication may grow, so issue()
  // still enforces the limit on every message.
  function fit(text, minimum = 5) {
    check(Number.isSafeInteger(minimum) && minimum >= 1 && minimum <= 50000);
    const spec = A.read(text);
    const rows = [1, 4, 16, 64, 256].map((parts) => {
      const groups = Array.from({ length: parts }, () => []);
      for (const pair of spec.prices) groups[A.group(pair[0], parts)].push(pair);
      const sizes = groups.map((g, i) => encode({ ...spec, parts }, i, "group", g).length);
      const smallest = Math.min(...groups.map((g) => g.length));
      const peak = Math.max(...sizes);
      return {
        parts,
        peak,
        smallest,
        over: sizes.filter((n) => n > limit).length,
        fits: smallest >= minimum && peak <= limit,
      };
    });
    return { rows, minimum, first: rows.find((x) => x.fits)?.parts ?? null };
  }
  return Object.freeze({ issue, read, context, limit, fit });
})();
if (typeof module !== "undefined") module.exports = Carry;
