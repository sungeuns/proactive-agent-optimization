"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const live = require("../optional/clearwin_live.cjs");
const data = live.read();
test("a complete early copy wins, the same delayed HTML and JSON tie", () => {
  const { summary: s, cases, timings } = live.audit(data);
  assert.deepEqual(s.priceHtml, s.priceJson);
  assert.equal(s.priceHtml.first, 0);
  assert.deepEqual(s.allHtml, s.allJson);
  assert.equal(s.allHtml.first, 21);
  for (const [delay, old, first, recovered] of [
    ["1", 21, 21, 0],
    ["3", 9, 13, 8],
    ["4", 9, 13, 0],
    ["null", 9, 13, 0],
  ]) {
    assert.deepEqual(s["wait-" + delay], s["instant-" + delay]);
    assert.equal(s["wait-" + delay].first, old);
    assert.deepEqual(s["rankHtml-" + delay], s["rankJson-" + delay]);
    assert.deepEqual(s["rankJson-" + delay], {
      eligible: 21,
      first,
      recovered,
      miss: 21 - first - recovered,
      nonoptimal: 0,
      late: 0,
      duplicate: 0,
    });
  }
  assert.deepEqual(cases.blockAB["rankJson-null"], [null, null, 1, 1, 1, 1]);
  assert.deepEqual(cases.blockDE["rankJson-3"], [null, null, null, null, 3, 3]);
  assert.deepEqual(cases.lower["rankJson-4"], Array(6).fill(null));
  for (const t of timings) assert.ok(t.gap >= 500 && (t.remaining === null || t.remaining > 0));
});
test("no stale task after reserve cutoff or expiration", () => {
  for (const s of Object.values(data.scenes)) {
    assert.ok(s.stoppedMs < s.checks[0].ms);
    for (const r of s.checks.slice(2)) assert.ok(r.decision.every((x) => x === null));
    for (const id of "ABCDEF") assert.equal(s.checks.at(-1).carts[id].status, "coupon_rejected");
  }
});
test("tampering with the initial interest time, frames, totals, selection or elapsed time fails", () => {
  for (const alter of [
    (r, s) => (s.interestMs = s.stoppedMs),
    (r) => (r.screen.first.image = r.screen.cleared.image),
    (r) => r.carts.A.total++,
    (r) => (r.decision[0] = "D"),
    (r) => (r.screen.second.start = r.screen.first.finish + 499),
    (r) => (r.planMs = r.ms - 10),
  ]) {
    const d = structuredClone(data),
      s = d.scenes.base;
    alter(s.checks[0], s);
    assert.throws(() => live.audit(d));
  }
});
