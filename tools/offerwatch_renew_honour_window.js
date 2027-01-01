"use strict";
// Ephemeral display for one trusted origin. No automatic redisplay on recovery.
const HonourWindow = (() => {
  function create({ now, key, period, uncertainty }) {
    if (
      typeof now !== "function" ||
      !Number.isSafeInteger(key) ||
      key <= 0 ||
      ![125, 200].includes(period) ||
      !Number.isSafeInteger(uncertainty) ||
      uncertainty < 0 ||
      uncertainty >= period
    )
      throw Error("hold");
    let previous = 0,
      last = 0,
      until = 0,
      closed = false;
    function stop() {
      closed = true;
      return false;
    }
    function clock() {
      const t = now();
      if (
        !Number.isSafeInteger(t) ||
        t < key - uncertainty ||
        t < previous ||
        (until && t + uncertainty >= until)
      )
        return stop();
      previous = t;
      return t;
    }
    function update(message) {
      try {
        const t = clock();
        if (!t || closed || !Array.isArray(message) || message.length !== 3)
          return stop();
        const [scope, sent, event] = message;
        if (
          scope !== key ||
          !Number.isSafeInteger(sent) ||
          sent < key ||
          sent <= last ||
          sent > t + uncertainty ||
          event !== "ok"
        )
          return stop();
        last = sent;
        until = sent + period;
        if (!Number.isSafeInteger(until) || t + uncertainty >= until)
          return stop();
        return true;
      } catch {
        return stop();
      }
    }
    function visible() {
      try {
        return !closed && !!clock() && until > 0;
      } catch {
        return stop();
      }
    }
    return { stop, update, visible };
  }
  return { create };
})();
if (typeof module !== "undefined") module.exports = HonourWindow;
