"use strict";
// Recorded lab data only. Fixed catalog and shared public experiment document.
// No network, no customer accounts and no external delivery.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const path = require("node:path");
const { group } = require("../tools/refill.cjs");
const sha = (b) => createHash("sha256").update(b).digest("hex");
const source = fs.readFileSync(path.join(__dirname, "../results/measured/zone-sparse.json"));
assert.equal(sha(source), "30fe7da9ea8120429b1daebc82658d31ad04be02219394df3d890110086e79ea");
const records = JSON.parse(source);
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
function envelope(prices, table) {
  const body = ["experiment", Object.values(scope), 1, 2000, 4000, prices];
  if (table) {
    const { items, normal, special, default: ordinary } = table;
    assert.deepEqual(
      items.map(([s, p]) => [s, p]),
      prices,
    );
    body.push(["63122", normal, special, ordinary, items.filter((r) => r[2]).map((r) => r[0])]);
  }
  return JSON.stringify(body);
}
function project(text, postcode) {
  const [kind, market, step, at, end, prices, table] = JSON.parse(text);
  assert.equal(kind, "experiment");
  const rows = prices.map(([s, p]) => {
    const rate = !table
      ? 0
      : postcode !== table[0]
        ? table[3]
        : table[4].includes(s)
          ? table[2]
          : table[1];
    return [s, p, String(Number(p) + rate)];
  });
  return JSON.stringify(["meter-1", market, 0, step, at, end, 1, rows]);
}
function run(c, old, postcode = "63122") {
  const receipts = postcode === "63122" ? c.quotes : c.other;
  const eligible = receipts
    .filter(([, p, t, f]) => +p <= 9800 && +t <= 10000 && +f <= 301)
    .map((q) => q[0]);
  const versions = { price: null, current: c.snapshot, stale: old.snapshot };
  const output = {};
  for (const [id, table] of Object.entries(versions)) {
    const text = envelope(c.public, table);
    const need = [],
      verified = [];
    for (const [item] of c.public) {
      const grants = [
        {
          item,
          localId: "my-one",
          price: "11000",
          scope,
          approved: true,
          unitLimit: "9800",
          ceiling: "10000",
          maxShipping: "301",
          depth: 1,
          maxChecks: 1,
          registeredAt: 1000,
          registeredStep: 0,
          until: 5000,
          reserve: 50,
          maxAge: 5000,
          format: "meter-1",
        },
      ];
      const device = group(grants);
      const packet = project(text, postcode);
      const tasks = device.observe(packet, 2100);
      assert(tasks.length <= 1);
      const saved = structuredClone(device.checkpoint());
      assert.deepEqual(group(grants, saved).observe(packet, 2200), []);
      if (!tasks.length) continue;
      const [task] = tasks;
      assert.equal(task.item, item);
      need.push(item);
      const receipt = receipts.find((q) => q[0] === task.item);
      const [, price, total, shipping] = receipt;
      const proof = (forTask) => ({
        ...scope,
        item,
        price,
        total,
        shipping,
        extra: shipping,
        quantity: 1,
        available: true,
        step: 1,
        observedAt: 2200,
        forTask,
      });
      const expired = group(grants);
      const [same] = expired.observe(packet, 2100);
      assert.equal(expired.confirm(same, proof(same), 4000), null);
      const result = device.confirm(task, proof(task), 2300);
      if (result) {
        assert.deepEqual([result.item, result.price, result.total, result.shipping], receipt);
        assert.equal(device.confirm(task, proof(task), 2301), null);
        verified.push(result.item);
      }
    }
    assert.deepEqual(
      verified,
      eligible.filter((s) => need.includes(s)),
    );
    if (id !== "stale") assert.deepEqual(verified, eligible);
    if (id === "price") assert.equal(need.length, 100);
    if (id === "current") assert.deepEqual(need, eligible);
    output[id] = {
      checks: need.length,
      confirmed: verified.length,
      missed: eligible.length - verified.length,
      raw: Buffer.byteLength(text),
      gzip: gzipSync(text).length,
    };
  }
  return { name: c.name, postcode, eligible: eligible.length, ...output };
}
function replay() {
  const cs = records.cases;
  return [...cs.map((c, i) => run(c, cs[i ? i - 1 : 1])), run(cs[0], cs[1], "04524")];
}
module.exports = { replay };
if (require.main === module) console.log(JSON.stringify(replay(), null, 2));
