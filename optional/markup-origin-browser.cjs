"use strict";
// Match a stamped copy, an unchanged copy, and fresh isolated Woo reads.
// No probe or fixture price is passed to the public price reader.
const assert = require("node:assert/strict");
const { experiment } = require("./markup-wire-browser.cjs");
const { send } = require("./markup-wire-http.cjs");
const { presets } = require("./markup-live-browser.cjs");

const methods = ["full", "tag", "fresh", "copy", "direct", "source"];
const plans = {
  stable: "H".repeat(24) + "P",
  noise: "H".repeat(24) + "P",
  postage: "H".repeat(24) + "L",
  early: "H".repeat(24) + "L",
  restamp: "HHL",
  just: "HHP",
  brief: "HLH",
  missing: "HHL",
  split: "HHL",
  proxy: "HHL",
  never: "HHH",
  revoke: "HHL",
  expiry: "HHL",
  unsafe: "HHL",
};
const last = (name, step) => step === plans[name].length - 1;
const productCode = (name, step, preset) =>
  name === "split" && last(name, step) ? "H" : preset;
function replica(name, step, listing, stamped) {
  let { unit, shipping } = listing;
  if (
    last(name, step) &&
    ["postage", "restamp", "just", "split", "proxy"].includes(name)
  )
    [unit, shipping] = presets.H;
  if (name === "early" && step === 1) [unit, shipping] = presets.L;
  const result = { sku: "LEAD-B", unit, shipping };
  if (stamped)
    result.asOf = name === "just" && last(name, step) ? 61 : step * 60;
  return JSON.stringify(result);
}
function reader({ ask, handle, out, body, listing, name, step }) {
  // One fresh PHP process for each uncached origin read. Do not multiplex
  // commands on the same stdin/stdout pipe or reuse one method's result.
  let serial = Promise.resolve();
  function quote(id) {
    serial = serial.then(async () => {
      const start = handle.elapsed();
      const { sku, unit, shipping } = await ask({ op: "quote" });
      const finish = handle.elapsed();
      out.queries[id] = { start, finish, sku, unit, shipping };
      return JSON.stringify({ sku, unit, shipping });
    });
    return serial;
  }
  return async function serve({ req, res, route, sentBytes }) {
    assert(!out.revoked);
    const at = handle.elapsed();
    const match = /^watch\/([a-f])\/([^/]+)$/.exec(route);
    assert(match && Number.isSafeInteger(sentBytes) && sentBytes > 0);
    const id = methods[match[1].charCodeAt(0) - 97],
      leaf = match[2];
    const product = leaf === "product";
    assert(product || leaf === out.link);
    const history = (out.requests[id] ??= []);
    assert(
      history.length === 0 ||
        (history.length === 1 && history[0].kind === "notice" && product),
    );
    out.requested[id] ??= at;
    let status = 200,
      content = body;
    if (!product) {
      assert(step > 0 && !["full", "tag"].includes(id));
      if (name === "missing" && last(name, step)) {
        status = 404;
        content = "missing";
      } else if (
        ["direct", "source"].includes(id) &&
        !(name === "proxy" && last(name, step))
      )
        content = await quote(id);
      else content = replica(name, step, listing, id === "fresh");
    }
    const kind = product ? "product" : "notice";
    const tagged = product ? id === "tag" : id === "copy" || id === "source";
    const result = send({ req, res }, status, kind, content, tagged);
    history.push({ kind, sentBytes, ...result });
  };
}
const study = {
  methods,
  plans,
  productCode,
  reader,
  planPath: "research/markup-origin-plan.ko.md",
};
if (require.main === module) {
  assert.equal(process.argv.length, 3);
  experiment(process.argv[2], study)
    .then((data) => {
      const reads = data.cases
        .flatMap((c) => c.phases)
        .reduce((n, p) => n + Object.keys(p.queries).length, 0);
      assert.equal(data.quoteCount, reads);
      console.log(JSON.stringify(data));
    })
    .catch((error) => {
      console.error(error);
      process.exitCode = 1;
    });
}
module.exports = { study, replica };
