"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { create } = require("../tools/catch-share-index.js");
const { publish, read } = require("../tools/catch-cross.js");
const {
  assess,
  run,
  intervals,
  check,
  begin,
  modes,
  DAY,
  SPAN,
  sample,
} = require("../optional/catch_share_index.cjs");
const recorded = require("../results/measured/catch-share-index.json");
const key = "AU:test1:ULP";
test("Price expiry follows the departure time, not the initial publication", () => {
  const idx = create(key, [
    [0, 200],
    [9900, 170],
    [9920, 150],
    [9924, 140],
  ]);
  assert.equal(idx.nextExpiry(), 10080);
  assert.equal(idx.at(10079).high, 200);
  assert.equal(idx.size(), 4);
  assert.equal(idx.at(10080).high, 170);
  assert.equal(idx.nextExpiry(), 10100);
  assert.equal(idx.at(10103).high, 150);
  assert.equal(idx.nextExpiry(), 10104);
  assert.equal(idx.at(10104).high, 140);
  assert.equal(idx.nextExpiry(), null);
  assert.equal(idx.size(), 1);
});
test("Later higher prices cancel pending expiries and repeats do not extend closed peaks", () => {
  const idx = create(key, [
    [0, 200],
    [900, 135],
    [920, 125],
    [940, 115],
  ]);
  assert.equal(idx.nextExpiry(), 1080);
  assert.equal(idx.size(), 4);
  idx.push(960, 145);
  assert.equal(idx.size(), 2);
  assert.equal(idx.nextExpiry(), 1080);
  idx.push(1000, 145);
  assert.equal(idx.nextExpiry(), 1080);
  idx.push(1050, 200);
  assert.equal(idx.nextExpiry(), null);
  idx.push(1060, 135);
  assert.equal(idx.nextExpiry(), 1240);
  assert.equal(idx.at(1080).high, 200);
  idx.push(1240, 145);
  assert.equal(idx.at(1240).high, 145);
});
test("Current and high are detached from the caller and prior responses", () => {
  const rows = [
    [0, 500],
    [60, 400],
    [180, 300],
  ];
  const idx = create(key, rows);
  const packet = idx.at(180);
  assert.deepEqual(packet, publish(key, rows, 180));
  assert.equal(read(packet, key, 0, 300, 180), "review");
  assert.equal(read(packet, key, 0, 300, 181), "refresh");
  rows[0][1] = 99;
  rows.pop();
  packet.total = 77;
  packet.high = 77;
  assert.equal(idx.at(180).high, 500);
  assert.equal(idx.at(190).total, 300);
  assert.equal(idx.at(240).high, 400);
  assert.equal(idx.at(360).high, 300);
});
test("Clocks and input boundaries fail before mutating the stream", () => {
  const rows = [
    [4, 950],
    [186, 920],
  ];
  const idx = create(key, rows);
  assert.throws(() => idx.at(185));
  assert.throws(() => idx.at(1e12 + 1));
  const before = idx.at(230);
  for (const bad of [
    null,
    NaN,
    Infinity,
    "6",
    187,
    230,
    229,
    -1,
    231.5,
    1e12 + 1,
  ])
    assert.throws(() => idx.push(bad, 40));
  for (const bad of [
    NaN,
    null,
    Infinity,
    undefined,
    "6",
    -1e12 - 1,
    1e12 + 1,
    50.05,
  ])
    assert.throws(() => idx.push(600, bad));
  assert.throws(() => idx.at(229));
  assert.deepEqual(idx.at(230), before);
  idx.push(231, 930);
  assert.equal(idx.at(231).high, 950);
  for (const scope of [null, "", {}, 0, "x".repeat(97), " with spaces"])
    assert.throws(() => create(scope, rows));
  for (const initial of [
    null,
    [],
    [[]],
    [[0, 12, 1]],
    [
      [0, 1],
      [0, 2],
    ],
    [
      [0, 1],
      [2, 4],
      [1, 2],
    ],
    [[0, "1"]],
    Array(50001),
  ])
    assert.throws(() => create(key, initial));
  for (const m of [-1, 0, 1.5, 525601, null])
    assert.throws(() => create(key, rows, m));
  const afterGap = create(key, [[800, 1100]]);
  assert.throws(() => afterGap.at(979));
  assert.equal(afterGap.at(980).high, 1100);
});
test("All seven-point histories and multiple window lengths match the reference", () => {
  let comparisons = 0;
  for (let n = 0; n < 3 ** 7; n++) {
    const rows = [0, 10, 11, 13, 17, 19, 23].map((stamp, j) => [
      stamp,
      (Math.floor(n / 3 ** j) % 3) - 1,
    ]);
    for (const window of [1, 4, 10]) {
      const state = create(key, rows.slice(0, 1), window);
      const seen = [rows[0]];
      for (let t = 1; t <= 34; t++) {
        if (rows[seen.length]?.[0] === t) {
          state.push(...rows[seen.length]);
          seen.push(rows[seen.length]);
        }
        if (t < window) continue;
        const actual = state.at(t);
        assert.deepEqual(actual, publish(key, seen, t, window));
        assert.ok(state.size() <= window + 1);
        const until = state.nextExpiry();
        if (until !== null) {
          assert.ok(until > t);
          assert.equal(publish(key, seen, until - 1, window).high, actual.high);
          assert.ok(publish(key, seen, until, window).high < actual.high);
        } else {
          assert.equal(actual.high, actual.total);
        }
        comparisons++;
      }
    }
  }
  assert.equal(comparisons, 196830);
});
test("Signed zero, exact numeric bounds and final clock minute", () => {
  const rows = [
    [0, -1e12],
    [10, 0],
    [11, -0],
  ];
  const idx = create(key, rows, 10);
  for (const t of [11, 20, 21])
    assert.deepEqual(idx.at(t), publish(key, rows, t, 10));
  idx.push(1e12 - 1, 1e12);
  idx.push(1e12, -1e12);
  assert.equal(idx.nextExpiry(), null);
  assert.equal(idx.at(1e12).high, 1e12);
});
test("Long streams retain at most one price per minute of the active window and the current amount", () => {
  const idx = create(key, [[0, 60000]]);
  for (let t = 1; t < 60000; t++) {
    idx.push(t, 60000 - t);
    assert.equal(idx.size(), Math.min(t + 1, 181));
    if (t >= 180) assert.equal(idx.at(t).high, 60000 - t + 180);
  }
  assert.equal(idx.at(60179).high, 1);
  assert.equal(idx.size(), 1);
});
test("Gaps, 31-day boundary, left-edge clipping and warm-up", () => {
  const span = 31 * DAY;
  const sites = [
    [
      1,
      [
        [-600, 100],
        [span - 600, 90],
        [span - 500, null],
        [span - 460, 180],
        [span + 10, 150],
        [2 * span + 11, 100],
      ],
    ],
  ];
  const ranges = intervals(sites, begin, 2 * span + 300);
  assert.equal(ranges.active, 1);
  assert.deepEqual(
    ranges.segments.map(({ start, until, rows }) => [start, until, rows[0]]),
    [
      [begin, span - 500, [begin - SPAN, 100]],
      [span - 280, 2 * span + 10, [span - 460, 180]],
      [2 * span + 191, 2 * span + 300, [2 * span + 11, 100]],
    ],
  );
  assert.equal(
    new Date(Date.UTC(2025, 0, 1) + (sample + 600) * 60000).toISOString(),
    "2025-10-15T00:00:00.000Z",
  );
});
test("A change-only publisher becomes stale exactly when the peak expires", () => {
  const testSites = [
    [
      1,
      [
        [begin - SPAN, 110],
        [begin + 10, 99],
        [begin + 240, null],
      ],
    ],
  ];
  const out = assess(testSites);
  assert.equal(out.minutes, 240);
  assert.equal(out.highOnly, 1);
  assert.equal(out.stale, 50);
  assert.equal(out.writes, 3);
  const data = intervals(testSites, begin, begin + 240).segments;
  for (const m of modes) {
    const out = run(data, m);
    assert.equal(out.minutes, 240);
    assert.equal(out.totals, 110 * 10 + 99 * 230);
    assert.equal(out.highs, 110 * 190 + 99 * 50);
    assert.equal(out.writes, 3);
  }
});
test("Sparse and dense event schedules match an independent minute expansion", () => {
  for (let k = 1; k <= 45; k++) {
    const rows = [];
    for (let i = 0; i < 1440 + SPAN; i += k)
      rows.push([i + begin - SPAN, (i * i + 17 * i) % 23]);
    const segments = intervals([[1, rows]], begin, begin + 1440).segments;
    const direct = [];
    for (const [t, v] of rows) direct.push(...Array(k).fill(v));
    const expected = { minutes: 1440, writes: 0, totals: 0, highs: 0 };
    let p, h;
    for (let j = SPAN; j < 1440 + SPAN; j++) {
      const high = Math.max(...direct.slice(j - SPAN, j + 1));
      if (p !== direct[j] || h !== high) expected.writes++;
      p = direct[j];
      h = high;
      expected.totals += p;
      expected.highs += h;
    }
    for (const m of modes) {
      const { reads, ...actual } = run(segments, m);
      assert.ok(reads >= actual.writes && reads <= 1440);
      assert.deepEqual(actual, expected);
    }
  }
});
test("Recorded reference checks source, cost and count consistency", () => {
  check(recorded);
  for (const change of [
    (doc) => (doc.sources["tools/catch-share-index.js"] = "bad"),
    (doc) => doc.data.Unleaded.all.highOnly++,
    (doc) => doc.data.Diesel.sample.counts.minuteScan.highs++,
    (doc) => doc.timing.Diesel.expiryScan.pop(),
  ]) {
    const copy = structuredClone(recorded);
    change(copy);
    assert.throws(() => check(copy));
  }
});
// Optional independent minute expansion. Fixed limits are post hoc diagnostics.
function expanded() {
  const path = require("node:path");
  const child = require("node:child_process").spawnSync(
    "python3",
    [
      "-B",
      "-c",
      `
import json
from collections import Counter
from optional import catch_cross as c
c.read()
print(json.dumps({f:[c.timeline(s,Counter()) for s in items.values()] for f,items in c.group()[1].items()},separators=(',',':')))
`,
    ],
    {
      cwd: path.resolve(__dirname, ".."),
      encoding: "utf8",
      maxBuffer: 20_000_000,
    },
  );
  assert.equal(child.status, 0, child.stderr);
  const groups = JSON.parse(child.stdout),
    out = {};
  const from = 31 * 1440 - 600,
    stop = 334 * 1440 - 600,
    W = 181;
  const base = from - 180;
  const values = new Int16Array(stop - base),
    right = new Int16Array(stop - base);
  for (const fuel of ["Unleaded", "Diesel"]) {
    let minutes = 0,
      stale = 0,
      writes = 0,
      startCount = 0,
      current = 0;
    let true180 = 0,
      false180 = 0,
      true200 = 0,
      false200 = 0;
    for (const rows of groups[fuel]) {
      values.fill(0);
      for (let i = 0; i < rows.length; i++) {
        const [at, v] = rows[i];
        if (v === null || at >= stop) continue;
        const to = Math.min(rows[i + 1]?.[0] ?? stop, stop, at + 31 * 1440);
        if (to > base) values.fill(v, Math.max(0, at - base), to - base);
      }
      // A 181-minute rolling window is one block suffix plus a block prefix.
      let max = 0;
      for (let j = values.length - 1; j >= 0; j--) {
        if ((j + 1) % W === 0) max = 0;
        max = Math.max(max, values[j]);
        right[j] = max;
      }
      let lastGap = -1,
        previous = 0,
        lastHigh = 0,
        stored = 0;
      for (let j = 0; j < values.length; j++) {
        const p = values[j];
        if (j % W === 0) max = 0;
        max = Math.max(max, p);
        if (p === 0) lastGap = j;
        if (j - lastGap < W) {
          previous = 0;
          continue;
        }
        const h = Math.max(right[j - W + 1], max);
        if (previous !== p) {
          if (!previous) startCount++;
          else current++;
          stored = h;
        }
        if (previous !== p || lastHigh !== h) writes++;
        if (stored !== h) stale++;
        if (stored < h)
          throw new Error("Unexpected increase inside a constant run");
        if (p <= 1800) {
          if (h > 1800) true180++;
          else if (stored > 1800) false180++;
        }
        if (p <= 2000) {
          if (h > 2000) true200++;
          else if (stored > 2000) false200++;
        }
        lastHigh = h;
        previous = p;
        minutes++;
      }
    }
    out[fuel] = {
      minutes,
      stale,
      writes,
      starts: startCount,
      current,
      true180,
      false180,
      true200,
      false200,
    };
  }
  return out;
}

if (process.env.CATCH_SHARE_ALL_MINUTES === "1") {
  test("Every available Queensland site-minute agrees with the interval replay", () => {
    const table = expanded();
    assert.deepEqual(table, {
      Unleaded: {
        minutes: 577605103,
        stale: 327472709,
        writes: 161770,
        starts: 4099,
        current: 91444,
        true180: 966051,
        false180: 39187965,
        true200: 598984,
        false200: 15828784,
      },
      Diesel: {
        minutes: 332789756,
        stale: 153084581,
        writes: 35054,
        starts: 3338,
        current: 21281,
        true180: 223590,
        false180: 22057118,
        true200: 47815,
        false200: 4865663,
      },
    });
    for (const [fuel, d] of Object.entries(table)) {
      const all = recorded.data[fuel].all;
      for (const key of ["minutes", "writes", "current", "stale", "starts"])
        assert.equal(all[key], d[key]);
    }
    console.log(table);
  });
}
