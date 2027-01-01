"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs");
const { measure, per1000 } = require("../tools/frontier_routes.cjs");
const live = require("./frontier_live.cjs");
const file = __dirname + "/../results/frontier-wire.json";
const widths = [5, 10, 20, 50, 100, 250, 500],
  joins = [0, 3, 5];
function cloneHistory(source, order) {
  assert(["mixed", "cluster"].includes(order));
  return source.slice(0, 11).map(({ step, observedAt, deadline: validUntil, terms, rows: items }) => {
    assert.equal(items.length, 5);
    const rows = Array.from({ length: 500 }, (_, i) => {
      const { price, stock } = items[order === "mixed" ? i % 5 : Math.floor(i / 100)];
      const id = "P" + String(i).padStart(3, "0");
      const fee = Number(price) < terms.minimum ? terms.fee : 0;
      return stock ? [id, price, String(Number(price) + fee)] : [id, null, null];
    });
    return { step, observedAt, validUntil, rows };
  });
}

function report() {
  const scenes = live.load(0).scenes;
  return {
    widths,
    per1000,
    joins,
    results: ["mixed", "cluster"].flatMap((order) =>
      [1, 2].map((depth) =>
        measure(
          ["A", "B"].map((store) => ({
            scope: { store, country: "KR", currency: "KRW", edition: "winter" },
            history: cloneHistory(scenes[store], order),
          })),
          order,
          depth,
          widths,
          joins,
        ),
      ),
    ),
  };
}
if (require.main === module) {
  const data = report();
  const raw = JSON.stringify(data, null, 2) + "\n";
  if (process.argv[2] === "--record") fs.writeFileSync(file, raw, { flag: "wx" });
  else assert.equal(fs.readFileSync(file, "utf8"), raw);
  for (const t of data.results) {
    console.log(t.order, t.depth, t.candidates, t.bestUploadWidth);
    console.table(
      data.per1000.map((d, i) => {
        const best = (k) => t.totals.reduce((a, b) => (a[k][i] <= b[k][i] ? a : b));
        return Object.fromEntries(
          ["full", "cached", "direct", "relay"].map((k) => [
            k,
            best(k).width + " / " + (best(k)[k][i] / 1e9).toFixed(4),
          ]),
        );
      }),
    );
  }
}
module.exports = { report, cloneHistory };
