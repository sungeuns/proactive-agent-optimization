"use strict";
// Offline checks only. The capture adapter is always injected.
const test = require("node:test");
const assert = require("node:assert/strict");
const { recorder, parseTrace, project, audit, thin } = require("../tools/patrol.cjs");
const { settings, sample } = require("../tools/patrol_capture.cjs");

const stock = () => ({
  items: [
    ["PRIVATE-1", "9700", "11000", true],
    ["PRIVATE-2", "9699", "11000", false],
    ["PRIVATE-3", null, null, true],
  ],
  zones: { "04524": [400, 11, 9700], default: [300, 201, 9701] },
});
const start = 1800000000017;

test("Patrol recorder removes absolute times and identifiers and handles class and free minimum independently", () => {
  const log = recorder(),
    x = stock();
  assert.throws(() => log.finish());
  log.push([start, start + 3, x]);
  assert.throws(() => log.finish());
  x.items[0][1] = "9699";
  x.items[1][1] = "9701";
  x.items[2] = ["PRIVATE-3", "9700", "11000", false];
  log.push([start + 4, start + 21, x]);
  const trace = log.finish();
  assert.deepEqual(trace, [
    "patrol-1",
    [
      [0, 3, [[9700, 0, 201], [9699, 400, 300], null]],
      [
        4,
        21,
        [
          [9699, 11, 201],
          [9701, 0, 0],
          [9700, 0, 300],
        ],
      ],
    ],
  ]);
  assert.deepEqual(project(trace, "special"), [
    [[9700, 0], [9699, 400], null],
    [
      [9699, 11],
      [9701, 0],
      [9700, 0],
    ],
  ]);
  assert.deepEqual(project(trace, "default"), [
    [[9700, 201], [9699, 300], null],
    [
      [9699, 201],
      [9701, 0],
      [9700, 300],
    ],
  ]);
  const body = JSON.stringify(trace);
  assert.doesNotMatch(body, /PRIVATE|04524|1800000000017|11000/);
  assert.deepEqual(parseTrace(body + "\n"), trace);
  trace[1][0][2][0][1] = 123;
  assert.deepEqual(log.finish(), JSON.parse(body));
});

test("Patrol recording requires a stable catalog, exact region, strict observation order and one day at most", () => {
  const log = recorder();
  log.push([100, 102, stock()]);
  for (const times of [
    [100, 103],
    [102, 105],
    [104, 103],
    [104, 86400101],
    [104.5, 105],
    [104, Infinity],
  ]) {
    assert.throws(() => log.push([...times, stock()]));
  }
  for (const edit of [
    (x) => x.items.reverse(),
    (x) => x.items.pop(),
    (x) => (x.items[0][0] = "OTHER"),
    (x) => (x.items[1][0] = "private-1"),
    (x) => (x.zones = { default: [0, 0, 0], 63122: [1, 1, 1] }),
    (x) => (x.items[0][2] = null),
    (x) => (x.zones.default[1] = 999999999999),
    (x) => (x.extra = true),
  ]) {
    const x = stock();
    edit(x);
    assert.throws(() => log.push([103, 104, x]));
  }
  const y = stock();
  y.zones.default[1] = 202;
  log.push([103, 86400100, y]);
  assert.deepEqual(log.finish()[1][1].slice(0, 2), [3, 86400000]);
});

test("Patrol trace boundaries accept 288 observations of 100 items and reject extra or malformed cells", () => {
  const input = stock();
  input.items = Array.from({ length: 100 }, (_, i) => ["P" + i, "9700", "11000", false]);
  const log = recorder();
  for (let t = 0; t < 288; t++) log.push([t, t, input]);
  assert.throws(() => log.push([288, 288, input]));
  const trace = log.finish();
  assert.equal(project(parseTrace(JSON.stringify(trace)), "special").length, 288);
  assert.throws(() => project(trace, "04524"));
  input.items.push(["extra", "9700", "11000", true]);
  assert.throws(() => recorder().push([0, 0, input]));
  const ok = [
    "patrol-1",
    [
      [0, 0, [[1, 0, 0]]],
      [1, 1, [null]],
    ],
  ];
  for (const edit of [
    (x) => (x[0] = "other"),
    (x) => x[1].pop(),
    (x) => (x[1][0][0] = 1),
    (x) => (x[1][1][0] = 0),
    (x) => (x[1][1][1] = 86400001),
    (x) => x[1][1][2].push(null),
    (x) => (x[1][1][2][0] = "?"),
    (x) => (x[1][0][2][0] = [1, null, 0]),
    (x) => (x[1][0][2][0] = [1, 0, 0, 1]),
    (x) => (x[1][0][2][0] = [1, 0, 999999999999]),
  ]) {
    const bad = structuredClone(ok);
    edit(bad);
    assert.throws(() => parseTrace(JSON.stringify(bad)));
  }
  const raw = JSON.stringify(ok);
  for (const bad of [
    null,
    raw + raw,
    raw.replace("[1,0,0]", "[1.0,0,0]"),
    raw.replace("[0,0,", "[-0,0,"),
    " ".repeat(1400001),
  ]) {
    assert.throws(() => parseTrace(bad));
  }
});

const matrix = (tracks) => tracks[0].map((_, i) => tracks.map((track) => track[i]));
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const fits = (q, b) => q !== null && q[0] + q[1] <= b;
function category(track, step) {
  if (step === -1) return "never";
  if (step === 0) return "start";
  const old = track[step - 1],
    current = track[step];
  if (!old) return "listed";
  if (old[0] === current[0]) return "shipping";
  return old[1] === current[1] ? "unit" : "both";
}

// Enumerate each possible budget instead of deriving a formula from prior minima.
function bands(track) {
  const table = new Map();
  for (let b = 1; b <= 6; b++) {
    const step = track.findIndex((q) => fits(q, b));
    if (category(track, step) !== "shipping") continue;
    if (!table.has(step)) table.set(step, []);
    table.get(step).push(b);
  }
  return [...table]
    .sort(([a], [b]) => a - b)
    .map(([i, bs]) => [i, Math.min(...bs), Math.max(...bs)]);
}

function reference(track, b) {
  const hits = track.map((q) => fits(q, b));
  const first = hits.indexOf(true);
  const starts = hits.filter((v, i) => v && !hits[i - 1]).length;
  const exits = hits.filter((v, i) => !v && hits[i - 1]).length;
  const probes = track.flatMap((q, i) => (q && q[0] <= b && q[0] !== track[i - 1]?.[0] ? [i] : []));
  const success = probes.findIndex((i) => hits[i]);
  const checks = success < 0 ? probes.length : success + 1;
  return {
    first,
    kind: category(track, first),
    exits,
    repeat: Math.max(0, starts - 1),
    hits,
    checks,
    once: probes.length > 0 ? (hits[probes[0]] ? probes[0] : -1) : -1,
    later: probes[success] ?? -1,
  };
}

test("Patrol enumerates all 1,296 four-step stock and price histories against six budgets and all short sampling phases", () => {
  const states = [null, [1, 0], [1, 3], [2, 2], [3, 0], [3, 2]];
  const tracks = Array.from({ length: 6 ** 4 }, (_, n) =>
    Array.from({ length: 4 }, (_, i) => states[Math.floor(n / 6 ** i) % 6]),
  );
  const ranges = tracks.map(bands);
  const frames = matrix(tracks);
  for (let b = 1; b <= 6; b++) {
    const result = audit(frames, b);
    const refs = tracks.map((track) => reference(track, b));
    const count = (fn) => refs.filter(fn).length;
    const ready = count((r) => r.first >= 0);
    const tally = { start: 0, listed: 0, shipping: 0, unit: 0, both: 0, never: 0, unknown: 0 };
    refs.forEach((r, i) => {
      tally[r.kind]++;
      const row = result.items[i];
      assert.equal(row.id, i + 1);
      for (const key of ["first", "later", "kind", "exits", "repeat", "checks"])
        assert.equal(row[key], r[key]);
      assert.deepEqual(row.bands, ranges[i]);
      const band = ranges[i].find(([, lo, hi]) => lo <= b && b <= hi);
      assert.deepEqual(row.band, band ? band.slice(1) : null);
    });
    const fixed = frames.map((frame, step) => ({
      step,
      checks: frame.filter((q) => q && q[0] <= b).length,
      found: frame.filter((q) => fits(q, b)).length,
      timely: count((r) => r.first === step),
    }));
    assert.deepEqual(result.fixed, fixed);
    assert.deepEqual(result.summary, {
      steps: 4,
      size: tracks.length,
      known: tracks.length,
      firsts: ready,
      tally,
      exits: sum(refs.map((r) => r.exits)),
      repeat: sum(refs.map((r) => r.repeat)),
      anyBudget: ranges.filter((xs) => xs.length).length,
      once: {
        checks: count((r) => r.checks > 0),
        found: count((r) => r.once >= 0),
        timely: count((r) => r.once >= 0 && r.once === r.first),
      },
      changes: {
        checks: sum(refs.map((r) => r.checks)),
        found: count((r) => r.later >= 0),
        timely: count((r) => r.later >= 0 && r.first === r.later),
      },
      complete: { checks: ready, found: ready, timely: ready },
      best: fixed.toSorted((x, y) => y.found - x.found)[0],
    });
    for (const stride of [1, 2, 3, 4, 8])
      for (let phase = 0; phase < Math.min(stride, 4); phase++) {
        const sampled = refs.map((r) => r.hits.findIndex((v, i) => v && i % stride === phase));
        assert.deepEqual(thin(result, b, stride, phase), {
          found: sampled.filter((v) => v !== -1).length,
          timely: sampled.filter((v, i) => v !== -1 && v === refs[i].first).length,
        });
      }
  }
});

test("Patrol first-entry intervals respect older minima, reentry and exact cents across long gaps", () => {
  const track = [
    [1800, 300],
    [1800, 500],
    [1800, 250],
    [1800, 300],
    [1800, 0],
    null,
    [1800, 0],
    [1700, 0],
  ];
  const r = audit(matrix([track]), 2050);
  const [item] = r.items;
  assert.deepEqual(item.bands, [
    [2, 2050, 2099],
    [4, 1800, 2049],
  ]);
  assert.deepEqual(item.band, [2050, 2099]);
  assert.deepEqual([item.first, item.exits, item.repeat, item.later], [2, 2, 2, 6]);
  assert.deepEqual(r.summary.once, { checks: 1, found: 0, timely: 0 });
  assert.deepEqual(r.summary.changes, { checks: 2, found: 1, timely: 0 });
  assert.deepEqual(r.summary.complete, { checks: 1, found: 1, timely: 1 });
  assert.deepEqual(thin(r, 2050, 4, 0), { found: 1, timely: 0 });
  assert.deepEqual(thin(r, 2050, 4, 1), { found: 0, timely: 0 });
  for (const [b, kind] of [
    [1699, "never"],
    [1700, "unit"],
    [1799, "unit"],
    [1800, "shipping"],
    [2099, "shipping"],
    [2100, "start"],
  ]) {
    assert.equal(audit(matrix([track]), b).items[0].kind, kind);
  }
});

test("Patrol missing fees and explicitly unknown stock exclude the full product without removing known stockouts", () => {
  const inputs = matrix([
    [[1, 0], "?", [1, 0]],
    [[1, null], null, [1, 0]],
    [null, null, [1, 0]],
    [null, null, null],
  ]);
  const r = audit(inputs, 1);
  assert.deepEqual(r.summary.tally, {
    start: 0,
    unit: 0,
    shipping: 0,
    both: 0,
    listed: 1,
    never: 1,
    unknown: 2,
  });
  assert.equal(r.summary.known, 2);
  assert.equal(r.summary.firsts, 1);
  assert.deepEqual(r.summary.best, { step: 2, checks: 1, found: 1, timely: 1 });
  assert.deepEqual(thin(r, 1, 2, 0), { found: 1, timely: 1 });
  assert.deepEqual(thin(r, 1, 2, 1), { found: 0, timely: 0 });
  assert.equal(audit([["?"], [[1, 0]]], 1).summary.known, 0);
});

test("Patrol feed and sampling validation rejects ambiguous data and uses the full-history budget", () => {
  const frames = [[[1, 0]], [[2, 0]]];
  const r = audit(frames, 2);
  for (const b of [0, -1, 1.5, "1", 1e12, NaN]) assert.throws(() => audit(frames, b));
  for (const q of [
    "unknown",
    undefined,
    [0, 0],
    [1, -0],
    [1, -1],
    [1, "0"],
    [1, 1, 0],
    [1, 999999999999],
    [1.2, null],
  ]) {
    assert.throws(() => audit([frames[0], [q]], 2));
  }
  for (const invalid of [
    [],
    [[]],
    [[null], []],
    [[null], [null, null]],
    Array(289).fill([null]),
    Array(2).fill(Array(2001).fill(null)),
    Array(33).fill(Array(2000).fill(null)),
  ]) {
    assert.throws(() => audit(invalid, 2));
  }
  assert.equal(audit(Array(32).fill(Array(2000).fill(null)), 1).summary.size, 2000);
  for (const args of [
    [1, 1, 0],
    [2, 0, 0],
    [2, 2, 2],
    [2, 3, 2],
    [2, 1, -1],
    [2, 1.1, 0],
    [2, 1, -0],
  ])
    assert.throws(() => thin(r, ...args));
});

const cli = ["sample", "--allow-local", "/sandbox/site", "1,3,5"];
test("Patrol CLI requires one approved absolute staging path, ordered IDs and a feasible cadence", () => {
  assert.deepEqual(settings(cli), { mode: "sample", site: "/sandbox/site", ids: [1, 3, 5] });
  const watch = [...cli.with(0, "watch"), "288", "1"];
  assert.deepEqual(settings(watch), {
    mode: "watch",
    site: "/sandbox/site",
    ids: [1, 3, 5],
    scans: 288,
    pause: 1000,
  });
  assert.equal(settings([...watch.slice(0, 4), "2", "43200"]).pause, 43200000);
  for (const bad of [
    cli.slice(0, 3),
    [...cli, "extra"],
    cli.with(0, "read"),
    cli.with(1, "--allow"),
    cli.with(2, "/"),
    cli.with(2, "relative"),
    ...[
      "0",
      "1,2,1",
      "1,1",
      "01",
      "2,",
      "1, 2",
      "9007199254740992",
      Array.from({ length: 101 }, (_, i) => i + 1).join(","),
    ].map((v) => cli.with(3, v)),
    watch.with(4, "1"),
    watch.with(4, "289"),
    watch.with(5, "0"),
    watch.with(5, "43201"),
    watch.with(5, "302"),
    watch.with(4, "3").with(5, "43200"),
  ]) {
    assert.throws(() => settings(bad));
  }
});

test("Patrol samples call only the injected reader and check approval scope and cancellation before returning", async () => {
  const cfg = settings(cli),
    ctrl = new AbortController();
  const x = stock();
  let calls = 0;
  const [start, finish, raw] = await sample(cfg, ctrl.signal, (site, ids, signal) => {
    calls++;
    assert.equal(site, cfg.site);
    assert.deepEqual(ids, [1, 3, 5]);
    assert.equal(signal, ctrl.signal);
    return x;
  });
  assert.equal(calls, 1);
  assert(finish >= start);
  assert.deepEqual(raw, x);
  await assert.rejects(sample(cfg, ctrl.signal, () => ({ ...x, items: x.items.slice(1) })));
  await assert.rejects(sample(cfg, ctrl.signal, () => ({ ...x, zones: {} })));
  await assert.rejects(
    sample(cfg, ctrl.signal, () => {
      ctrl.abort();
      return x;
    }),
    { name: "AbortError" },
  );
  await assert.rejects(
    sample(cfg, ctrl.signal, () => {
      calls++;
      return x;
    }),
    { name: "AbortError" },
  );
  assert.equal(calls, 1);
});
