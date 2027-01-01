"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const p = require("../optional/voucher_history.cjs");
const voucher = require("../tools/voucher.js");

test("integer arithmetic agrees with Voucher.quote for exact edges and ties", () => {
  for (let price = 1; price <= 8; price++)
    for (let amount = 1; amount <= price; amount++)
      for (let threshold = 1; threshold <= 9; threshold++)
        for (let fee = 0; fee <= 6; fee++)
          for (let ceiling = 1; ceiling <= 10; ceiling++) {
            const q = p.quote(price, amount, threshold, fee);
            const args = { currency: "KRW" };
            for (const [k, n] of Object.entries({ price, amount, threshold, fee, ceiling }))
              args[k] = String(n);
            const real = voucher.quote(args);
            assert.equal(real.before, String(q.before));
            assert.equal(real.after, String(q.after));
            assert.equal(real.plain, String(q.plain));
            assert.equal(real.loss, q.after > q.plain);
            assert.equal(real.beforeHit, q.before <= ceiling && q.before < q.plain);
            assert.equal(real.afterHit, q.after <= ceiling && q.after < q.plain);
          }
});

const encode = (initial, observations) =>
  p.encode(
    [initial, ...observations, ...Array(14 - observations.length).fill(0)],
    { initial, fee: 100, standard: 1500 },
    true,
  );
test("a larger coupon can lose free shipping while remaining strictly cheaper", () => {
  assert.equal(p.quote(1550, 50, 1500, 100).lost, false);
  assert.equal(p.quote(1550, 51, 1500, 100).lost, true);
  const f = encode(2000, Array(14).fill(1500));
  const [small, tie, large] = ["half", "equal", "double"].map((k) => p.row(f, 10, k));
  assert.equal(small.volume.dearer, 7);
  assert.equal(tie.volume.tie, 7);
  assert.equal(large.volume.stillLess, 7);
  assert.equal(tie.after, 0);
  assert.equal(large.volume.lostDays, 0);
  assert.equal(small.volume.newlyPossible, 0);
});
test("same price at activation and withdrawal, eligible only before discount", () => {
  const r = p.row(encode(1620, Array(14).fill(1500)), 10, "half");
  assert.equal(r.events.before.start, 2);
  assert.equal(r.events.before.end, 4);
  assert.ok(r.events.before.stationary && r.events.before.withdrawal);
  assert.equal(r.volume.onlyBefore, 1);
  assert.equal(r.volume.newlyPossible, 1);
  assert.equal(p.run([r], "price", "before", 1).checks, 0);
  assert.equal(p.run([r], "net", "after", 1).checks, 7);
  assert.equal(p.run([r], "unchanged", "before", 1).checks, 1);
});
test("missing price does not establish withdrawal and a large voucher cannot exceed price", () => {
  const r = p.row(encode(1600, [1500, 1500, 1500, 0, 1500, 20]), 10, "equal");
  assert.equal(r.volume.couponDays, 2);
  assert.equal(r.volume.validDays, 1);
  assert.equal(r.events.before.closed, false);
  assert.equal(r.events.before.withdrawal, false);
});

test("replay all panels and preserve paired first-day and any denominators", () => {
  const saved = JSON.parse(fs.readFileSync(p.out));
  const fresh = p.build(saved.panels);
  assert.deepEqual({ ...fresh, panels: null }, { ...saved, panels: null });
  assert.equal(Object.keys(fresh.cells).length, 6);
  for (const cell of Object.values(fresh.cells))
    for (const t of [cell.all, ...Object.values(cell.monthly)]) {
      for (const cap of [100, 1000]) {
        const { scores, switch: s } = t[cap];
        assert.equal(s.both.any + s.lost.any, scores.after.reprice.any);
        for (const k of Object.keys(s.gained))
          assert.equal(s.both[k] + s.gained[k], scores.before.unchanged[k]);
        assert.ok(s.restoredNew <= s.restoredSame && s.restoredSame <= t.volume.firstRestored);
        assert.ok(s.restoredStationary <= s.restoredSame);
      }
    }
});
