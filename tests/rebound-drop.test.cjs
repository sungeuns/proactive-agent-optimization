"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { schedule, choose } = require("../tools/rebound_drop.cjs");

const programs = ["all", "strict", "five"];
const prices = [null, 0, 1, 19, 20];
function* paths(depth, prefix = []) {
  yield prefix;
  if (depth > 0) for (const x of prices) yield* paths(depth - 1, [...prefix, x]);
}
function fits(program, anchor, cap) {
  if (program === "all") return true;
  return program === "strict" || !anchor ? cap < anchor : 100 * cap <= 95 * anchor;
}

test("A later lower reference cannot erase an earlier owner's requested discount", () => {
  const old = [11000, null, 10000];
  const now = [12000, 10500, null, 10200, 10200, 9700, 9900, 9500];
  assert.deepEqual(schedule(now, old, "all"), [0, 1, 3, 4, 5, 6, 7]);
  assert.deepEqual(schedule(now, old, "strict"), [1, 3, 4, 5, 6, 7]);
  assert.deepEqual(schedule(now, old, "five"), [3, 4, 5, 6, 7]);
  assert.equal(choose(old, "five", 11000, 10450), "five");
  assert.equal(choose(old, "five", 10000, 10450), "all");
  assert.deepEqual(schedule(now, [10000], "five"), [7]);
  assert.equal(choose([10000], "five", 11000, 10450), "all");
  assert.deepEqual(schedule([10100, 10100], old, "strict"), [0, 1]);
  assert.deepEqual(schedule([10100, 10100], [10000], "strict"), []);
});

test("Check every small reference pair and length 0–4 series by counting every preceding valid value", () => {
  let cases = 0;
  for (const refs of paths(2)) {
    const valid = refs.filter((x) => x !== null);
    for (const program of programs) {
      const possibleCaps = new Set();
      for (const anchor of [...prices, 21]) {
        for (let cap = 0; cap <= 21; cap++) {
          const qualifies = valid.includes(anchor) && fits(program, anchor, cap);
          assert.equal(choose(refs, program, anchor, cap), qualifies ? program : "all");
          if (qualifies || program === "all" || !valid.length) possibleCaps.add(cap);
        }
      }
      for (const series of paths(4)) {
        const expected = [];
        for (let i = 0; i < series.length; i++) {
          const x = series[i];
          if (x === null) continue;
          if (valid.length && !valid.some((ref) => fits(program, ref, x))) continue;
          let lower = 0;
          for (let j = 0; j < i; j++) if (series[j] !== null && series[j] <= x) lower++;
          if (lower < 2) expected.push(i);
        }
        const sent = schedule(series, refs, program);
        assert.deepEqual(sent, expected);
        for (const cap of possibleCaps) {
          let left = 2;
          for (let i = 0; i < series.length && left; i++) {
            if (series[i] === null || series[i] > cap) continue;
            assert(sent.includes(i));
            left--;
          }
        }
        cases++;
      }
    }
  }
  assert.equal(cases, 31 * 3 * 781);
});

test("No references are observations; missing quotes never reset the record; ties count twice", () => {
  const totals = Object.freeze([100, 100, null, 95, null, 95, 95, 80, 81, 85]);
  const refs = Object.freeze([95, 95, null, 100]);
  assert.deepEqual(schedule(totals, refs, "five"), [3, 5, 7, 8]);
  for (const missing of [[], [null], [null, null]]) {
    for (const mode of programs) {
      assert.equal(choose(missing, mode, null, 0), "all");
      assert.equal(choose(missing, mode, 100, 95), "all");
      assert.deepEqual(schedule(totals, missing, mode), [0, 1, 3, 5, 7, 8]);
    }
  }
  assert.deepEqual(schedule([0, 0, 0], [0], "strict"), []);
  assert.equal(choose([0], "strict", 0, 0), "all");
  assert.deepEqual(schedule([0, 0, 0], [0], "five"), []);
  assert.equal(choose([100, 0], "five", 0, 0), "all");
  assert.deepEqual(schedule([100, 101, 102], [100], "strict"), []);
});

test("Apply floors against the exact private reference across integer rounding boundaries", () => {
  for (const anchor of [1, 19, 20, 21, 79, 98, 99, 100, 101, 999999999998, 999999999999]) {
    const cap = Number((BigInt(anchor) * 95n) / 100n);
    const refs = [null, anchor];
    assert.equal(choose(refs, "five", anchor, cap), "five");
    assert.equal(choose(refs, "five", anchor, cap + 1), "all");
    assert.equal(choose(refs, "strict", anchor, anchor - 1), "strict");
    assert.equal(choose(refs, "strict", anchor, anchor), "all");
    assert.deepEqual(schedule([cap + 1, cap, cap], refs, "five"), [1, 2]);
  }
  const refs = [100, 110];
  assert.equal(choose(refs, "strict", 105, 100), "all");
  assert.equal(choose(refs, "strict", 100, 100), "all");
  assert.equal(choose(refs, "five", 100, 96), "all");
});

test("Malformed money and contracts are rejected even on filtered rows", () => {
  for (const bad of [undefined, "0", NaN, false, -0, -1, 1e12, 1.1, {}, [0], Infinity]) {
    assert.throws(() => schedule([0, 0, bad], [1], "strict"));
    assert.throws(() => schedule([0], [1, bad], "all"));
    assert.throws(() => choose([1], "strict", bad, 0));
    assert.throws(() => choose([1], "strict", 1, bad));
  }
  for (const bad of ["other", null, {}, 1, undefined]) {
    assert.throws(() => schedule([0], [0], bad));
    assert.throws(() => choose([0], bad, 0, 0));
  }
  for (const bad of [null, 1, {}, Array(2), Array(100001).fill(null)]) {
    assert.throws(() => schedule(bad, [], "strict"));
    assert.throws(() => schedule([], bad, "all"));
    assert.throws(() => choose(bad, "all", null, 0));
  }
  assert.deepEqual(schedule(Array(100000).fill(0), [1], "strict"), [0, 1]);
});

test("Standalone browser calculation shares no buyer state with the seller", () => {
  const context = vm.createContext({});
  vm.runInContext(fs.readFileSync(require.resolve("../tools/rebound_drop.cjs"), "utf8"), context);
  const api = context.OfferWatchDrop;
  assert(Object.isFrozen(api));
  assert.deepEqual(Object.keys(api).sort(), ["choose", "schedule"]);
  const input = [[100, 99, 101, 96, 95, 95], [105, 100], "five"];
  const before = Array.from(api.schedule(...input));
  assert.equal(api.choose(input[1], "five", 100, 95), "five");
  assert.equal(api.choose(input[1], "five", 100, 96), "all");
  assert.deepEqual(Array.from(api.schedule(...input)), before);
  assert.deepEqual(before, [1, 3, 4, 5]);
});
