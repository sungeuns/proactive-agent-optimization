"use strict";
const { token, scope, requireValue } = require("./state.cjs");

// Only the event name and public object identifier cross the MCP subscription.
function binding(env) {
  if (env.OW_SOURCE === "resource") {
    const subject = token(env.OW_SUBJECT);
    return {
      resource: true,
      subject,
      event: "resource.changed",
      tool: "get_state",
      args: { subject },
    };
  }
  requireValue(["woocommerce", "shopify"].includes(env.OW_SOURCE));
  const { sku } = scope(env);
  return {
    resource: false,
    event: "offer.changed",
    tool: "get_offer",
    args: { sku },
  };
}
module.exports = { binding };
