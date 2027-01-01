"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const clock = require("../tools/catch-clock.js");
const { createHash } = require("node:crypto");
function segments(shop, size) {
  const ids = shop[0][1]
    .map((r) => [
      createHash("sha256")
        .update("OfferClock-v1/" + r[0])
        .digest("hex"),
      r[0],
    ])
    .sort();
  const owners = new Map(ids.map(([, sku], i) => [sku, Math.floor(i / size)]));
  const groups = Array.from({ length: Math.ceil(ids.length / size) }, () => []);
  for (const [day, rows] of shop) {
    for (const g of groups) g.push([day, []]);
    for (const row of rows) groups[owners.get(row[0])].at(-1)[1].push(row);
  }
  return groups;
}
function sum(dest, src) {
  for (const [k, t] of Object.entries(src)) {
    if (typeof t === "number") dest[k] = (dest[k] || 0) + t;
    else sum((dest[k] ??= {}), t);
  }
}
const arms = {
  one: [1],
  five: [5],
  twenty: [20],
  all: [500000],
  lower: [5, { lower: true }],
  reverse: [5, { reverse: true }],
  inclusive: [5, { inclusive: true }],
};
function load(root, name) {
  const out = {};
  for (const n of [0, 1]) {
    const { shops, days, counts } = JSON.parse(
      fs.readFileSync(path.join(root, name + "-" + n + ".json"), "utf8"),
    );
    out[n] = { days, counts, stores: shops.length, arms: {} };
    const combos = { ...arms };
    if (!n)
      for (const size of [5, 20, 50, 100])
        for (const cap of [1, 5]) combos[size + "x" + cap] = [cap, {}, size];
    for (const [k, [limit, flags, size]] of Object.entries(combos)) {
      if (n !== Number(!!flags?.inclusive)) continue;
      const acc = {};
      for (const branch of shops)
        for (const shop of size ? segments(branch, size) : [branch]) {
          const result = clock.evaluate(shop, limit, flags);
          if (k === "five")
            assert.deepEqual(
              clock.evaluate(shop, limit, { formats: true }),
              result,
            );
          const gap = Math.sign(
            result.details.end.hits - result.details.start.hits,
          );
          sum(acc, {
            ...result,
            win: +(gap > 0),
            loss: +(gap < 0),
            tie: +(gap === 0),
          });
        }
      assert.equal(acc.registered, counts.watch);
      out[n].arms[k] = acc;
    }
  }
  return out;
}
if (require.main === module) {
  const [, , root, name] = process.argv;
  assert.match(name, /^[a-z_]+$/);
  process.stdout.write(JSON.stringify(load(root, name)));
}
module.exports = { sum, load, segments };
