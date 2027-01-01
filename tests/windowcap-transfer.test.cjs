"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const { inspect } = require("../optional/windowcap_transfer.cjs");
const {
  run,
  classify,
  flags,
  score,
  order,
  verifyPicks,
  out,
  digest,
} = require("../optional/windowcap_transfer.cjs");

function history(path) {
  const mask = (fn) => [...path].reduce((value, s, i) => value | (fn(s) ? 1 << i : 0), 0);
  return { seen: mask((s) => s !== "?"), lower: mask((s) => s === "L"), down: 0 };
}

test("closure requires continuous observations up to the first return", () => {
  for (let index = 0; index < 3 ** 7; index++) {
    let n = index;
    const text = Array.from({ length: 7 }, () => {
      const ch = "NL?"[n % 3];
      n = Math.floor(n / 3);
      return ch;
    }).join("");
    const r = history(text),
      e = classify(r, 7);
    const end = r.lower ? e.end : 7;
    assert.equal(e.closed, end < 7 && (r.seen & ((2 << end) - 1)) === (2 << end) - 1);
    assert.equal(e.one, /^N*LN/.test(text));
    assert.equal(e.nextReturn, /^[N?]*LN/.test(text));
  }
});

test("a low after a gap is eligible for the wider next-day metric, not a closed window", () => {
  const r = classify(history("N?LNL"), 5);
  assert.ok(r.nextReturn && r.gapFirst && r.priorGap && !r.closed);
  assert.deepEqual(flags(r, 2), {
    any: true,
    within: false,
    same: false,
    one: false,
    nextReturn: true,
    gapSame: true,
  });
  assert.equal(flags(r, 4).nextReturn, false);
  for (const s of ["NL?", "NNL", "L?N"]) {
    const e = classify(history(s), 3);
    assert.ok(!e.closed && !e.nextReturn);
  }
});

test("one-day memory forgets an unselected low across a gap, cumulative memory retains it", () => {
  for (const gap of ["?", "N"]) {
    const rows = ["LNN", "L" + gap + "L", "NNL"].map(history);
    const evaluate = (policy) => [...run(rows, [1, 2, 3], policy, 1, 3).found];
    assert.deepEqual(evaluate("fresh"), [0, 2, -1]);
    assert.deepEqual(evaluate("unseen"), [0, -1, 2]);
    assert.deepEqual(evaluate("registration"), [0, 2, -1]);
  }
});

test("approval order rotates, successful rows retire, misses spend checks", () => {
  const rows = ["?NN", "LLL", "NLL"].map(history);
  assert.deepEqual(run(rows, [1, 2, 3], "round", 1, 3), {
    checks: 3,
    missing: 1,
    found: new Int16Array([-1, 1, 2]),
  });
  assert.deepEqual(run(rows, [3, 2, 1], "registration", 1, 3), {
    checks: 2,
    missing: 0,
    found: new Int16Array([-1, 0, 1]),
  });
  const two = ["LLL", "LLL"].map(history);
  for (const method of ["round", "registration", "fresh", "unseen"]) {
    const result = run(two, [2, 1], method, 1, 3);
    assert.deepEqual([...result.found], [1, 0]);
    assert.equal(result.checks, 2);
  }
});

test("a delayed hit remains outside the first closed interval", () => {
  const rows = [classify(history("LNLL"), 4)];
  const later = { checks: 1, missing: 0, found: [2] };
  const first = { checks: 1, missing: 0, found: [0] };
  const stats = score(rows, later, first);
  assert.deepEqual([stats.any, stats.within, stats.one, stats.nextReturn], [1, 0, 0, 0]);
  assert.deepEqual([stats.loss.within, stats.loss.one, stats.loss.nextReturn], [1, 1, 1]);
});

test("selections ignore future scoring labels, including the day of return", () => {
  for (const suffix of ["NL", "L?", "??"]) {
    const rows = ["L" + suffix, "LNN"].map(history);
    for (const r of rows) {
      for (const key of ["start", "end", "closed"])
        Object.defineProperty(r, key, {
          get() {
            throw Error("leak");
          },
        });
    }
    for (const method of ["round", "registration", "fresh", "unseen"]) {
      assert.deepEqual([...run(rows, [2, 1], method, 1, 1).found], [-1, 0]);
    }
  }
});

test("the session and independent worker agree on per-ID days under a changed order", () => {
  const rows = ["NNLL", "L?L?", "?LNL", "NLNN"].map(history),
    approval = [4, 1, 3, 2];
  for (const method of ["round", "registration", "fresh", "unseen"]) {
    const actual = run(rows, approval, method);
    verifyPicks(rows, approval, method, actual);
    actual.found[0] = 12;
    assert.throws(() => verifyPicks(rows, approval, method, actual));
  }
  const baseline = order("2025-01", 0),
    other = order("2025-01", 1);
  assert.deepEqual(
    baseline,
    Array.from({ length: 10000 }, (_, i) => i + 1),
  );
  assert.notDeepEqual(other, baseline);
  assert.deepEqual(
    other.sort((a, b) => a - b),
    baseline,
  );
});

test("replay rejects changed cohort size and nonanonymous fields", () => {
  const { panels } = JSON.parse(fs.readFileSync(out, "utf8"));
  assert.equal(inspect(panels)["2025-01"].length, 10000);
  panels["2025-01"].initial++;
  assert.throws(() => inspect(panels));
  panels["2025-01"].initial--;
  panels["2025-01"].shop = "extra";
  assert.throws(() => inspect(panels));
});

test("the missing first day stays unavailable and paired differences reconcile", () => {
  const result = JSON.parse(fs.readFileSync(out, "utf8"));
  assert.equal(result.digest, digest);
  assert.deepEqual(result.primary["2026-06"], { scope: "unavailable", initial: 0 });
  assert.equal(result.exploratory["2026-06"].start, 3);
  assert.equal(result.exploratory["2026-06"].counts.withGap, 10000);
  assert.equal(result.panels["2026-06"].counts[16], 0);
  for (const month of [
    result.primary["2025-01"],
    result.primary["2026-07"],
    result.exploratory["2026-06"],
  ]) {
    assert.equal(month.orders.length, 9);
    for (const runSet of month.orders) {
      for (const r of Object.values(runSet)) {
        for (const key of Object.keys(r.gain)) {
          assert.equal(r[key] - runSet.fresh[key], r.gain[key] - r.loss[key]);
        }
        assert.ok(r.checks <= 1400 && r.within <= month.counts.closed && r.one <= month.counts.one);
      }
    }
  }
  assert.deepEqual(result.primary["2025-01"].ranges.unseen.within.vsFresh, [0, 9, 0]);
  assert.deepEqual(result.primary["2026-07"].ranges.unseen.within.vsFresh, [9, 0, 0]);
});
