// SPDX-License-Identifier: Apache-2.0
// OfferWatch 0.2 • One public message or synthetic observation. No network, clock or persistent state.
(function () {
  "use strict";

  const LIMIT = 16384;
  const loneSurrogate = /[\uD800-\uDFFF]/u;

  // Check raw tokens before numbers can be rounded or duplicate keys collapsed.
  // Decode each string with JSON.parse, including escaped property names.
  function read(text) {
    function expect(ok) {
      if (!ok) throw new SyntaxError("Invalid observation");
    }
    expect(
      typeof text === "string" &&
        text.length <= LIMIT &&
        !loneSurrogate.test(text) &&
        new TextEncoder().encode(text).length <= LIMIT,
    );
    let i = 0;
    const string =
      /"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"/y;
    const atom = /true|false|null|0|[1-9][0-9]*/y;
    function space() {
      while (i < text.length && " \t\n\r".includes(text[i])) i++;
    }
    function token(pattern) {
      pattern.lastIndex = i;
      const match = pattern.exec(text);
      expect(match);
      i = pattern.lastIndex;
      return JSON.parse(match[0]);
    }
    function word() {
      const s = token(string);
      expect(!loneSurrogate.test(s));
      return s;
    }
    function value(depth) {
      space();
      const start = text[i];
      if (start === '"') return word();
      if (start !== "{" && start !== "[") {
        const x = token(atom);
        expect(typeof x !== "number" || Number.isSafeInteger(x));
        return x;
      }
      expect(depth < 8);
      const array = start === "[";
      const end = array ? "]" : "}";
      const result = array ? [] : Object.create(null);
      i++;
      space();
      if (text[i] !== end) {
        for (;;) {
          if (array) result.push(value(depth + 1));
          else {
            const key = word();
            expect(!Object.hasOwn(result, key));
            space();
            expect(text[i++] === ":");
            result[key] = value(depth + 1);
          }
          space();
          if (text[i] === end) break;
          expect(text[i++] === ",");
          space();
        }
      }
      i++;
      return result;
    }
    const packet = value(0);
    space();
    expect(i === text.length);
    return packet;
  }

  function exact(obj, keys) {
    return (
      obj !== null &&
      typeof obj === "object" &&
      !Array.isArray(obj) &&
      Object.keys(obj).length === keys.length &&
      keys.every((k) => Object.hasOwn(obj, k))
    );
  }
  const id = (s) =>
    typeof s === "string" &&
    /^[A-Za-z0-9_.-]{1,64}$/.test(s) &&
    s !== "." &&
    s !== "..";
  const positive = (n) => Number.isSafeInteger(n) && n > 0;
  const scope = (x) => id(x.merchant) && id(x.sku);
  function seconds(s) {
    if (
      typeof s !== "string" ||
      !/^(?!0000)\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s)
    )
      return NaN;
    const ms = Date.parse(s);
    // The date parser can normalize e.g. February 30 or 24:00 to the next day.
    return Number.isFinite(ms) &&
      new Date(ms).toISOString() === s.slice(0, 19) + ".000Z"
      ? ms / 1000
      : NaN;
  }

  function hintSeconds(hint) {
    if (
      !exact(hint, ["eventId", "name", "timestamp", "data"]) ||
      !id(hint.eventId) ||
      hint.name !== "offer.changed" ||
      !exact(hint.data, ["merchant", "sku", "version"]) ||
      !scope(hint.data) ||
      !positive(hint.data.version)
    )
      return NaN;
    return seconds(hint.timestamp);
  }

  function validQuote(quote) {
    return (
      exact(quote, [
        "merchant",
        "sku",
        "version",
        "currency",
        "total",
        "stock",
        "valid_until",
      ]) &&
      scope(quote) &&
      quote.currency === "KRW" &&
      positive(quote.version) &&
      positive(quote.total) &&
      positive(quote.valid_until) &&
      typeof quote.stock === "boolean"
    );
  }

  const reject = (reason) => ({ decision: "reject", reason });
  const silent = (reason) => ({ decision: "silent", reason });

  // Validate a single wire message without inferring trust, freshness or consent.
  function validate(text, kind) {
    if (kind !== "hint" && kind !== "quote")
      throw new RangeError("Expected hint or quote");
    let message;
    try {
      message = read(text);
    } catch {
      return reject("json");
    }
    const valid =
      kind === "hint"
        ? Number.isFinite(hintSeconds(message))
        : validQuote(message);
    return valid ? { decision: "valid", reason: kind } : reject(kind);
  }

  function check(text) {
    let packet;
    try {
      packet = read(text);
    } catch {
      return reject("json");
    }
    if (
      !exact(packet, ["hint", "quote", "watch", "now"]) ||
      !positive(packet.now)
    )
      return reject("packet");
    const { hint, quote, watch, now } = packet;
    const at = hintSeconds(hint);
    if (!Number.isFinite(at)) return reject("hint");
    if (!validQuote(quote)) return reject("quote");
    if (
      !exact(watch, [
        "merchant",
        "sku",
        "ceiling",
        "expires",
        "seen",
        "announced",
        "active",
        "completed",
        "duplicate",
      ]) ||
      !scope(watch) ||
      ![watch.ceiling, watch.expires, watch.seen, watch.announced].every(
        positive,
      ) ||
      ![watch.active, watch.completed, watch.duplicate].every(
        (x) => typeof x === "boolean",
      )
    )
      return reject("watch");

    if (
      [hint.data, quote].some(
        (x) => x.merchant !== watch.merchant || x.sku !== watch.sku,
      )
    )
      return reject("scope");
    if (now < at || now - at >= 300) return reject("time");
    if (!watch.active) return silent("revoked");
    if (watch.completed) return silent("completed");
    if (now >= watch.expires) return silent("grant-expired");
    if (watch.duplicate || hint.data.version <= watch.seen)
      return silent("duplicate");
    if (quote.version < Math.max(hint.data.version, watch.announced))
      return { decision: "retry", reason: "behind" };
    if (now >= quote.valid_until) return silent("expired");
    if (!quote.stock) return silent("sold-out");
    if (quote.total > watch.ceiling) return silent("over-budget");
    return { decision: "candidate", reason: "eligible" };
  }

  async function cli() {
    if (process.argv.length === 3 && process.argv[2] === "--example") {
      const item = { merchant: "demo", sku: "Q" };
      console.log(
        JSON.stringify(
          {
            hint: {
              eventId: "evt_01",
              name: "offer.changed",
              timestamp: "2030-01-01T00:00:00Z",
              data: { ...item, version: 2 },
            },
            quote: {
              ...item,
              currency: "KRW",
              total: 700000,
              stock: true,
              version: 2,
              valid_until: 1893458700,
            },
            watch: {
              ...item,
              ceiling: 700000,
              expires: 1893459600,
              seen: 1,
              announced: 1,
              active: true,
              completed: false,
              duplicate: false,
            },
            now: 1893456005,
          },
          null,
          2,
        ),
      );
      return;
    }
    const mode = process.argv[2];
    if (
      process.argv.length > 3 ||
      ![undefined, "--hint", "--quote"].includes(mode)
    ) {
      console.error("Usage: node offerwatch.js [--example | --hint | --quote]");
      process.exitCode = 2;
      return;
    }
    let result;
    try {
      const chunks = [];
      let size = 0;
      for await (const chunk of process.stdin) {
        size += chunk.length;
        if (size > LIMIT) throw new RangeError();
        chunks.push(chunk);
      }
      // Preserve a BOM so that the same grammar rejects it in both runtimes.
      const decoder = new TextDecoder("utf-8", {
        fatal: true,
        ignoreBOM: true,
      });
      const text = decoder.decode(Buffer.concat(chunks));
      result = mode ? validate(text, mode.slice(2)) : check(text);
    } catch {
      result = reject("json");
    }
    console.log(JSON.stringify(result));
    if (result.decision === "reject") process.exitCode = 1;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { check, validate };
    if (require.main === module) cli();
  } else {
    globalThis.OfferWatch = { check, validate };
  }
})();
