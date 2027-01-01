"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const f = require("../optional/splitfare_live.cjs");
const data = f.read();
test("paired shop expiry, two decoded frames and precise minimum across five local rules", () => {
  const report = f.audit(data);
  const { priceHtml, priceJson, allHtml, allJson, globalTwo, bands, recovery } = report.summary;
  assert.deepEqual(allHtml, allJson);
  assert.deepEqual(allJson, recovery);
  assert.equal(recovery.eligible, 21);
  assert.equal(recovery.best, 21);
  assert.equal(recovery.shown, 21);
  assert.equal(priceHtml.shown + priceJson.shown, 0);
  assert.equal(globalTwo.shown, 8);
  assert.equal(globalTwo.best, 5);
  assert.equal(bands.best, 9);
  for (const row of Object.values(report.summary)) assert.equal(row.wrong + row.late, 0);
  for (const tick of report.details)
    assert.ok(tick.gap >= 500 && (tick.remaining === null || tick.remaining > 0));
});
test("expiration, enforced coupon restrictions and newly optimal hidden coupon", () => {
  for (const [k, s] of Object.entries(data.scenes)) {
    for (const r of s.checks.slice(1)) assert.ok(r.decision.every((x) => x === null));
    for (const id of "ABCDEF") {
      assert.equal(
        s.checks[1].carts[id].status,
        s.private.exclude.includes(id) ? "coupon_rejected" : "ready",
      );
      assert.equal(s.checks[2].carts[id].status, "coupon_rejected");
    }
    const best = { base: "A", remote: "D", blockAB: "D", blockDE: "F", lower: "C" }[k];
    assert.equal(s.checks[0].decision.at(-1), best);
  }
});
test("invalid timing, quote, private rule, image and selection fail evidence checks", () => {
  for (const alter of [
    (r) => (r.screen.first.image = r.screen.cleared.image),
    (r) => (r.screen.second.start = r.screen.first.finish + 499),
    (r) => r.carts.A.total++,
    (r) => (r.decision[0] = "D"),
    (r) => (r.planMs = r.ms - 1),
    (_, s) => (s.private.exclude = ["A"]),
  ]) {
    const d = structuredClone(data),
      scene = d.scenes.base;
    alter(scene.checks[0], scene);
    assert.throws(() => f.audit(d));
  }
});
