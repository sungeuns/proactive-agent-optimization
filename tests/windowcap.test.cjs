"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { read, build, edf, matching, worker, replay, out } = require("../optional/windowcap.cjs");

// Enumerate all feasible schedules including skipping a job, independently
// of the day-subset cut and deadline order used in the measurement.
function brute(masks, cap) {
  const free = [cap, cap, cap];
  function search(i) {
    if (i === masks.length) return 0;
    let best = search(i + 1);
    for (let d = 0; d < free.length; d++) {
      if (free[d] && masks[i] & (1 << d)) {
        free[d]--;
        best = Math.max(best, 1 + search(i + 1));
        free[d]++;
      }
    }
    return best;
  }
  return search(0);
}

test("EDF and the date-set bound match exhaustive schedules for all interval multisets up to six jobs", () => {
  const intervals = [];
  for (let start = 0; start < 3; start++)
    for (let end = start + 1; end <= 3; end++) intervals.push({ start, end });
  let cases = 0;
  function visit(jobs, from) {
    const masks = jobs.map(({ start, end }) => (1 << end) - (1 << start));
    for (const cap of [1, 2]) {
      const optimum = brute(masks, cap);
      const agenda = edf(jobs, 3, cap);
      assert.equal(matching(masks, 3, cap).max, optimum);
      assert.equal(agenda.flat().length, optimum);
      assert.equal(new Set(agenda.flat()).size, optimum);
      for (const [d, ids] of agenda.entries()) {
        assert.ok(ids.length <= cap && ids.every((id) => masks[id] & (1 << d)));
        assert.equal(
          ids.filter((id) => masks[id] === 1 << d).length,
          Math.min(cap, masks.filter((mask) => mask === 1 << d).length),
        );
      }
      cases++;
    }
    if (jobs.length < 6)
      for (let i = from; i < intervals.length; i++) visit([...jobs, intervals[i]], i);
  }
  visit([], 0);
  assert.equal(cases, 1848);
});

test("matching also works for disjoint dates, unobserved jobs and multiple slots", () => {
  for (let v = 0; v < 4096; v++) {
    const masks = [0, 3, 6, 9].map((k) => (v >> k) & 7);
    for (const cap of [1, 2]) assert.equal(matching(masks, 3, cap).max, brute(masks, cap));
  }
  assert.throws(() => matching([8], 3, 1));
  assert.throws(() => edf([{ start: 2, end: 2 }], 3, 1));
});

test("a missing observation never proves a return to registration price", () => {
  function pick(mode, observed) {
    const run = worker(3, mode, 1);
    assert.deepEqual(run({ seen: [1, 1, 1], lower: [1, 1, 0] }), [0]);
    assert.deepEqual(run({ seen: [1, observed, 1], lower: [0, 0, 0] }), []);
    return run({ seen: [1, 1, 1], lower: [0, 1, 1] });
  }
  assert.deepEqual(pick("fair", 0), [1]);
  assert.deepEqual(pick("fair", 1), [2]);
  assert.deepEqual(pick("fresh", 1), [1]);
  for (const mode of ["unseen", "firstSeen", "prefixFresh"]) {
    assert.deepEqual(pick(mode, 0), [2]);
    assert.deepEqual(pick(mode, 1), [2]);
  }
});

test("first observed lows get equal access after gaps and are not hidden by continuations", () => {
  function pick(mode) {
    const run = worker(3, mode, 1);
    run({ seen: [0, 1, 1], lower: [0, 0, 0] });
    return run({ seen: [1, 1, 1], lower: [1, 1, 1] });
  }
  for (const mode of ["fair", "firstSeen", "unseen", "fresh"]) assert.deepEqual(pick(mode), [0]);
  assert.deepEqual(pick("prefixFresh"), [1]);
});

test("practical policies ignore future returns and scoring labels", () => {
  function rows(late) {
    return [late, !late].map((flag) => ({
      seen: flag ? 3 : 1,
      lower: 1,
      down: 1,
      get start() {
        throw Error("future label");
      },
      get end() {
        throw Error("future label");
      },
      get closed() {
        throw Error("future label");
      },
    }));
  }
  for (const mode of [
    "round",
    "seen",
    "yesterday",
    "registration",
    "fresh",
    "prefix",
    "prefixFresh",
    "reserve",
    "fair",
    "firstSeen",
    "unseen",
  ]) {
    for (const late of [false, true])
      assert.deepEqual([...replay(rows(late), mode, 1).found], [0, -1]);
  }
  // Only the explicitly privileged sensitivity study can know which is ending.
  assert.deepEqual([...replay(rows(false), "registration", 1, true).found], [-1, 0]);
});

test("changed source provenance is rejected", () => {
  const input = JSON.parse(fs.readFileSync(require.resolve("../results/twin-queue.json"), "utf8"));
  input.panels["2025-07"].initial++;
  assert.throws(() => read(input));
});

test("rebuild both caps and compare paired gains and losses for every metric", () => {
  const rebuilt = build();
  assert.deepEqual(rebuilt, JSON.parse(fs.readFileSync(out, "utf8")));
  const { totals } = rebuilt;
  assert.deepEqual(totals.counts, {
    registered: 30000,
    lower: 10570,
    closed: 3003,
    one: 1015,
    nextReturn: 1406,
    gapFirst: 1553,
  });
  assert.deepEqual(totals[100].ceiling, {
    same: 2022,
    within: 2735,
    one: 1015,
    nextReturn: 1406,
    any: 4200,
  });
  const { fresh, prefixFresh, firstSeen, unseen } = totals[100].runs;
  assert.deepEqual([fresh.one, prefixFresh.one, firstSeen.one, unseen.one], [287, 435, 341, 341]);
  assert.equal(prefixFresh.nextReturn - prefixFresh.one, 38);
  assert.equal(firstSeen.nextReturn - firstSeen.one, 193);
  assert.equal(totals[1000].runs.registration.within, 3003);
  for (const result of [totals, ...Object.values(rebuilt.results)]) {
    for (const cap of [100, 1000]) {
      const { runs, sensitivity, endingOnly } = result[cap];
      for (const metrics of [...Object.values(runs), sensitivity, endingOnly]) {
        for (const k of Object.keys(metrics.gain))
          assert.equal(metrics[k] - runs.fresh[k], metrics.gain[k] - metrics.loss[k]);
        assert.ok(metrics.one <= metrics.nextReturn && metrics.gapSame <= metrics.gapAny);
        assert.ok(
          metrics.one <= metrics.same &&
            metrics.same <= metrics.within &&
            metrics.within <= metrics.any,
        );
        assert.ok(metrics.any <= metrics.checks - metrics.missing);
      }
    }
  }
});
