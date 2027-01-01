// Offline exercise. No subscriptions or I/O. Only the existing public record
// is passed to the device. Each strategy gets at most one additional read.
(() => {
  "use strict";
  const common = typeof module !== "undefined" && module.exports;
  const follow = common ? require("./catch-follow.js") : window.CatchFollow;

  function need(test) {
    if (!test) throw new TypeError("Invalid ring input");
  }
  function prepare(csv) {
    const raw = follow.exportCSV("Store", 100, csv);
    const stops = [];
    let end = 0;
    while (end < raw.length) {
      end = raw.indexOf("\n", end) + 1;
      need(end > 0);
      stops.push(end);
    }
    return { raw, stops };
  }
  function compare(prepared, settings) {
    const { raw, stops } = prepared;
    const { sku, cap, fixed, miss, delay, withdraw } = settings;
    const count = stops.length;
    need(count >= 4 && count <= 168 && stops[count - 1] === raw.length);
    for (const t of [fixed, miss, withdraw])
      need(Number.isInteger(t) && t >= 0 && t < count);
    need(fixed > 0 && (delay === 0 || delay === 1));
    const at = (i) => 100 + i * 3600;
    const watch = {
      series: "Store",
      sku,
      cap,
      stop: withdraw ? at(withdraw) : at(count),
    };
    const devices = { fixed: {}, fall: {}, cross: {} };
    const amounts = [];
    let cursor = null,
      previous = null,
      last = -1,
      signalBytes = 0;
    function accept(state, i, now) {
      const result = follow.step(state, watch, [
        "sync",
        at(now),
        at(i),
        raw.slice(0, stops[i]),
      ]);
      return result.state;
    }
    // A complete private reread is independent of the indication's delivery.
    // A price rebound or a second, different crossing cancels that request.
    function visit(name, i, high = null) {
      const d = devices[name];
      d.request = i;
      d.high = high;
      if (name === "cross") d.basis = cursor;
    }
    for (let i = 0; i < count; i++) {
      const line = raw.slice(i ? stops[i - 1] : 0, stops[i] - 1);
      const page = JSON.parse(line);
      need(page[3] === at(i) && page[2] === (i ? at(i - 1) : 0));
      for (const [, changes] of page[4]) {
        for (const [id, value] of changes) if (id === sku) previous = value;
      }
      amounts.push(previous);
      if (withdraw && i >= withdraw) continue;
      if (!i) {
        cursor = accept(null, 0, 0);
        last = 0;
        devices.fixed.opening = cursor;
        continue;
      }
      if (fixed === i) visit("fixed", i);
      if (i !== miss) {
        const before = amounts[last];
        // A lost page travels in the next successful batch, oldest first.
        // No fetch is offered until that batch reaches the trusted current end.
        signalBytes += stops[i] - stops[last];
        cursor = accept(cursor, i, i);
        last = i;
        const seen = follow.step(cursor, watch, ["peek", at(i), at(i)]).reply;
        if (
          devices.fall.request === undefined &&
          before !== null &&
          previous !== null &&
          previous < before
        )
          visit("fall", i);
        if (devices.cross.request === undefined && seen.status === "review")
          visit("cross", i, seen.over_at);
      }
      for (const [key, d] of Object.entries(devices)) {
        if (d.request === undefined || i !== d.request + delay) continue;
        const fresh = accept(d.basis || devices.fixed.opening, i, i);
        const reply = follow.step(fresh, watch, ["take", at(i), at(i)]).reply;
        d.checked = i;
        d.bytes = stops[i];
        if (
          reply.status === "review" &&
          (key !== "cross" || reply.over_at === d.high)
        ) {
          d.price = reply.total;
          d.overAt = (reply.over_at - 100) / 3600;
        }
      }
    }
    delete devices.fixed.opening;
    for (const [name, d] of Object.entries(devices)) {
      d.signals = name === "fixed" ? 0 : signalBytes;
      delete d.basis;
      d.bytes = d.bytes || 0;
      d.result =
        d.price !== undefined
          ? "review"
          : d.checked !== undefined
            ? "empty"
            : withdraw
              ? "withdrawn"
              : d.request === undefined
                ? "wait"
                : "late";
    }
    return { amounts, devices, opening: stops[0] };
  }
  const api = Object.freeze({ prepare, compare });
  if (common) module.exports = api;
  else window.CatchRing = api;
})();
