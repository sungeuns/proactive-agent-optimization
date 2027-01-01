"use strict";
// A local event replay, one opt-in, one store and a single fixed sale end.
// Does not open sockets or act on a candidate. Events must come from a trusted harness.
const shortlist = (() => {
  const stockReader =
    typeof module !== "undefined"
      ? require("./offerwatch_renew_stock.cjs")
      : stock;
  const need = (v) => {
    if (!v) throw Error("invalid replay");
  };
  const uint = (n) => Number.isSafeInteger(n) && n >= 0 && n < 1e10;
  const token = (x) =>
    typeof x === "string" && /^[A-Z][A-Z0-9-]{0,31}$/.test(x);
  const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  function replay(input) {
    need(Array.isArray(input) && input.length === 6);
    const [shop, keys, cap, enrolled, allowed, events] = input;
    need(
      token(shop) &&
        Array.isArray(keys) &&
        keys.length > 0 &&
        keys.length <= 64 &&
        keys.every(token) &&
        new Set(keys).size === keys.length,
    );
    need(
      uint(cap) &&
        uint(enrolled) &&
        typeof allowed === "boolean" &&
        Array.isArray(events) &&
        events.length <= 256,
    );
    let permitted = allowed,
      last = enrolled,
      version = 0,
      doc = null,
      requested = 0,
      pending = null,
      candidate = null,
      basis = new Map();
    const history = [],
      requests = [];
    for (const event of events) {
      need(Array.isArray(event) && event.length >= 2);
      const [kind, now] = event;
      need(uint(now) && now >= last);
      last = now;
      if (kind === "revoke") {
        need(event.length === 2);
        permitted = false;
      }
      if (!permitted) {
        candidate = pending = null;
        history.push("revoked");
        continue;
      }
      if (doc && (now >= doc[3] - 1 || now - doc[2] > 5))
        candidate = pending = null;
      if (kind === "clock") {
        need(event.length === 2);
        history.push(
          !doc
            ? "wait"
            : now >= doc[3] - 1
              ? "late"
              : now - doc[2] > 5
                ? "refresh"
                : candidate
                  ? "matched"
                  : pending
                    ? "check"
                    : "hold",
        );
        continue;
      }
      if (kind === "snapshot") {
        const [, , v, next] = event;
        need(
          event.length === 4 &&
            uint(v) &&
            v > 0 &&
            Array.isArray(next) &&
            uint(next[2]) &&
            next[2] <= now,
        );
        const state = stockReader.review(
          next,
          shop,
          keys.join(","),
          now,
          cap,
          true,
        );
        if (v < version) {
          history.push("old");
          continue;
        }
        if (v === version) {
          need(eq(doc, next));
          history.push("repeat");
          continue;
        }
        need(
          next[2] >= enrolled &&
            (!doc || (next[2] >= doc[2] && next[3] === doc[3])),
        );
        const previous = doc;
        version = v;
        doc = next;
        candidate = pending = null;
        if (state.status === "refresh" || state.status === "late") {
          history.push(state.status);
          continue;
        }
        for (const [k, reg, price] of doc[4]) {
          if (keys.includes(k) && reg === price) basis.set(k, [price, doc[2]]);
        }
        const rows = doc[4].filter(([k, reg, price]) => {
          const proof = basis.get(k);
          return (
            proof && proof[1] < doc[2] && proof[0] === reg && price < proof[0]
          );
        });
        if (!rows.length) {
          history.push("no_sale");
          continue;
        }
        const decision = stockReader.review(
          [...doc.slice(0, 4), rows],
          shop,
          keys.join(","),
          now,
          cap,
          true,
        );
        if (decision.status !== "check") {
          history.push(decision.status);
          continue;
        }
        pending = [version, shop, decision.sku, 1];
        requested = now;
        requests.push(pending);
        history.push(previous ? "check" : "wait");
      } else if (kind === "quote") {
        const [, , v, receipt] = event;
        need(event.length === 4 && uint(v) && v > 0);
        if (!pending || pending[0] !== v) {
          history.push("unmatched");
          continue;
        }
        const sku = pending[2];
        pending = null;
        const filtered = [
          ...doc.slice(0, 4),
          doc[4].filter((r) => r[0] === sku),
        ];
        const result = stockReader.compare(
          filtered,
          shop,
          keys.join(","),
          now,
          cap,
          true,
          receipt,
        );
        if (result.status === "matched" && receipt[2] >= requested) {
          candidate = [version, sku, result.total];
          history.push("matched");
        } else {
          candidate = null;
          history.push("hold");
        }
      } else throw Error("unknown event");
    }
    return { history, requests, pending, candidate, sent: 0, orders: 0 };
  }
  const example = (change, cap = 12000, allowed = true, wait = 0) => {
    need(
      ["release", "held", "revoked", "stable", "delay"].includes(change) &&
        uint(wait),
    );
    const snapshot = (at, a, b, regular = false) => [
      "ow-demo-one-krw",
      "SEOUL",
      at,
      180,
      [
        ["TEA-100", 12000, regular ? 12000 : 8100, 2500, a],
        ["TEA-200", 16000, regular ? 16000 : 8900, 2500, b],
      ],
    ];
    const quote = (v, at, sku, p) => [
      "quote",
      at,
      v,
      ["SEOUL", sku, at, 1, p, 2500, p + 2500, "KRW", false],
    ];
    const release = change === "release" || change === "delay";
    let events = [
      ["snapshot", 100, 1, snapshot(100, true, true, true)],
      ["snapshot", 110, 2, snapshot(110, false, true)],
    ];
    if (change !== "delay") events.push(quote(2, 111, "TEA-200", 8900));
    if (change === "revoked") events.push(["revoke", 112]);
    events.push([
      "snapshot",
      113,
      3,
      snapshot(113, release, change !== "held"),
    ]);
    if (change === "delay") events.push(quote(2, 114, "TEA-200", 8900));
    if (change !== "held")
      events.push(
        release
          ? quote(3, 115, "TEA-100", 8100)
          : quote(3, 115, "TEA-200", 8900),
      );
    events.push(["clock", 115 + wait]);
    return ["SEOUL", ["TEA-100", "TEA-200"], cap, 99, allowed, events];
  };
  return Object.freeze({ replay, example });
})();
if (typeof module !== "undefined") {
  module.exports = shortlist;
  if (require.main === module) {
    try {
      const fs = require("node:fs"),
        raw = Buffer.alloc(262145);
      let n = 0;
      while (n < raw.length) {
        const len = fs.readSync(0, raw, n, raw.length - n, null);
        if (!len) break;
        n += len;
      }
      if (n === raw.length) throw Error();
      const text = raw
          .subarray(0, n)
          .toString("utf8")
          .replace(/\r?\n$/, ""),
        value = JSON.parse(text);
      if (JSON.stringify(value) !== text || process.argv.length !== 2)
        throw Error();
      console.log(JSON.stringify(shortlist.replay(value)));
    } catch {
      console.error("입력 오류로 검토를 보류했습니다.");
      process.exitCode = 2;
    }
  }
}
