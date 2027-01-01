"use strict";
// Records the public wire formats only. No network, raw prices on disk or customers.
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  { gzipSync, gunzipSync } = require("node:zlib");
const A = require("../tools/aisle.js"),
  C = require("../tools/carry.js");
const { rows, parts, month } = JSON.parse(fs.readFileSync(0));
const scope = { store: "market", country: "MY", currency: "MYR", edition: "one" };
const output = { limit: C.limit, days: [] };
const history = [];
function size(text) {
  const packed = gzipSync(text, { level: 6 });
  assert.equal(gunzipSync(packed).toString(), text);
  return packed.length;
}
for (const [i, prices] of rows.entries()) {
  const step = Date.parse(month + "-15T00:00:00Z") / 1000 + 86400 * i;
  const text = A.create({
    scope,
    step,
    observedAt: step,
    validUntil: step + 86400,
    parts,
    prices,
    approved: true,
  });
  history.push(text);
  const today = new Map(prices);
  const lines = text
    .trimEnd()
    .split("\n")
    .map((line) => line.trimEnd());
  assert.equal(lines.length, parts);
  const day = { raw: text.length, gzip: size(text), blocks: lines.map(size), issued: {} };
  if (i === 0) {
    day.capacity = lines.map((line) => JSON.stringify(["carry-1", "group", JSON.parse(line)]).length);
    const rule = C.fit(text).rows.find((r) => r.parts === parts);
    assert.equal(rule.peak, Math.max(...day.capacity));
    assert.equal(rule.over, day.capacity.filter((n) => n > C.limit).length);
    assert.equal(rule.smallest, Math.min(...lines.map((line) => JSON.parse(line).at(-1).length)));
    assert.equal(rule.fits, rule.smallest >= 5 && rule.over === 0);
  }
  if (i > 0)
    for (const kind of ["group", "below", "once", "refresh"]) {
      const offers = C.issue(history, { approved: true, kind });
      assert.equal(offers.step, step);
      day.issued[kind] = offers.packets.map(({ index, text, kind: actual }) => {
        const record = C.read(text, { scope, parts, index });
        assert.equal(record.kind, actual);
        for (const [id, amount] of record.prices) assert.equal(today.get(id), amount);
        return [index, actual, text.length, size(text), record.prices.map(([id]) => id)];
      });
    }
  output.days.push(day);
}
process.stdout.write(JSON.stringify(output));
