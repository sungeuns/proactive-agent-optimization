// Offline opt-in policy. Use trusted local state and recheck the cart and
// permission before acting on any review. This module never sends a notice.
(() => {
  "use strict";

  const common = typeof module !== "undefined" && module.exports;
  const reader = common ? require("./catch-reader.js") : window.CatchReader;
  const MAX_LINE = 16 * 1024 * 1024;
  const LIFETIME = 10_800;

  function step(old, watch, event, packet) {
    // The base reader authenticates the handle against the actual event and
    // validates overlaps, transitions, expiry and the watch before this point.
    const result = reader.step(old, watch, event, packet);
    const { state, reply } = result;
    if (
      reply.status !== "stored" ||
      !old?.pending ||
      state.pending ||
      state.at <= old.at ||
      state.now - old.pending.over_at > LIFETIME
    )
      return result;

    // A timestamp in the packet alone is insufficient. The right-aligned
    // prices must cover the last observation and every later observation.
    const offset = state.times.length - state.prices.length;
    const start = state.times.indexOf(old.at) - offset;
    if (start < 0) return result;
    for (let i = start; i < state.prices.length; i++)
      if (state.prices[i] > watch.cap) return result;

    // Carry the original age limit forward, even after the original high
    // leaves the history. Only the latest price can be reviewed.
    state.pending = {
      status: "review",
      over_at: old.pending.over_at,
      observed: state.at,
      total: state.prices.at(-1),
    };
    return result;
  }

  function inspect(call) {
    try {
      if (
        !call ||
        typeof call !== "object" ||
        Array.isArray(call) ||
        !Object.hasOwn(call, "watch") ||
        !Object.hasOwn(call, "events") ||
        Object.keys(call).length !== 2 ||
        !Array.isArray(call.events) ||
        !call.events.length ||
        call.events.length > 128
      )
        return { status: "reject" };
      const text = JSON.stringify(call);
      if (
        text.length > MAX_LINE ||
        (text.length * 3 > MAX_LINE &&
          new TextEncoder().encode(text).length > MAX_LINE)
      )
        return { status: "reject" };
      let state = null;
      const results = [];
      for (const event of call.events) {
        const next = step(state, call.watch, event);
        state = next.state;
        results.push(next.reply);
      }
      return { status: "ok", results };
    } catch {
      return { status: "reject" };
    }
  }

  const api = Object.freeze({ step, inspect });
  if (typeof window !== "undefined") window.CatchCarry = api;
  if (common) {
    module.exports = api;
    if (require.main === module) run();
  }

  // Drain an oversized line through LF so the next case starts cleanly.
  async function* frames(input) {
    let parts = [],
      length = 0;
    for await (const chunk of input) {
      let start = 0;
      while (start < chunk.length) {
        const lf = chunk.indexOf(10, start);
        const part = chunk.subarray(start, lf < 0 ? undefined : lf);
        length += part.length;
        if (length <= MAX_LINE) parts.push(part);
        if (lf < 0) break;
        yield length <= MAX_LINE ? Buffer.concat(parts, length) : null;
        parts = [];
        length = 0;
        start = lf + 1;
      }
    }
    if (length) yield length <= MAX_LINE ? Buffer.concat(parts, length) : null;
  }

  async function run() {
    const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
    for await (const line of frames(process.stdin)) {
      let reply;
      try {
        reply = line
          ? inspect(JSON.parse(decoder.decode(line)))
          : { status: "reject" };
      } catch {
        reply = { status: "reject" };
      }
      if (!process.stdout.write(JSON.stringify(reply) + "\n"))
        await new Promise((resolve) => process.stdout.once("drain", resolve));
    }
  }
})();
