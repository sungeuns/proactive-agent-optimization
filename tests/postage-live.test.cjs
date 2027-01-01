"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const live = require("../optional/postage_live.cjs");
const data = live.read();
const changed = () => structuredClone(data);
test("sale price fragments do not change as the actual cart does", () => {
  const x = data.scenes.threshold;
  const a = live.publish(x.prior),
    b = live.publish(x.now);
  for (const key of ["plain", "table"]) assert.equal(a[key], b[key]);
  for (const key of ["prose", "combined"]) assert.notEqual(a[key], b[key]);
  assert.equal(live.parse(b.prose, "html").current, live.parse(b.combined, "tsv").current);
  assert.deepEqual(
    live.parse(b.prose, "html").terms.map((t) => t.minFee),
    ["0", "3000", "3000"],
  );
});
test("price comparisons are invariant to presentation and the apparent gain comes from the extra information", () => {
  const t = live.audit(data);
  for (const [name, n] of Object.entries({
    priceHtml: 18,
    priceTsv: 18,
    termsHtml: 36,
    termsTsv: 36,
    missing: 18,
    oldRate: 0,
  })) {
    const item = t.tally[name];
    assert.equal(item.observed, n);
    assert.equal(item.eligible, 36);
    assert.equal(item.wrong, 0);
    assert.equal(item.confirmed, n);
    assert.equal(item.totalBytes, item.cartBytes + item.publicBytes);
  }
  assert.equal(t.tally.termsTsv.attempts, 36);
  assert.ok(t.tally.termsTsv.totalBytes < t.tally.priceTsv.totalBytes);
});
test("amounts visible on the wrong cells cannot count as confirmations", () => {
  const d = changed();
  const row = d.scenes.threshold;
  row.screen.first.image = d.scenes.c_exact.screen.first.image;
  const t = live.audit(d);
  assert.ok(t.tally.termsTsv.wrong > 0);
  assert.equal(t.tally.termsTsv.observed, 30);
});
test("the entire clear cycle is the conservative outer deadline", () => {
  const d = changed();
  const x = d.scenes.threshold;
  x.paintMs = d.ttl;
  x.closeMs = d.ttl + 100;
  const t = live.audit(d);
  assert.equal(t.tally.termsTsv.confirmed, 36);
  assert.equal(t.tally.termsTsv.observed, 30);
});
test("unreliable capture order or duration cannot prove a display", () => {
  const d = changed();
  const x = d.scenes.threshold;
  x.screen.second.start = x.screen.first.finish + 499;
  assert.throws(() => live.audit(d));
});
test("each choice must reproduce before a cart is evaluated", () => {
  const d = changed();
  d.scenes.threshold.decision.tasks[0] = 2;
  assert.throws(() => live.audit(d));
});
test("a charge beyond the limit is never accepted, even for a promised waiver", () => {
  const x = data.scenes.threshold,
    group = live.register(data.baseline, x.prior);
  live.select(group, x.now);
  assert.ok(live.settle(group, x.restored).every((v) => v === ""));
});
test("purchase amounts, promised rates and retained text must all match", () => {
  for (const field of ["unit", "total", "shipping", "shown"]) {
    const d = changed();
    d.scenes.threshold.carts[0][field]++;
    assert.throws(() => live.audit(d));
  }
  const d = changed();
  const x = d.scenes.threshold;
  x.screen.cleared.image = x.screen.first.image;
  assert.throws(() => live.audit(d));
});
