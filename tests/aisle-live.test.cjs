"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { read, audit, report: paired } = require("../optional/aisle_live.cjs");
const data = read(),
  report = paired();
test("an interrupted quote is a delay in first-opportunity performance", () => {
  const { html, json, all, range, ignored, gzip, broken, recover } = report.summary;
  const full = html;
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
  for (const s of [json, all, range, ignored, gzip, recover]) assert.deepEqual(s, full);
  assert.deepEqual(broken, {
    ...full,
    first: 11,
    firstReachable: 11,
    delayed: 5,
    miss: 11,
    checks: 28,
  });
  for (const r of [report, report.replication]) {
    for (const t of r.timings) assert.ok(t.gap >= 500 && t.remaining > 0);
    assert.equal(r.diagnostics.adjusted, 0);
  }
  assert.notEqual(report.pin, report.replication.pin);
});
test("every completed reference path agrees, including fee-only, rebound and restock", () => {
  const h = report.histories;
  for (const k of ["A", "B"])
    for (let i = 0; i < 5; i++)
      for (const t of ["late", "all", "lost"]) {
        const record = (m) => h[[k + i, t, m].join("-")];
        for (const m of ["json", "all", "range", "ignored", "gzip", "recover"])
          assert.deepEqual(record(m), record("html"));
      }
  assert.equal(h["A0-all-gzip"].shown, 2);
  assert.equal(h["A4-all-recover"].shown, 2);
  assert.deepEqual(h["B0-all-range"].checks, [1, 2, 3]);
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
  assert.ok(audit(d).summary.html.late > 0);
});
