// SPDX-License-Identifier: Apache-2.0
const {
  evaluate,
  example,
  makeHint,
  makeQuote,
} = require("@sungeuns/offerwatch");

// Shop. Send the hint and serve the quote separately.
const hint = makeHint({
  merchant: "demo",
  sku: "Q",
  version: 2,
  eventId: "evt_01",
  timestamp: "2030-01-01T00:00:00Z",
});
const quote = makeQuote({
  merchant: "demo",
  sku: "Q",
  version: 2,
  total: 700000,
  stock: true,
  valid_until: 1893458700,
});

// Agent. Only the demo uses a simulated clock and grant.
const { watch, now } = example();
const result = evaluate({ hint, quote, watch, now });
console.log(result.decision, result.reason);
