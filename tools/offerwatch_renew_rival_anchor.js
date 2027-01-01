/* Requires a fresh per-store response and a bound on offset movement since publication. */
"use strict";
const RivalClock = (() => {
  const ok = (x) => {
    if (!x) throw new TypeError("Unconfirmed time interval");
  };
  const time = (v) => Number.isSafeInteger(v) && v > 0 && v <= 1e15;
  function trim(periods, startCorrection, endCorrection) {
    ok(
      Array.isArray(periods) &&
        periods.length <= 512 &&
        Number.isSafeInteger(startCorrection) &&
        Number.isSafeInteger(endCorrection) &&
        startCorrection >= endCorrection,
    );
    let previous = 0;
    const adjusted = [];
    for (const r of periods) {
      ok(Array.isArray(r) && r.length === 3);
      const [a, b, y] = r;
      ok(time(a) && time(b) && a >= previous && b > a && time(y) && y <= 1e9);
      previous = b;
      const l = a + startCorrection,
        u = b + endCorrection;
      ok(time(l) && time(u));
      if (l < u) adjusted.push([l, u, y]);
    }
    return adjusted;
  }
  function reconcile(periods, reply, movement) {
    const { opened, closed, serverMs } = reply;
    ok(
      time(opened) &&
        time(closed) &&
        time(serverMs) &&
        closed >= opened &&
        closed - opened <= 60000 &&
        Number.isSafeInteger(movement) &&
        movement >= 0 &&
        movement <= 60000,
    );
    // Only under the stated +/-250ms initial bound, with 1ms for timestamp precision.
    const lower = Math.max(-250, opened - serverMs - movement - 1);
    const upper = Math.min(250, closed - serverMs + movement + 1);
    ok(upper >= lower);
    return trim(periods, upper, lower);
  }
  function adjust(method, items, quotes, received) {
    ok(
      ["raw", "guard", "stamp", "drift"].includes(method) &&
        items.length === quotes.length,
    );
    return items.map((p, j) => {
      const q = quotes[j];
      ok(
        p.shop === q.shop &&
          p.stamp === q.rev &&
          q.closed <= received &&
          time(received),
      );
      return {
        ...p,
        periods:
          method === "raw"
            ? p.periods
            : method === "guard"
              ? trim(p.periods, 250, -250)
              : reconcile(p.periods, q, method === "stamp" ? 0 : 50),
      };
    });
  }
  return { trim, reconcile, adjust };
})();
if (typeof module === "object" && module.exports) module.exports = RivalClock;
