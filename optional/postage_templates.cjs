"use strict";
// The original public example catalogs are optional. Persist only counts.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { build } = require("../tools/postage.js");
const sample = require("../results/twin-sample.json").files;
const out = path.resolve(__dirname, "../results/postage-templates.json");
const options = { country: "US", fee: "3.00", threshold: "50.00", confirmed: true };
function gather() {
  return Object.fromEntries(
    Object.entries(sample).map(([file, source]) => {
      assert.match(file, /^[a-z_-]+\.csv$/);
      const raw = fs.readFileSync(path.resolve(__dirname, "../artifacts/shop-export", file));
      assert.equal(createHash("sha256").update(raw).digest("hex"), source.sha256);
      const { text, ...counts } = build(
        new TextDecoder("utf-8", { fatal: true }).decode(raw),
        "USD",
        options,
      );
      assert.equal(text ? text.trimEnd().split("\n").length - 1 : 0, counts.included);
      return [file, counts];
    }),
  );
}
function check(data) {
  assert.deepEqual(Object.keys(data), Object.keys(sample));
  const totals = {};
  for (const [name, row] of Object.entries(data)) {
    const { total, included, free, excluded, reasons } = row;
    assert.equal(total, sample[name].observed.options);
    assert.equal(included + excluded, total);
    assert.ok(included <= sample[name].self.counts.same && free <= included);
    assert.equal(
      Object.values(reasons).reduce((a, b) => a + b, 0),
      excluded,
    );
    for (const [k, n] of Object.entries({ total, included, free, excluded, ...reasons })) {
      assert.ok(Number.isSafeInteger(n) && n >= 0);
      totals[k] = (totals[k] || 0) + n;
    }
  }
  return totals;
}
if (require.main === module) {
  const mode = process.argv[2] ?? "--check";
  assert.ok(["--record", "--check", "--replay"].includes(mode));
  const data = mode === "--check" ? JSON.parse(fs.readFileSync(out)) : gather();
  const totals = check(data);
  if (mode === "--record") fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
  else assert.deepEqual(data, JSON.parse(fs.readFileSync(out)));
  console.log(totals);
}
