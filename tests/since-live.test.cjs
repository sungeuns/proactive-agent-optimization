"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { read, audit } = require("../optional/since_live.cjs");
const data = read(),
  report = audit(data);
test("an interrupted quote is a delay in first-opportunity performance", () => {
  const { full, common, html, cache, sinceHtml, sinceJson, onRead, noReturns } = report.summary;
  assert.deepEqual(full, {
    paths: 30,
    anyTime: 27,
    eligible: 27,
    reachable: 27,
    first: 25,
    firstReachable: 27,
    delayed: 2,
    miss: 0,
    checks: 51,
    ignored: 7,
    invalid: 0,
    late: 0,
    duplicate: 0,
  });
  for (const s of [common, html, cache, sinceHtml, sinceJson]) assert.deepEqual(s, full);
  assert.deepEqual(onRead, {
    ...full,
    first: 17,
    firstReachable: 17,
    delayed: 0,
    miss: 10,
    checks: 33,
  });
  assert.deepEqual(noReturns, { ...full, first: 23, firstReachable: 25, miss: 2, checks: 49 });
  for (const t of report.timings) assert.ok(t.gap >= 500 && t.remaining > 0);
  assert.equal(report.diagnostics.adjusted, 0);
});
test("every completed reference path agrees, including fee-only, rebound and restock", () => {
  const h = report.histories;
  for (const k of ["A", "B"])
    for (let i = 0; i < 5; i++)
      for (const t of ["late", "all", "lost"]) {
        const record = (m) => h[[k + i, t, m].join("-")];
        for (const m of ["html", "cache", "common", "sinceHtml", "sinceJson"])
          assert.deepEqual(record(m), record("full"));
      }
  assert.equal(h["A0-all-onRead"].shown, null);
  assert.equal(h["A0-all-sinceJson"].shown, 2);
  assert.equal(h["A4-all-noReturns"].shown, null);
  assert.equal(h["A4-all-sinceJson"].shown, 2);
  assert.deepEqual(h["B0-all-sinceJson"].checks, [1, 2, 3]);
  assert.deepEqual(h["B1-lost-sinceJson"], {
    eligible: 1,
    reachable: 2,
    shown: 2,
    checks: [1, 2],
    anchors: [0, null, null, null],
  });
});
test("damaged receipts and unobserved, late or repeated pixels are not credited", () => {
  for (const change of [
    (r) => r.carts.A2.total++,
    (r) => (r.carts.A2.sku = "A1"),
    (r) => (r.decision[0] = null),
    (r) => (r.screen.first.image = r.screen.cleared.image),
    (r) => (r.screen.second.start = r.screen.first.finish + 499),
    (r) => (r.screen.cleared.image = r.screen.second.image),
  ]) {
    const d = structuredClone(data);
    change(d.scenes.A[1]);
    assert.throws(() => audit(d));
  }
  const d = structuredClone(data);
  d.scenes.A[1].cleared = d.scenes.A[1].deadline;
  assert.ok(audit(d).summary.full.late > 0);
});
