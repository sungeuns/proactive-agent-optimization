"use strict";
// Local model: one approved series, fixed observation times, one continuous gap.
// No recipient, private budget, observed outage or advance prices as inputs.
(() => {
  const integer = (x) => Number.isSafeInteger(x) && !Object.is(x, -0) && x >= 0;
  const amount = (x) => integer(x) && x < 1e12;
  function requireValid(ok) {
    if (!ok) throw Error("시간 순서와 금액, 허용할 연속 공백을 확인하세요.");
  }

  function stream(length) {
    requireValid(integer(length) && length <= 64);
    const low = [];
    let next = 0;
    return (tick, value) => {
      requireValid(
        integer(tick) && tick === next && tick < 100000 && (value === null || amount(value)),
      );
      next++;
      // A missing observation still advances the clock of an outage.
      if (value === null) return false;
      let first = tick,
        last = -1,
        at = 0;
      while (at < low.length && low[at][0] <= value) {
        first = Math.min(first, low[at][1]);
        last = Math.max(last, low[at][1]);
        at++;
      }
      // If a qualifying prior record was evicted, at least length+1
      // distinct qualifying ticks remain. No allowed gap can cover them.
      const send = last < 0 || last - first < length;
      low.splice(at, 0, [value, tick]);
      if (low.length > length + 1) low.pop();
      return send;
    };
  }
  function schedule(totals, length) {
    requireValid(Array.isArray(totals) && totals.length <= 100000);
    const push = stream(length),
      sent = [];
    for (let i = 0; i < totals.length; i++) if (push(i, totals[i])) sent.push(i);
    return sent;
  }
  const api = Object.freeze({ stream, schedule });
  if (typeof module === "undefined" || !module.exports) {
    globalThis.ReboundWindow = api;
    return;
  }
  module.exports = api;
})();
