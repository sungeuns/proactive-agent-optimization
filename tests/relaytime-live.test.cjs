"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const screen = require("../optional/relaytime_live.cjs");
const load = require("../optional/relaytime_load.cjs");
const data = screen.read();
test("same HTML and JSON information, time reserve and one locally excluded offer", () => {
  const report = screen.audit(data);
  for (const [k, s] of Object.entries(report.tally)) {
    assert.equal(s.second.shown, k === "early" ? 7 : 6);
    assert.equal(s.filtered.shown, s.second.shown);
    assert.equal(s.allJson.shown, s.allHtml.shown);
    assert.equal(s.first.shown, s.allHtml.shown);
    assert.equal(s.priceJson.shown + s.priceHtml.shown, 0);
    for (const r of Object.values(s)) assert.equal(r.wrong + r.late, 0);
  }
  assert.equal(report.tally.restricted.first.shown, 4);
  assert.equal(report.tally.loss.face.shown, 4);
  assert.ok(report.details.every((r) => r.remaining === null || r.remaining > 0));
});
test("the store rejects short expiry while the second coupon still works", () => {
  for (const scene of Object.values(data.scenes)) {
    assert.equal(scene.checks[2].carts.A.status, "coupon_rejected");
    assert.equal(scene.checks[2].carts.B.status, "ready");
    assert.equal(scene.checks[3].carts.B.status, "coupon_rejected");
    for (const row of scene.checks.slice(1)) assert.ok(!row.decision.includes("A"));
  }
});
test("detect discontinuous frame, invalid eligibility or inconsistent time", () => {
  for (const alter of [
    (r) => (r.screen.first.image = r.screen.cleared.image),
    (r) => (r.screen.second.start = r.screen.first.finish + 499),
    (r) => (r.decision[0] = "A"),
    (r) => r.carts.A.total++,
    (r) => (r.planMs = r.ms - 1),
  ]) {
    const d = structuredClone(data);
    alter(d.scenes.early.checks[0]);
    assert.throws(() => screen.audit(d));
  }
});
test("wire selection depends on overlap as well as count", () => {
  for (const kind of ["same", "mixed", "sparse"]) {
    const w = load.world(512, kind),
      qs = Array.from({ length: 100 }, (_, i) => w.request(i));
    const oracle = load.direct(w.raw)(qs);
    assert.deepEqual(load.indexed(w.raw)(qs), oracle);
    assert.deepEqual(load.indexed(w.text)(qs), oracle);
    assert.equal(w.text.length > w.raw.length, kind === "sparse");
  }
});
