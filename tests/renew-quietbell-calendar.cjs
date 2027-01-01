"use strict";
// Replay the exact same clock reading and expiration through both parsers.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const {
  calendar,
} = require("../tools/offerwatch_renew_quietbell_deadline.cjs");
let equal = 0;
const periods = [];
let boundary = 0;
for (const order of ["first", "repeat"]) {
  const study = JSON.parse(
    readFileSync(
      join(
        __dirname,
        "../results/measured/catch-renew-quietbell-expiry-" + order + ".json",
      ),
      "utf8",
    ),
  );
  for (const trial of study.trace.runs) {
    const [mode, , , kind] = trial.arm;
    if (kind !== "html" && kind !== "json") continue;
    for (const rec of trial.reviews) {
      if (!rec.policy) continue;
      const idx = Math.floor((rec.entry - 1) / 33);
      const c = trial.cases[idx];
      const [entry, end] = [
        [3, 29],
        [7, 27],
        [5, 31],
        [5, 27],
        [8, 14],
        [4, 30],
      ][idx];
      assert.equal(rec.entry, 33 * idx + entry + 1);
      const deadline = c.wall + end * 40;
      const rows = ["OW-A", "OW-B"].map((s) => [s, rec.entry, deadline]);
      const html =
        "<table>" +
        rows
          .map(
            ([s, n, d]) =>
              "<tr><td>" + s + "</td><td>" + n + "</td><td>" + d + "</td></tr>",
          )
          .join("") +
        "</table>";
      const json = JSON.stringify(rows);
      assert.equal(kind === "html" ? html : json, c.body);
      const [a, b] = [calendar(html, "html"), calendar(json, "json")];
      const [now, limit, ttl] = rec.policy;
      const sku = rec.id === 4 ? "OW-B" : "OW-A";
      assert.equal(a.duration(sku, rec.entry, limit, now), ttl);
      assert.equal(b.duration(sku, rec.entry, limit, now), ttl);
      equal++;
      for (let offset = -20; offset <= 20; offset++) {
        assert.equal(
          a.duration(sku, rec.entry, limit, now + offset),
          b.duration(sku, rec.entry, limit, now + offset),
        );
        boundary++;
      }
      if (mode === "periodic" && idx === 1)
        periods.push([order, kind, deadline - now, ttl]);
    }
  }
}
assert.equal(equal, 128);
assert.equal(periods.filter((row) => !row.at(-1)).length, 3);
assert.deepEqual(
  periods.filter((row) => !row.at(-1)).map((row) => row[2]),
  [656, 656, 656],
);
console.log(JSON.stringify({ equal, boundary, periods }));
