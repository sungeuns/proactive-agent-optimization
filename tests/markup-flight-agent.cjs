"use strict";
const assert = require("node:assert/strict");
const {
  reads,
  enrollment,
  schedule,
  workers,
} = require("../optional/markup-flight-browser.cjs");
const { wake } = require("../optional/markup-flight-agent.cjs");
const offer = { sku: "LEAD-B", unit: 97500, shipping: 2500 };
const cart = { ...offer, fee: 0, total: 100000 };
const rows = schedule("first");
assert.deepEqual(schedule("repeat"), rows.slice().reverse());
assert.equal(new Set(rows.map((r) => r.name + "/" + r.method)).size, 40);
for (const pending of [false, true]) {
  for (const changed of [false, true]) {
    for (const n of [1, 4, 12, 24]) {
      assert.equal(reads("solo", pending, changed, n), n);
      assert.equal(reads("batch", pending, changed, n), 1);
      assert.equal(reads("join", pending, changed, n), pending ? 0 : 1);
      assert.equal(
        reads("version", pending, changed, n),
        pending && !changed ? 0 : 1,
      );
    }
  }
}
assert.throws(() => reads("other", true, true, 24));
const store = new Map();
global.localStorage = {
  getItem: (key) => store.get(key),
  setItem: (key, v) => store.set(key, v),
};
global.window = {};
global.document = { querySelector: () => ({ replaceChildren() {} }) };
assert.throws(() => wake("absent"));
const run = (name) => {
  store.set(name, JSON.stringify(enrollment(name)));
  wake(name);
  return window.watch;
};
const offerList = Array(24).fill(offer);
const a = run("postage");
assert.deepEqual(a.choose(offerList), [0, 8, 16]);
assert.deepEqual(a.choose(offerList), []);
a.withdraw([8]);
assert.deepEqual(
  a.confirm({
    ids: [0, 8, 16],
    carts: [cart, cart, { ...cart, unit: 96000, shipping: 4000 }],
  }),
  [{ id: 0, sku: offer.sku, total: 100000 }],
);
for (const patch of [
  { fee: 1 },
  { total: 99999 },
  { sku: "LEAD-A" },
  { unit: 97501 },
]) {
  assert.deepEqual(a.confirm({ ids: [0], carts: [{ ...cart, ...patch }] }), []);
}
assert.throws(() => wake("postage"));
const b = run("withdraw");
b.withdraw([0, 8, 16]);
assert.deepEqual(b.choose(offerList), []);
for (const patch of [
  { unit: 0 },
  { shipping: -2 },
  { unit: 0.5 },
  { sku: "X" },
  { unit: 97501 },
]) {
  assert.deepEqual(
    run("rush").choose(Array(24).fill({ ...offer, ...patch })),
    [],
  );
}
assert.equal(run("rush").choose(offerList).length, 24);
(async () => {
  const calls = [];
  const result = await workers(
    async ({ op, n }) => {
      calls.push(n);
      assert.equal(op, "quotes");
      return { quotes: Array(n).fill(offer) };
    },
    "quotes",
    25,
  );
  assert.deepEqual(calls, [12, 12, 1]);
  assert.equal(result.length, 25);
  assert.deepEqual(await workers(null, "quotes", 0), []);
  await assert.rejects(() => workers(async () => ({ carts: [] }), "cart", 2));
  console.log(
    "Verified reads, bounded store calls, separate approvals and late revocation.",
  );
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
