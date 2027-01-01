"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path");
const results = require("../results/mixed-lists.json");
const output = path.resolve(__dirname, "../research/mixed-cost.ko.html");
const data = {};
for (const limit of [99999, 100000, 101000]) {
  const fields = ["first", "hits", "requests", "shared", "checks"];
  data[limit] = {};
  for (const k of [
    "currentHtml10",
    "pricedHtml10",
    "predictedHtml4",
    "projected4",
    "once4",
    "tooLow4",
    "tooHigh4",
  ]) {
    const row = results[limit][k];
    data[limit][k] = Object.fromEntries(fields.map((f) => [f, row[f]]));
    assert(Object.values(data[limit][k]).every((n) => Number.isSafeInteger(n) && n >= 0));
  }
}
const page = fs
  .readFileSync(path.join(__dirname, "mixed_cost.html"), "utf8")
  .replace("@DATA@", JSON.stringify(data));
if (process.argv[2] === "--record") fs.writeFileSync(output, page);
else assert.equal(fs.readFileSync(output, "utf8"), page);
console.log("OfferWatch cost comparison", Buffer.byteLength(page));
