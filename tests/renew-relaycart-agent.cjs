"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const { calculate } = require(
  path.basename(__filename) === "check.cjs"
    ? "./ui.js"
    : "../examples/renew-relaycart/ui.js",
);

const input = {
  watchers: 2048,
  shipping: [4000, 4000, 4000, 4000],
  fees: [0, 0, 1, 1],
  revoke: false,
};
const r = calculate(input);
assert.deepEqual([r.baseline, r.eligible, r.revoked], [8192, 4096, 0]);
assert.deepEqual(r.totals, [99000, 99000, 99001, 99001]);
const summary = (p) => [p.checks, p.valid, p.false, p.missed];
assert.deepEqual(summary(r.paths.fresh), [4, 4096, 0, 0]);
assert.deepEqual(summary(r.paths.first), [1, 4096, 4096, 0]);
assert.deepEqual(summary(r.paths.shipping), [1, 4096, 4096, 0]);
assert.deepEqual(summary(r.paths.full), [2, 4096, 0, 0]);

for (const bad of [
  null,
  [],
  {},
  false,
  "",
  ...[0, 2049, "1", 1.1, NaN, Infinity, null].map((watchers) => ({
    ...input,
    watchers,
  })),
  ...[1, 0, "true", null].map((revoke) => ({ ...input, revoke })),
  ...[
    { coupon: 10 },
    { zone: "private" },
    { account: 1 },
    { currency: "USD" },
  ].map((extra) => ({ ...input, ...extra })),
]) {
  assert.throws(() => calculate(bad));
}
for (const key of ["shipping", "fees"]) {
  for (const values of [
    null,
    "0000",
    [0, 0, 0],
    [0, 0, 0, 0, 0],
    [0, , 0, 0],
    ...[NaN, Infinity, "0", 1.5, true, -1, 1e9].map((n) => [0, 0, n, 0]),
  ])
    assert.throws(() => calculate({ ...input, [key]: values }));
}
const limit = {
  watchers: 1,
  shipping: [0, 0, 0, 999905000],
  fees: [0, 0, 0, 0],
};
assert.equal(calculate(limit).totals[3], 1e9);
assert.throws(() => calculate({ ...limit, fees: [0, 0, 0, 1] }));

// Adjacent publications form contiguous runs. Returning to an earlier rate
// starts a new run, even if the customer would see the same final quote.
let cases = 0;
for (let code = 0; code < 6 ** 4; code++) {
  const variants = Array.from(
    { length: 4 },
    (_, i) => Math.floor(code / 6 ** i) % 6,
  );
  const shipping = Object.freeze(variants.map((v) => 3999 + (v % 3)));
  const fees = Object.freeze(variants.map((v) => Math.floor(v / 3)));
  const totals = shipping.map((s, i) => 95000 + s + fees[i]);
  const publication = {
    fresh: [1, 2, 3, 4],
    first: [1, 1, 1, 1],
    shipping,
    full: variants,
  };
  for (const watchers of [1, 2, 27, 2048]) {
    for (const revoke of [false, true]) {
      const result = calculate(
        Object.freeze({ watchers, shipping, fees, revoke }),
      );
      const active = [watchers, watchers, watchers, watchers - Number(revoke)];
      const eligible = totals.reduce(
        (sum, amount, i) => sum + (amount <= 99000 ? active[i] : 0),
        0,
      );
      assert.equal(result.eligible, eligible);
      assert.equal(result.revoked, Number(revoke));
      assert.equal(result.baseline, watchers * 4);
      assert.deepEqual(result.totals, totals);
      for (const [mode, key] of Object.entries(publication)) {
        const route = result.paths[mode];
        let valid = 0,
          wrong = 0,
          missed = 0,
          checks = 0;
        assert.equal(route.waves.length, 4);
        for (let i = 0; i < 4; i++) {
          let j = i;
          while (j > 0 && key[j] === key[j - 1]) j--;
          if (j === i) checks++;
          const actual = totals[i],
            quoted = totals[j],
            n = active[i];
          const okay = actual === quoted && actual <= 99000;
          const error = quoted <= 99000 && quoted !== actual;
          const lost = actual <= 99000 && quoted !== actual;
          if (okay) valid += n;
          if (error) wrong += n;
          if (lost) missed += n;
          assert.deepEqual(route.waves[i], {
            wave: i + 1,
            source: j + 1,
            checked: j === i,
            active: n,
            actual,
            quoted,
            valid: okay ? n : 0,
            false: error ? n : 0,
            missed: lost ? n : 0,
          });
        }
        assert.deepEqual(summary(route), [checks, valid, wrong, missed]);
        assert.equal(valid + missed, eligible);
        assert(valid + wrong <= result.baseline - result.revoked);
        if (mode === "fresh" || mode === "full")
          assert.equal(wrong + missed, 0);
        cases++;
      }
    }
  }
}
assert.equal(cases, 41472);
console.log("RelayCart", cases, "simulated paths verified");
