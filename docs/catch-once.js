// Optional live-document rule for one alert per threshold entry.
// Bind once per private watch. Do not reuse a slot for another watch.
(() => {
  "use strict";
  const common = typeof module !== "undefined" && module.exports;
  const host = common ? require("./catch-mount.js") : window.OfferMount;
  const gate = common ? require("./catch-surface.js") : window.OfferSurface;
  const registry = new WeakMap();

  function bind(slot, watch) {
    const result = host.bind(slot, watch);
    if (result === "bound")
      registry.set(slot, {
        watch: { ...watch },
        seen: 0,
        over: 0,
        total: null,
      });
    return result;
  }

  function create(options) {
    const { slot, clock = Date.now } = options;
    const mark = registry.get(slot);
    if (!mark || mark.live) throw new Error("unavailable");
    const owner = host.create(options);
    let closed = false;
    mark.live = true;
    function terminal(result) {
      if (result === "withdrawn" || result === "expired") {
        for (const key of Object.keys(mark)) delete mark[key];
        mark.terminal = result;
        mark.live = true;
      }
      return result;
    }
    function present(request) {
      if (closed) return "closed";
      if (mark.terminal) return mark.terminal;
      try {
        const now = clock();
        const check = gate.check(request, mark.watch, now);
        if (check === "withdrawn" || check === "expired") {
          return terminal(owner.present(request));
        }
        if (check === "changed" || check === "invalid") {
          owner.dismiss();
          return check;
        }
        if (request.observed < mark.seen) return "duplicate";
        if (request.observed * 1000 > now) return "invalid";
        mark.seen = request.observed;
        if (check === "ready" && request.ticket.over_at <= mark.over) {
          // A later price must not leave an obsolete amount on screen.
          if (mark.total !== request.ticket.total) owner.dismiss();
          return "duplicate";
        }
        const result = owner.present(request);
        if (result === "shown") {
          mark.over = request.ticket.over_at;
          mark.total = request.ticket.total;
        } else if (check !== "ready") owner.dismiss();
        return terminal(result);
      } catch {
        owner.dismiss();
        return "hold";
      }
    }
    function withdraw() {
      if (closed) return "closed";
      return terminal(owner.withdraw());
    }
    function close() {
      if (!closed) {
        closed = true;
        mark.live = false;
        owner.close();
      }
      return "closed";
    }
    return Object.freeze({ present, dismiss: owner.dismiss, withdraw, close });
  }
  const api = Object.freeze({ bind, create });
  if (common) module.exports = api;
  else window.CatchOnce = api;
})();
