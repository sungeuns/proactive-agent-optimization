"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const When = require("../tools/when.js");
const { timer, sample } = require("../tools/when_agent.cjs");
const scope = { store: "demo", country: "KR", currency: "KRW", edition: "one" };
const created = 1800000000;
const at = (t) => created + t * 60;
const slots = Array.from({ length: 10 }, (_, i) => at(i + 1));
const windows = [
  [1, 3],
  [2, 6],
  [4, 9],
  [4, 10],
  [8, 11],
].map(([a, b], i) => ["A" + i, at(a), at(b)]);
const text = When.publish({ scope, created, windows, approved: true });
const grant = {
  scope,
  created,
  approved: true,
  items: windows.map(([id]) => id),
  slots,
  budget: 2,
  registeredAt: at(-5),
  until: at(11),
  reserve: 15,
  slack: 2,
  localId: "a",
  strategy: "announced",
};
const copy = (x) => JSON.parse(JSON.stringify(x));

test("checkpoints spend a shared opportunity at most once, even on restart", () => {
  const first = timer(text, grant);
  assert.deepEqual(first.times, [at(2), at(8)]);
  assert.deepEqual(first.advance(created), { state: "wait", due: at(2) });
  assert.deepEqual(first.advance(at(2) + 2), { state: "read", due: at(2), next: at(8) });
  const resumed = timer(text, grant, copy(first.checkpoint()));
  assert.deepEqual(resumed.advance(at(2) + 2), { state: "wait", due: at(8) });
  assert.throws(() => resumed.advance(at(2)));
  assert.equal(resumed.advance(at(8)).state, "read");
  assert.equal(timer(text, grant, resumed.checkpoint()).advance(at(8)).state, "closed");
  assert.equal(sample().covered, 5);
});
test("missed reads never become a burst; opt-out, expiry and strategy changes", () => {
  const t = timer(text, grant);
  assert.deepEqual(t.advance(at(2) + 3), { state: "wait", due: at(8) });
  t.stop();
  const closed = timer(text, grant, t.checkpoint());
  assert.equal(closed.advance(at(8)).state, "closed");
  assert.equal(timer(text, grant).advance(at(11)).state, "closed");
  assert.equal(timer(text, { ...grant, budget: 0 }).advance(at(1)).state, "closed");
  for (const change of [
    { scope: { ...scope, edition: "two" } },
    { approved: false },
    { localId: "b" },
    { budget: 1 },
    { strategy: "spread" },
    { items: ["B"] },
    { preferStarts: true },
    { slack: 1 },
  ])
    assert.throws(() => timer(text, { ...grant, ...change }, t.checkpoint()));
  const saved = t.checkpoint();
  saved.state[2] = false;
  assert.throws(() => timer(text, grant, saved));
  assert.throws(() => timer(text.replace("A0", "C0"), grant, t.checkpoint()));
});
test("early tie-break preserves covered intervals on the announced schedule", () => {
  assert.deepEqual(timer(text, { ...grant, budget: 4 }).times, [2, 4, 6, 8].map(at));
  assert.deepEqual(
    timer(text, { ...grant, budget: 4, preferStarts: true }).times,
    [1, 2, 4, 8].map(at),
  );
  assert.deepEqual(timer(text, { ...grant, strategy: "spread" }).times, [3, 7].map(at));
  for (const change of [
    { strategy: "other" },
    { slack: -1 },
    { slack: 15 },
    { slack: 60, reserve: 61, until: at(12) },
    { preferStarts: 1 },
    { registeredAt: at(2) },
    { slots: [at(-1), at(1)] },
  ]) {
    assert.throws(() => timer(text, { ...grant, ...change }));
  }
  const t = timer(text, grant);
  assert.ok(Object.isFrozen(t.times));
  assert.throws(() => t.advance(created - 1));
  assert.throws(() => t.advance("1800000120"));
});
test("nonstandard market aliases cannot silently change the seller market", () => {
  const startTime = new Date(at(1) * 1000).toISOString();
  const endTime = new Date(at(3) * 1000).toISOString();
  const product = {
    offerId: "A",
    productAttributes: { salePriceEffectiveDate: { startTime, endTime } },
  };
  for (const alias of ["salePrice", "feedLabel", "feed label", "currencyCode"])
    assert.throws(() =>
      When.importRows(
        "id,sale_price_effective_date," + alias + "\nA," + startTime + "/" + endTime + ",USD",
        "csv",
        created,
        scope,
      ),
    );
  for (const raw of [
    { ...product, feed_label: "US" },
    {
      ...product,
      productAttributes: { ...product.productAttributes, sale_price: { currencyCode: "USD" } },
    },
  ]) {
    assert.throws(() => When.importRows(JSON.stringify(raw), "json", created, scope));
  }
});
