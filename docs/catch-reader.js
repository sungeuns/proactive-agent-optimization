// Offline reader for OfferWatch-Run-1. No timers, storage or network access.
(function () {
  "use strict";

  const MAX_BODY = 2_097_152;
  const MAX_LINE = 16 * 1024 * 1024;
  const LIFETIME = 10_800;
  const packets = new WeakMap();
  const watchFields = ["series", "sku", "cap", "stop"];

  function check(ok) {
    if (!ok) throw new Error("Invalid input");
  }

  function exact(value, fields) {
    return (
      value !== null &&
      typeof value === "object" &&
      !Array.isArray(value) &&
      Object.keys(value).length === fields.length &&
      fields.every((key) => Object.prototype.hasOwnProperty.call(value, key))
    );
  }

  function seriesName(value) {
    return (
      typeof value === "string" && /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(value)
    );
  }

  function skuName(value) {
    return (
      typeof value === "string" &&
      /^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/.test(value)
    );
  }

  function time(value) {
    return Number.isInteger(value) && value > 0 && value <= 9_999_999_999;
  }

  function amount(value) {
    return Number.isInteger(value) && value > 0 && value <= 999_999_999_999;
  }

  function fits(value, limit) {
    // One UTF-16 code unit contributes at most three UTF-8 bytes.
    return (
      value.length <= limit &&
      (value.length * 3 <= limit ||
        new TextEncoder().encode(value).length <= limit)
    );
  }

  function decode(body) {
    try {
      return JSON.parse(body);
    } catch {
      throw new Error("Invalid input");
    }
  }

  // A handle is valid only in this reader instance. The row index stays private.
  function parse(body, series, at) {
    check(seriesName(series) && time(at));
    check(
      typeof body === "string" &&
        body.length <= MAX_BODY &&
        !/[^\[\]",A-Za-z0-9_.-]/.test(body),
    );
    const data = decode(body);
    check(Array.isArray(data) && data.length === 4);
    const [tag, name, times, rows] = data;
    check(tag === "OfferWatch-Run-1" && name === series);
    check(Array.isArray(times) && times.length >= 1 && times.length <= 8);
    check(times.every((t, i) => time(t) && (!i || t > times[i - 1])));
    check(times[times.length - 1] === at);
    check(Array.isArray(rows) && rows.length <= 2000);

    const index = new Map();
    const folded = new Set();
    let previous = "";
    for (const row of rows) {
      check(Array.isArray(row) && row.length === 2);
      const [sku, prices] = row;
      check(skuName(sku) && sku > previous && !folded.has(sku.toLowerCase()));
      check(
        Array.isArray(prices) &&
          prices.length >= 1 &&
          prices.length <= times.length &&
          prices.every(amount),
      );
      folded.add(sku.toLowerCase());
      index.set(sku, Object.freeze(prices));
      previous = sku;
    }
    // The bounded schema above contains only ASCII strings and safe integers.
    check(JSON.stringify(data) === body);
    const handle = Object.freeze({});
    packets.set(handle, {
      body,
      series,
      at,
      times: Object.freeze(times),
      index,
    });
    return handle;
  }

  function equal(a, b) {
    return a.length === b.length && a.every((v, i) => v === b[i]);
  }

  function overlap(old, times, prices) {
    check(times[0] >= old.times[0]);
    if (times[0] > old.at) return false;
    const start = old.times.indexOf(times[0]);
    check(start >= 0);
    const shared = old.times.slice(start);
    check(equal(shared, times.slice(0, shared.length)));
    const newCount = times.length - shared.length;
    // A suffix shorter than the new observations has a gap after the overlap.
    if (prices.length >= newCount) {
      const carried = prices.slice(0, prices.length - newCount);
      check(equal(carried, old.prices.slice(-shared.length)));
    }
    return true;
  }

  function crossing(old, watch, now, times, prices) {
    const total = prices[prices.length - 1];
    if (
      old.registered === null ||
      !old.prices.length ||
      !prices.length ||
      total > watch.cap
    )
      return null;
    const earliest = Math.max(old.at, old.registered, now - LIFETIME);
    const offset = times.length - prices.length;
    for (let i = prices.length - 2; i >= 0; i--) {
      const over_at = times[offset + i];
      if (over_at < earliest) break;
      if (prices[i] > watch.cap)
        return {
          status: "review",
          observed: times[times.length - 1],
          over_at,
          total,
        };
    }
    return null;
  }

  function close(status) {
    return { state: { closed: status }, reply: { status } };
  }

  // Pass null on initialization, then the prior state (or its JSON round-trip).
  // A live state retains the exact raw string for replay checks. Watches using
  // one handle share that string in memory. Serializing each copies its bytes.
  function step(old, watch, event, packet) {
    check(
      exact(watch, watchFields) &&
        seriesName(watch.series) &&
        skuName(watch.sku) &&
        amount(watch.cap) &&
        time(watch.stop),
    );
    check(Array.isArray(event));
    const [kind, now, at, body] = event;
    const sync = kind === "sync";
    if (old === null) check(sync && now < watch.stop);
    else if (!old.closed)
      check(watchFields.every((field) => old.watch[field] === watch[field]));

    let parsed;
    if (packet !== undefined) {
      parsed = packets.get(packet);
      check(
        sync &&
          parsed &&
          parsed.body === body &&
          parsed.series === watch.series &&
          parsed.at === at,
      );
    }
    if (kind === "withdraw") {
      check(event.length === 1);
      return close("withdrawn");
    }
    check(sync || kind === "peek" || kind === "take");
    check(
      event.length === (sync ? 4 : 3) && time(now) && time(at) && at <= now,
    );
    if (sync && !parsed)
      check(
        typeof body === "string" && body.length > 0 && fits(body, MAX_BODY),
      );
    if (old && old.closed) return close(old.closed);
    if (old) {
      check(now >= old.now);
      if (now >= watch.stop) return close("expired");
      check(sync ? at >= old.at : at === old.at);
      if (at === old.at && (!sync || old.body === body)) {
        const pending =
          old.pending && now - old.pending.over_at <= LIFETIME
            ? old.pending
            : null;
        const reply = sync
          ? { status: "replay" }
          : pending
            ? { ...pending }
            : { status: "empty" };
        return {
          state: { ...old, now, pending: kind === "take" ? null : pending },
          reply,
        };
      }
    }

    if (!parsed) parsed = packets.get(parse(body, watch.series, at));
    if (old && at === old.at) return close("conflict");
    const { times, index } = parsed;
    const prices = index.get(watch.sku) || [];
    const pending =
      old && overlap(old, times, prices)
        ? crossing(old, watch, now, times, prices)
        : null;
    const registered =
      old && old.registered !== null
        ? old.registered
        : prices.length
          ? now
          : null;
    return {
      state: {
        watch: { ...watch },
        now,
        at,
        body: parsed.body,
        times,
        prices,
        registered,
        pending,
      },
      reply: { status: "stored" },
    };
  }

  function inspect(call) {
    try {
      check(exact(call, ["watch", "events"]));
      const { watch, events } = call;
      check(
        Array.isArray(events) && events.length >= 1 && events.length <= 128,
      );
      check(fits(JSON.stringify(call), MAX_LINE));
      const results = [];
      let state = null;
      for (const event of events) {
        const next = step(state, watch, event);
        state = next.state;
        results.push(next.reply);
      }
      return { status: "ok", results };
    } catch {
      return { status: "reject" };
    }
  }

  const api = Object.freeze({ inspect, parse, step });
  if (typeof window !== "undefined") window.CatchReader = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    if (typeof require === "function" && require.main === module) run();
  }

  // Frame on LF before decoding. Discard the remainder of an oversized line
  // without retaining it or losing the following call.
  async function run() {
    const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
    const parts = [];
    let length = 0;
    function emit() {
      let result;
      try {
        check(length <= MAX_LINE);
        result = inspect(decode(decoder.decode(Buffer.concat(parts, length))));
      } catch {
        result = { status: "reject" };
      }
      parts.length = 0;
      length = 0;
      return process.stdout.write(JSON.stringify(result) + "\n");
    }
    for await (const chunk of process.stdin) {
      let start = 0;
      while (start < chunk.length) {
        const end = chunk.indexOf(10, start);
        const segment = chunk.subarray(start, end < 0 ? chunk.length : end);
        length += segment.length;
        if (length <= MAX_LINE) parts.push(segment);
        if (end < 0) break;
        if (!emit())
          await new Promise((resolve) => process.stdout.once("drain", resolve));
        start = end + 1;
      }
    }
    if (length) emit();
  }
})();
