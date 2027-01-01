/* Only trusted, current state may postpone the next check. Slow reads have a separate timeout. */
(function (root) {
  "use strict";
  const api =
    typeof module === "object" && module.exports
      ? module.exports.create
        ? module.exports
        : require("./offerwatch_renew_firstrecall.js")
      : root.OfferWatchRecall;
  function recheck(binding, open, read, delay = 260, timeout = 1500) {
    const guard = api.create(binding);
    const now = binding.clock || Date.now,
      fresh = binding.fresh ?? 500;
    if (
      !Number.isSafeInteger(delay) ||
      delay < 20 ||
      delay >= fresh ||
      !Number.isSafeInteger(timeout) ||
      timeout < delay ||
      timeout > 60000 ||
      typeof read !== "function"
    )
      throw Error("Invalid check interval or timeout");
    const stream = open();
    let timer,
      request = null,
      last = 0,
      closed = false,
      deadline;
    function stopRead() {
      clearTimeout(deadline);
      const old = request;
      request = null;
      old?.abort();
    }
    const out = {
      onmessage: null,
      onerror: null,
      close() {
        if (closed) return;
        closed = true;
        clearTimeout(timer);
        stopRead();
        stream.close();
      },
    };
    function arm(ms) {
      if (closed || request) return;
      clearTimeout(timer);
      timer = setTimeout(probe, ms);
    }
    function accept(text, pushed) {
      if (closed) return false;
      let packet;
      try {
        packet = api.read(text);
      } catch {
        return false;
      }
      const [ticket, start, end, at, s] = packet;
      if (
        ticket !== binding.ticket ||
        start !== binding.start ||
        end !== binding.end ||
        at < start ||
        at > now()
      )
        return false;
      if (s === "unknown") {
        if (at > last) {
          last = at;
          out.onmessage?.({ data: text });
        }
        return false;
      }
      if (s === "taken" && (at <= last || at + fresh <= now() || end <= now()))
        return false;
      const state = guard.receive(text).state;
      if (state !== s) return false;
      last = Math.max(at, last);
      if (pushed) stopRead();
      if (s === "taken" && pushed) arm(Math.max(1, at + delay - now()));
      out.onmessage?.({ data: text });
      return true;
    }
    async function probe() {
      if (closed || request) return;
      clearTimeout(timer);
      const controller = new AbortController(),
        started = now();
      request = controller;
      deadline = setTimeout(() => {
        if (request === controller) {
          stopRead();
          arm(delay);
        }
      }, timeout);
      try {
        const result = await read(controller.signal);
        if (request === controller && !closed) accept(result, false);
      } catch {
        // The owner hides stale evidence even while the network is unavailable.
      } finally {
        if (request === controller) {
          clearTimeout(deadline);
          request = null;
          arm(Math.max(10, delay - (now() - started)));
        }
      }
    }
    stream.onmessage = (e) => accept(e.data, true);
    stream.onerror = (e) => {
      if (closed) return;
      out.onerror?.(e);
      if (!request) probe();
    };
    arm(delay);
    return out;
  }
  if (typeof module === "object" && module.exports)
    module.exports = module.exports.create
      ? { ...api, recheckOfferWatch: recheck }
      : recheck;
  else root.recheckOfferWatch = recheck;
})(globalThis);
