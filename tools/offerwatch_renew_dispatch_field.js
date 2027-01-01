"use strict";
// Compare two separately assigned cohorts with complete eligibility counts.
// s and u are disjoint subsets of n. The remaining n-s-u are proven misses.
// These bounds cover missing display evidence only, without sampling inference.
const FieldAudit = (() => {
  function bounds(row) {
    if (
      !row ||
      typeof row !== "object" ||
      Array.isArray(row) ||
      !["n", "s", "u"].every((key) => Object.hasOwn(row, key)) ||
      Object.keys(row).length !== 3
    )
      throw new TypeError("Expected cohort totals {n, s, u}");
    const { n, s, u } = row;
    for (const count of [n, s, u]) {
      if (!Number.isSafeInteger(count) || count < 0 || count > 100000000)
        throw new RangeError("Invalid count");
    }
    if (s + u > n) throw new RangeError("Success and unknown exceed eligible");
    return { n, s, u, missLow: n - s - u, missHigh: n - s };
  }

  function audit(before, after) {
    const A = bounds(before);
    const B = bounds(after);
    // A positive baseline miss rate is necessary for a tenfold reduction.
    // If zero is possible, no tenfold claim can hold for every completion.
    let status = "undefined";
    if (A.n && B.n && A.missHigh) {
      const tenfold = (a, b) =>
        10n * BigInt(b) * BigInt(A.n) <= BigInt(a) * BigInt(B.n);
      if (A.missLow && tenfold(A.missLow, B.missHigh)) status = "guaranteed";
      else if (tenfold(A.missHigh, B.missLow)) status = "possible";
      else status = "excluded";
    }
    return { A, B, status };
  }
  return { audit };
})();
if (typeof module !== "undefined") module.exports = FieldAudit;
