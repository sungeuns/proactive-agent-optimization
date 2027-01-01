"use strict";
const assert = require("node:assert/strict");
const page = require("../tools/offerwatch_renew_firstpage.js");
const snapshot = "alpha-1",
  sku = "OW-D",
  max = 110000;
async function test() {
  const rows = Array.from({ length: 101 }, (_, i) => ["s" + i, max]);
  rows[100] = [sku, max];
  const read = page.publish(snapshot, rows);
  rows[100][1] = 1;
  const first = read(0, 101);
  first.items[100][1] = 1;
  assert.equal(read(0, 101).items[100][1], max);
  const find = (args = {}) =>
    page.find({ snapshot, sku, max, read: (n) => read(n, 20), ...args });
  assert.equal(await find({ pages: 5 }), "incomplete");
  assert.equal(await find({ pages: 6 }), "recheck");
  assert.equal(await find({ sku: "missing" }), "absent");
  assert.equal(await find({ max: max - 1 }), "over");
  for (const change of [
    { snapshot: "other" },
    { count: 99 },
    { offset: 0 },
    { count: Number.NaN },
    { items: [] },
    { items: [["s0", 1]] },
    { items: [[sku, 0]] },
    { items: [[sku, 1.25]] },
    {
      items: [
        [sku, 1],
        [sku, 2],
      ],
    },
    { items: [["a b", 100]] },
    { items: Array(101).fill([sku, 1]) },
    { extra: true },
  ])
    await assert.rejects(
      find({ read: (n) => (n ? { ...read(n, 20), ...change } : read(0, 20)) }),
    );
  for (const n of [-1, 1.2, 101, null, true]) assert.throws(() => read(n, 1));
  await assert.rejects(
    find({
      read: async () => {
        throw Error("offline");
      },
    }),
  );
  assert.equal(await find(), "recheck");
  const quote = { sku, amount: max, units: 1, status: 201, currency: "KRW" };
  const ctx = { allowed: true, sku, max, now: 349, expires: 350, quote };
  assert.equal(page.decide(ctx), max);
  for (const patch of [
    { now: 350 },
    { expires: 349 },
    { allowed: 1 },
    { allowed: false },
    { sku: "else" },
    { quote: null },
    { max: max - 1 },
    { now: -1 },
  ])
    assert.equal(page.decide({ ...ctx, ...patch }), null);
  for (const patch of [
    { currency: "USD" },
    { amount: max + 1 },
    { units: 2 },
    { status: 400 },
    { amount: true },
  ])
    assert.equal(page.decide({ ...ctx, quote: { ...quote, ...patch } }), null);
  let checks = 0;
  for (const size of [1, 5, 20, 100, 101, 4096]) {
    for (let rank = 1; rank <= 101; rank++) {
      let calls = 0;
      const out = await find({
        sku: rows[rank - 1][0],
        read: (n) => {
          calls++;
          return read(n, size);
        },
      });
      assert.equal(out, "recheck");
      assert.equal(calls, Math.ceil(rank / size));
      checks++;
    }
  }
  console.log(
    "FirstPage",
    checks,
    "positions and page sizes plus failure and expiry cases",
  );
}
test().catch((e) => {
  console.error(e);
  process.exit(1);
});
