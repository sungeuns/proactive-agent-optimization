/* Exactly two approved alternatives. This selects a quote, never a purchase. */
"use strict";
const OutbidChoice = (() => {
  const api =
    typeof module === "object" && module.exports
      ? require("./offerwatch_renew_outbid.js")
      : Outbid;
  function choose(open, items, fresh) {
    const original = api.choose(open, items, fresh);
    const j = fresh[0] === null ? 1 : 0;
    if (fresh[j] === null || fresh[1 - j] !== null) return original;
    return {
      ...original,
      pick: original.projected[j] < original.goal ? j : 1 - j,
    };
  }
  return { choose };
})();
if (typeof module === "object" && module.exports) module.exports = OutbidChoice;
