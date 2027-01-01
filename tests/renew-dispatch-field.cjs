"use strict";
const assert = require("node:assert/strict");
const { audit } = require(
  require("node:path").basename(__filename) === "field.cjs"
    ? "./offerwatch_renew_dispatch_field.js"
    : "../tools/offerwatch_renew_dispatch_field.js",
);

// Exhaust all possible counts of hidden successes in each arm. An assignment
// with zero baseline misses cannot establish an improvement factor.
function reference(A, B) {
  if (!A.n || !B.n) return "undefined";
  let baseline = false;
  let passes = 0;
  let total = 0;
  for (let i = 0; i <= A.u; i++) {
    for (let j = 0; j <= B.u; j++) {
      const a = A.n - (A.s + i);
      const b = B.n - (B.s + j);
      total++;
      if (a === 0) continue;
      baseline = true;
      if (a * B.n >= 10 * b * A.n) passes++;
    }
  }
  if (!baseline) return "undefined";
  if (passes === total) return "guaranteed";
  return passes > 0 ? "possible" : "excluded";
}

const populations = [];
for (let n = 0; n <= 10; n++) {
  for (let s = 0; s <= n; s++) {
    for (let u = 0; s + u <= n; u++)
      populations.push(Object.freeze({ n, s, u }));
  }
}
for (const a of populations) {
  for (const b of populations) {
    assert.equal(audit(a, b).status, reference(a, b));
  }
}

const before = { n: 100, s: 78, u: 2 };
const after = { n: 50, s: 49, u: 1 };
assert.deepEqual(audit(before, after), {
  A: { ...before, missLow: 20, missHigh: 22 },
  B: { ...after, missLow: 0, missHigh: 1 },
  status: "guaranteed",
});
assert.equal(audit(before, { n: 50, s: 48, u: 1 }).status, "possible");
assert.equal(audit(before, { n: 50, s: 48, u: 0 }).status, "excluded");
assert.equal(audit({ n: 20, s: 20, u: 0 }, after).status, "undefined");
assert.equal(
  audit({ n: 20, s: 19, u: 1 }, { n: 1, s: 1, u: 0 }).status,
  "possible",
);

// The two integer products differ by one. Floating-point multiplication
// would round them to equality and wrongly assert a tenfold reduction.
assert.equal(
  audit({ n: 99999990, s: 1, u: 0 }, { n: 99999991, s: 89999992, u: 0 }).status,
  "excluded",
);
assert.equal(
  audit({ n: 100000000, s: 0, u: 0 }, { n: 100000000, s: 90000000, u: 0 })
    .status,
  "guaranteed",
);
for (const bad of [
  undefined,
  null,
  false,
  "100",
  [],
  {},
  { n: 1, s: 1 },
  { ...before, extra: 1 },
  { n: 2, s: 1, u: 2 },
  Object.create(before),
]) {
  assert.throws(() => audit(bad, after));
  assert.throws(() => audit(before, bad));
}
for (const key of ["n", "s", "u"]) {
  for (const value of [
    -1,
    0.1,
    100000001,
    Infinity,
    NaN,
    2n,
    "0",
    null,
    true,
  ]) {
    const bad = { n: 100, s: 0, u: 0, [key]: value };
    assert.throws(() => audit(bad, after), RangeError);
    assert.throws(() => audit(before, bad), RangeError);
  }
}
console.log(
  "Independent cohorts checked:",
  populations.length ** 2,
  "pairs, exact boundaries and invalid counts.",
);
