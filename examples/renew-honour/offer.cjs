"use strict";
// A repeatable offline example using an approved local merchant adapter.
const path = require("node:path"),
  fs = require("node:fs");
const tools = fs.existsSync(path.join(__dirname, "offerwatch_renew_honour.js"))
  ? __dirname
  : path.join(__dirname, "../../tools");
const { open } = require(path.join(tools, "offerwatch_renew_honour.js"));
function exercise() {
  const scope = { shop: "Lab", zone: "04524", sku: "OA" };
  const item = { ...scope, quantity: 1, revision: 3 };
  const approved = ["C", "OA", 1, 96000, 4000, 1000, 2000, 7000];
  const packet = [
    ["OfferWatch1", "Lab", "04524", 3, 2000, 7000],
    ["P", "OA", 2, 1000, 97000, 4000, 1, 8000],
    ["P", "OA", 3, 2000, 96000, 4000, 1, 7000],
    ["Q", "OA", 201, 100000, 2100],
    approved,
  ];
  const body = JSON.stringify(packet);
  // Approval must come from the preconfigured connector. Do not trust a field
  // copied from untrusted input. The example uses only embedded test data.
  const approval = {
    ...item,
    terms: ["C", "OA", 1, 96000, 4000, 1000, 2000, 7000],
  };
  const results = [];
  for (const [scene, total, status] of [
    ["covered", 100000, 201],
    ["lower", 99500, 201],
    ["fee", 100001, 201],
    ["stock", 0, 400],
  ]) {
    let clock = 2300,
      consent = true;
    const gate = open(body, false, scope, {
      now: () => clock,
      allowed: () => consent,
      publicTerms: true,
      approval,
    });
    const candidate = gate.allowed(1000);
    const receipt = {
      ...item,
      currency: "KRW",
      route: "cap",
      status,
      total,
      checked: 3550,
    };
    clock = 3600;
    const fits = gate.check(receipt);
    consent = false;
    const withdrawn = gate.allowed();
    gate.close();
    results.push({ scene, candidate, fits, withdrawn });
  }
  return { simulation: true, results, notifications: 0, orders: 0 };
}
if (require.main === module) console.log(JSON.stringify(exercise()));
module.exports = { exercise };
