"use strict";
const ResponseTime = (() => {
  const core =
    typeof module === "undefined"
      ? Dispatch
      : require("./offerwatch_renew_dispatch.js");
  function forecast(history) {
    if (
      !Array.isArray(history) ||
      history.length > 3 ||
      history.some((x) => !Number.isSafeInteger(x) || x < 0 || x > 3600000)
    )
      throw Error("latency");
    return history.length
      ? [...history].sort((a, b) => a - b)[Math.floor(history.length / 2)]
      : 0;
  }
  function choose(state, board, now, local, history) {
    const guard = forecast(history);
    const first = core.choose(state, board, now, local);
    if (!guard || !first.ticket) return first;
    const options = board.items.filter(
      (x) => x.due !== null && x.due > now + 1400 + guard,
    );
    const preferred = core.choose(
      state,
      { ...board, items: options },
      now,
      local,
    );
    return preferred.ticket ? preferred : first;
  }
  return { forecast, choose };
})();
if (typeof module !== "undefined") module.exports = ResponseTime;
