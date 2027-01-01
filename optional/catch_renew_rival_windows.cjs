/* Compare the kit with original lab outcomes and a deterministic grid stress test.
   Fixed, aligned sample periods, two complete stores, no private promotions.
   The marketplace knows the fixed roster. The client saved the starting total. */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const api = require("../tools/offerwatch_renew_rival_windows.js");
const review = require("../tools/offerwatch_renew_rival_audit.js");
const dir = path.join(__dirname, "../results/measured");
const out = path.join(dir, "catch-renew-rival-windows.json");
const options = { approved: "A:X,B:Y", skew: 0 };
function csv(panels) {
  return [
    review.header,
    ...panels.flatMap((rows, j) =>
      rows.map((row) => (j ? "B,Y," : "A,X,") + row.join(",")),
    ),
  ].join("\n");
}
function measured() {
  const trials = JSON.parse(
    fs.readFileSync(path.join(dir, "catch-renew-rival.json"), "utf8"),
  ).events;
  let tested = 0,
    hits = 0;
  for (const e of trials) {
    if (!/^[AB]+$/.test(e.case)) continue;
    const o = {
      ...options,
      minimum: 100,
      start: e.registered,
      end: e.through - 1,
    };
    const now = e.periods.map((p) => p.at(-1)[2]);
    const doc = api.publish(csv(e.periods), o);
    for (const cap of [99000, 100000, 101000]) {
      const hit = api.qualifies(doc, { ...o, cap }, 99000, now);
      const rows = e.lanes.filter((r) => r.policy === "all" && r.cap === cap);
      assert(rows.length > 0);
      for (const r of rows) {
        assert.equal(hit, r.expected);
        assert.equal(r.state, hit ? "shown" : "empty");
        tested++;
        hits += Number(hit);
      }
    }
  }
  assert.equal(tested, 96);
  return { tested, hits };
}
function pack(values) {
  const bytes = [];
  for (const v of values) {
    assert(Number.isSafeInteger(v));
    let n = v < 0 ? -2 * v - 1 : 2 * v;
    while (n >= 128) {
      bytes.push(128 + (n % 128));
      n = Math.floor(n / 128);
    }
    bytes.push(n);
  }
  return Buffer.from(bytes);
}
function unpack(bytes) {
  const out = [];
  let n = 0,
    weight = 1;
  for (const b of bytes) {
    n += (b % 128) * weight;
    if (b >= 128) weight *= 128;
    else {
      out.push(n % 2 ? -(n + 1) / 2 : n / 2);
      n = 0;
      weight = 1;
    }
  }
  assert.equal(weight, 1);
  return out;
}
function series(values) {
  // Starting at the known current price, encode every backward difference,
  // equal difference runs, nonzero changes with distances, or second differences.
  let prev = values.at(-1),
    lastD = 0,
    skip = 0;
  const dense = [],
    slope = [],
    sparse = [],
    second = [];
  for (let i = values.length - 2; i >= 0; i--) {
    const d = values[i] - prev;
    dense.push(d);
    if (slope.length && slope.at(-1) === d) slope[slope.length - 2]++;
    else slope.push(1, d);
    skip++;
    if (d) {
      sparse.push(skip, d);
      skip = 0;
    }
    second.push(d - lastD);
    lastD = d;
    prev = values[i];
  }
  const variants = [dense, slope, sparse, second].map(pack);
  for (const [kind, bytes] of variants.entries()) {
    const v = unpack(bytes);
    let restored = [];
    if (kind === 0) restored = v;
    if (kind === 1)
      for (let i = 0; i < v.length; i += 2)
        restored.push(...Array(v[i]).fill(v[i + 1]));
    if (kind === 2) {
      for (let i = 0; i < v.length; i += 2)
        restored.push(...Array(v[i] - 1).fill(0), v[i + 1]);
      restored.push(...Array(dense.length - restored.length).fill(0));
    }
    if (kind === 3)
      for (const dx of v) restored.push(dx + (restored.at(-1) || 0));
    assert.deepEqual(restored, dense);
  }
  return [...variants.entries()].sort((a, b) => a[1].length - b[1].length)[0];
}
function packet(doc, kind, body) {
  const head = Buffer.alloc(28);
  head.writeUInt8(1, 0);
  head.writeUInt8(kind, 1);
  head.writeBigUInt64BE(1n, 2); // Pre-agreed public roster and shipping zone.
  head.writeUInt32BE(doc.end, 10);
  head.writeUInt16BE(doc.minimum, 14);
  head.writeUInt16BE(doc.skew, 16);
  head.writeUInt16BE(doc.end - 1, 18);
  head.writeUInt32BE(doc.now[0], 20);
  head.writeUInt32BE(doc.now[1], 24);
  const buf = Buffer.concat([head, body]);
  assert.equal(buf.readUInt8(1), kind);
  assert.deepEqual(buf.subarray(28), body);
  if (kind === 4) {
    let t = buf.readUInt32BE(10),
      v = Math.min(buf.readUInt32BE(20), buf.readUInt32BE(24));
    const a = unpack(buf.subarray(28)),
      points = [];
    for (let i = 0; i < a.length; i += 2) {
      t -= a[i];
      v += a[i + 1];
      points.unshift([t, v]);
    }
    assert.deepEqual(points, doc.peaks);
  }
  return buf;
}
function sample(kind, n, seed = 0x7915) {
  function noise() {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return (seed >>> 8) % 20001;
  }
  const values = [0, 1].map((j) =>
    Array.from({ length: n + 1 }, (_, i) => {
      if (kind === "constant") return 99000 + 1000 * j;
      if (kind === "switch") return 99000 + 2000 * ((i + j) % 2);
      if (kind === "step")
        return 99000 + 1000 * j + (i >= n / 2 && i < n ? 2500 : 0);
      if (kind === "fall") return 99000 + 1000 * j + n - i;
      if (kind === "noise") return 90000 + noise();
      throw Error(kind);
    }),
  );
  const m = values[0].map((p, i) => Math.min(p, values[1][i]));
  const panels = values.map((v) => v.map((x, i) => [i + 1, i + 2, x]));
  const o = { ...options, minimum: 3, end: n + 1 };
  const doc = api.publish(csv(panels), o);
  assert.deepEqual(
    doc.now,
    values.map((v) => v.at(-1)),
  );
  // Each of these numbers is a possible cap boundary for a candidate.
  let top = m.at(-1),
    until = n + 1;
  const expected = [];
  for (let t = n + 1; t > o.minimum; t--) {
    const v = Math.min(...m.slice(t - o.minimum - 1, t - 1));
    if (v > top) {
      top = v;
      expected.unshift([t, v]);
    }
  }
  assert.deepEqual(doc.peaks, expected);
  const fields = [];
  top = m.at(-1);
  for (const [t, v] of [...doc.peaks].reverse()) {
    fields.push(until - t, v - top);
    until = t;
    top = v;
  }
  const encoded = pack(fields);
  assert.deepEqual(unpack(encoded), fields);
  // Synthetic 28-byte shared header includes the codec, roster key, confirmation
  // time, duration, uncertainty bound, history length and both current totals.
  const group = packet(doc, ...series(m));
  const windows = packet(doc, 4, encoded);
  const chosen = group.length <= windows.length ? group : windows;
  return {
    kind,
    n,
    peaks: doc.peaks.length,
    group: group.length,
    windows: windows.length,
    chosen: chosen.length,
    codec: chosen.readUInt8(1),
  };
}
const data = { measured: measured(), stress: [] };
for (const n of [8, 64, 508])
  for (const kind of ["constant", "step", "switch", "fall", "noise"])
    data.stress.push(sample(kind, n));
data.repeat = [];
for (const n of [8, 64, 508]) {
  const rows = Array.from({ length: 128 }, (_, i) =>
    sample("noise", n, 0x9325 + i),
  );
  const sum = (k) => rows.reduce((s, r) => s + r[k], 0);
  data.repeat.push({
    n,
    count: rows.length,
    group: sum("group"),
    windows: sum("windows"),
    chosen: sum("chosen"),
    tenfold: rows.filter((r) => r.group >= 10 * r.chosen).length,
    hundredfold: rows.filter((r) => r.group >= 100 * r.chosen).length,
  });
}
if (process.argv.includes("--write"))
  fs.writeFileSync(out, JSON.stringify(data, null, 2) + "\n");
assert.deepEqual(JSON.parse(fs.readFileSync(out)), data);
console.log(data.measured, data.repeat);
