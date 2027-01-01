"use strict";
// Three loopback experiments using a fictitious guest invoice.
const assert = require("node:assert/strict");
const { setTimeout: wait } = require("node:timers/promises");
const stream = require("./offerwatch_renew_dropwave_stream.cjs");
const codec = require("./offerwatch_renew_dropwave_codec.cjs");
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--localhost"]);
  let amount = 120000;
  async function shop(op, value) {
    const start = Date.now();
    if (op === "save") amount = value;
    else {
      assert.equal(op, "quote");
      await wait(9);
    }
    const end = Date.now();
    return {
      amount,
      start,
      begin: start,
      end,
      returned: end,
      ...(op === "save" ? { html: codec.price(amount) } : {}),
    };
  }
  for (const [k, mode] of ["keep1000", "attach", "wave"].entries()) {
    const r = await stream.round(
      { shop: 1, case: 2, price: 95000, duration: 500, mode, rev: k + 1 },
      shop,
    );
    console.log(
      JSON.stringify({
        mode,
        connections: r.connections,
        cartCalls: r.quotes.length,
        followups: r.charges.length,
        delivered: r.readers.filter((x) => x.status === "ok").length,
        bytes: r.readers.reduce((n, x) => n + x.tx + x.rx, 0),
      }),
    );
  }
}
main().catch((e) => {
  console.error(e.message);
  process.exit(1);
});
