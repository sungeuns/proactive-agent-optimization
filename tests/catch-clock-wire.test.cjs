"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { gunzipSync } = require("node:zlib");
const fs = require("node:fs");
const path = require("node:path");
const reference = () =>
  JSON.parse(
    fs.readFileSync(
      path.join(__dirname, "../results/measured/catch-clock-wire.json"),
    ),
  );
const api = require("../optional/catch_clock_wire.cjs");
const { device, kind, visits, cuts, methods, groups, prepare, scope } = api;
const base = require("../tools/catch-share.js");
test("Frozen 100-run totals and per-delay costs agree across connection policies", () => {
  const doc = reference();
  api.audit(doc);
  const evidence = {
    patch: [157760, 356058, 38561, 261160],
    journal: [178603, 376905, 59791, 196315],
    entries: [162450, 360747, 43252, 317300],
    mixed: [129866, 328163, 14558, 188902],
    cursor: [135515, 333810, 20200, 130907],
  };
  for (const [g, group] of groups.entries())
    for (const method of methods) {
      const x = api.aggregate(doc, group, method);
      assert.deepEqual(x.counts, [3031, 9131, 0, method === "patch" ? 33 : 0]);
      assert.deepEqual(x.late, [
        [7, 0, 0, 0, 3024],
        [30, 0, 0, 0, 3001],
        [103, 0, 0, 11, 2917],
        [566, 0, 8, 32, 2425],
      ]);
      assert.equal(x.tls, evidence[method][g]);
      assert.equal(x.body, evidence[method][2]);
      if (!g) assert.equal(x.cpu, evidence[method][3]);
    }
});
test("Audit rejects edited timing costs, score, source, counter, or missing method", () => {
  for (const corrupt of [
    (d) => d.runs[0].costs[0][0]++,
    (d) => d.runs[0].counts[0][2]++,
    (d) => (d.sources["tools/catch-share.js"] = "bad"),
    (d) => d.runs[0].connections++,
    (d) => d.runs.splice(2, 1),
  ]) {
    const doc = reference();
    corrupt(doc);
    assert.throws(() => api.audit(doc));
  }
});
const unpack = (record) =>
  record.bytes === null ? null : JSON.parse(gunzipSync(record.bytes));
const data = (edits, items = [["item", 120]]) => ({
  items,
  edits,
  start: 0,
  wake: 1440,
});
function simulate(d, method) {
  const { cache } = prepare(d, method);
  const read = device(unpack(cache.get(d.start)));
  let last;
  return visits.map((delay, j) => {
    const now = d.wake + delay;
    const record = cache.get(now);
    const fresh = record.since !== null || !last || last.tag !== record.tag;
    last = record;
    return read(
      now,
      kind(method, j),
      fresh ? unpack(record) : null,
      record.since,
    );
  });
}
function cap5(panel) {
  return panel.map(
    ({ result }) =>
      result.find(([i, c]) => i === 0 && cuts[c] === 5)?.slice(2) ?? [],
  );
}
test("When the same price returns, the mixed client finds an unseen intervening rise", () => {
  const d = data([
    [1430, 0, 112],
    [1443, 0, 120],
    [1446, 0, 112],
  ]);
  const expected = [
    [112, 1430, false],
    [112, 1446, false],
    ...[0, 1, 2].map(() => [112, 1446, true]),
  ];
  for (const method of methods)
    if (method !== "patch")
      assert.deepEqual(cap5(simulate(d, method)), expected);
  assert.deepEqual(cap5(simulate(d, "patch"))[1], [112, null, true]);
});
test("A deeper drop in the same price episode should not cause another review", () => {
  const d = data([
    [1430, 0, 112],
    [1455, 0, 109],
  ]);
  for (const method of methods)
    assert.deepEqual(
      cap5(simulate(d, method))[1],
      method === "patch" ? [109, null, false] : [109, 1430, true],
    );
});
test("180 minute boundary is strict with a fresh packet, HTTP 304 or HTTP 204", () => {
  const d = data([[1276, 0, 113]]);
  for (const method of methods) {
    const result = cap5(simulate(d, method));
    assert.deepEqual(
      result.map((arr) => arr.length),
      [3, 3, 0, 0, 0],
    );
  }
});
test("Cursor intervals reject gaps, replays, invalid slots, future edits and a mixed starting board", () => {
  const d = data([
    [1420, 0, 113],
    [1442, 0, 121],
    [1455, 0, 99],
    [1456, 0, 112],
  ]);
  const { cache } = prepare(d, "mixed"),
    initial = unpack(cache.get(0));
  const a = unpack(cache.get(1440)),
    b = unpack(cache.get(1455)),
    c = unpack(cache.get(1456));
  const read = device(initial);
  assert.throws(() => read(1440, "since", null, 0));
  read(1440, "entries", a);
  assert.throws(() => read(1456, "since", c, 1455));
  assert.throws(() => read(1456, "since", null, 1455));
  assert.throws(() => read(1455, "since", b, 1));
  for (const bad of [
    [1455, 0, 67],
    [1455, 1, 110],
    [1456, 0, 71],
    [1400, 0, 89],
    [1455, 0, 10.5],
    [1455, -1, 8],
  ]) {
    const changed = structuredClone(b);
    changed[4].push(bad);
    assert.throws(() => read(1455, "since", changed, 1440));
  }
  const other = structuredClone(b);
  other[1] = other[1].toUpperCase();
  assert.throws(() => read(1455, "since", other, 1440));
  assert.deepEqual(read(1455, "since", b, 1440).values, [99]);
  assert.throws(() => read(1455, "since", b, 1440));
  assert.deepEqual(read(1456, "since", c, 1455).values, [112]);
});
test("Missing responses and cross-scope seed packets are rejected", () => {
  const d = data([[1441, 0, 130]]);
  const { cache } = prepare(d, "entries");
  const seed = unpack(cache.get(1440));
  const read = device(unpack(cache.get(0)));
  assert.throws(() => read(1440, "entries", null));
  assert.throws(() => read(1440, "patch", seed));
  assert.throws(() =>
    device(base.enroll(scope, 0, [["other", 120]]))(1440, "entries", seed),
  );
  assert.throws(() => device(base.enroll("foreign", 0, d.items)));
  read(1440, "entries", seed);
  assert.throws(() => read(1430, "entries", seed));
  assert.throws(() => read(1455, "patch", null));
});
test("Known simultaneous changes preserve slot ordering and isolated local price limits", () => {
  const d = data(
    [
      [1435, 0, 119],
      [1435, 1, 115],
      [1455, 0, 99],
      [1455, 1, 111],
    ],
    [
      ["A", 120],
      ["B", 120],
    ],
  );
  const mixed = simulate(d, "mixed");
  assert.deepEqual(mixed[1].values, [99, 111]);
  assert.deepEqual(
    mixed[1].result.filter((t) => cuts[t[1]] === 5),
    [
      [0, 3, 99, 1455, false],
      [1, 3, 111, 1435, true],
    ],
  );
  const { cache } = prepare(d, "mixed");
  const read = device(unpack(cache.get(0)));
  read(1440, "entries", unpack(cache.get(1440)));
  const swapped = unpack(cache.get(1455));
  swapped[4].reverse();
  assert.throws(() => read(1455, "since", swapped, 1440));
});
test("Future price edits do not enter responses before their public clock tick", () => {
  const d = data([
    [1435, 0, 114],
    [1456, 0, 119],
  ]);
  for (const method of methods) {
    const full = prepare(d, method).cache,
      trim = prepare(data(d.edits.slice(0, 1)), method).cache;
    for (const now of [0, 1440, 1455])
      assert.deepEqual(full.get(now), trim.get(now));
  }
});
test("A deterministic grid of price trajectories matches an independent reverse scan", () => {
  let seed = 777;
  const draw = (n) => (seed = (1664525 * seed + 1013904223) >>> 0) % n;
  for (let sample = 0; sample < 45; sample++) {
    const items = [
      ["A", 119],
      ["B", 124],
      ["C", 117],
    ];
    const edits = [],
      current = items.map(([, v]) => v);
    for (let t = 1120; t <= 1500; t++)
      for (let slot = 0; slot < items.length; slot++)
        if (draw(100) < 7) {
          const value = 94 + draw(34);
          if (current[slot] !== value) {
            edits.push([t, slot, value]);
            current[slot] = value;
          }
        }
    const d = data(edits, items),
      reference = [];
    for (const [j, delay] of visits.entries()) {
      const now = d.wake + delay,
        prev = j ? d.wake + visits[j - 1] : 0;
      const result = [],
        values = [];
      for (const [i, [, p]] of items.entries()) {
        const rows = [
          [0, i, p],
          ...edits.filter(([t, s]) => s === i && t <= now),
        ];
        values.push(rows.at(-1)[2]);
        for (const [c, cut] of cuts.entries()) {
          const cap = p - cut;
          let k = rows.length - 1;
          while (k >= 0 && rows[k][2] <= cap) k--;
          if (k < 0 || k === rows.length - 1) continue;
          const at = rows[k + 1][0];
          if (at > now - 180)
            result.push([i, c, rows.at(-1)[2], at, at <= prev]);
        }
      }
      reference.push({ result, values });
    }
    for (const method of methods)
      if (method !== "patch") assert.deepEqual(simulate(d, method), reference);
  }
});
