/* Private EventSource adapter for OfferWatchRecall.listen. Only the host supplies both transports. */
(function (root) {
  "use strict";
  function withRecheck(open, read, delay = 260) {
    if (
      !Number.isInteger(delay) ||
      delay < 20 ||
      delay > 60000 ||
      typeof read !== "function"
    )
      throw Error("Invalid retry");
    const stream = open();
    let timer,
      active = null,
      closed = false;
    const port = {
      onmessage: null,
      onerror: null,
      close() {
        closed = true;
        clearTimeout(timer);
        stream.close();
        active?.abort();
      },
    };
    function arm() {
      if (!closed) {
        clearTimeout(timer);
        timer = setTimeout(check, delay);
      }
    }
    async function check() {
      if (closed) return;
      active?.abort();
      const request = new AbortController();
      active = request;
      arm();
      try {
        const raw = await read(request.signal);
        if (!closed && !request.signal.aborted && typeof raw === "string")
          port.onmessage?.({ data: raw });
      } catch {
        // A failed recheck never extends the existing ticket.
      } finally {
        if (active === request) active = null;
      }
    }
    stream.onmessage = (e) => {
      if (closed) return;
      active?.abort();
      arm();
      port.onmessage?.(e);
    };
    stream.onerror = (e) => {
      if (closed) return;
      port.onerror?.(e);
      if (!active) check();
    };
    arm();
    return port;
  }
  if (typeof module === "object" && module.exports)
    module.exports = withRecheck;
  else root.withOfferWatchRecheck = withRecheck;
})(globalThis);
