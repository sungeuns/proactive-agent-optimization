"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const report = require("../results/zone-cohort.json");
const { replay } = require("../optional/zone_cohort.cjs");
test("recorded private workload and verified products for six class settings plus a control", () => {
  const observed = replay();
  assert.equal(observed.length, 7);
  const eligible = [1, 1, 5, 10, 100, 0, 0],
    prior = [1, 1, 1, 5, 10, 100, 0],
    overlap = [0, 0, 0, 5, 10, 0, 0];
  for (const [i, r] of observed.entries()) {
    assert.equal(r.postcode, i === 6 ? "04524" : "63122");
    assert.equal(r.eligible, eligible[i]);
    assert.deepEqual([r.price.checks, r.price.confirmed, r.price.missed], [100, eligible[i], 0]);
    assert.deepEqual(
      [r.current.checks, r.current.confirmed, r.current.missed],
      [eligible[i], eligible[i], 0],
    );
    assert.deepEqual(
      [r.stale.checks, r.stale.confirmed, r.stale.missed],
      [prior[i], overlap[i], eligible[i] - overlap[i]],
    );
    assert.equal(r.price.raw, 1557);
    assert.equal(r.current.raw, [1585, 1585, 1609, 1639, 2179, 1580, 1585][i]);
    for (const k of ["price", "current", "stale"]) {
      assert(r[k].gzip > 0 && r[k].gzip < r[k].raw);
      // Gzip output may vary by runtime. Verify all non-compression fields exactly.
      assert(report[i][k].gzip > 0 && report[i][k].gzip < r[k].raw);
      r[k].gzip = report[i][k].gzip;
    }
  }
  assert.deepEqual(observed, report);
});
