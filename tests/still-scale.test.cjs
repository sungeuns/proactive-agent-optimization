"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const test = require("node:test");
const Still = require("../tools/still.cjs");
const bench = require("../optional/still_scale.cjs");

function batch(spec = [8, 8, "json"]) {
  const data = bench.fixture(spec);
  return bench.restore(bench.encode(data.checkpoint), data);
}

test("processing each item, groups, and a whole checkpoint agrees, including an odd tail", () => {
  const ordered = [
    "revoked",
    "replaced",
    "expired",
    "changed",
    "changed",
    "ready",
    "ready",
    "ready",
  ];
  for (const format of ["json", "html"]) {
    const rows = batch([101, 33, format]);
    const saved = structuredClone(rows);
    for (const method of bench.methods) {
      assert.deepEqual(bench.review(method, rows), [...Array(4).fill(ordered).flat(), "revoked"]);
    }
    assert.deepEqual(rows, saved);
  }
});

test("an unverified head blocks pending prices without overriding consent or time", () => {
  const rows = batch();
  const blocked = ["revoked", "replaced", "expired", ...Array(5).fill("unverified")];
  for (const patch of [{ head: 2 }, { head: 4 }, { complete: false }, { complete: undefined }]) {
    assert.deepEqual(Still.reviewBatch({ ...rows, ...patch }), blocked);
  }
  const changes = JSON.parse(rows.current);
  // Contradict an unchanged marker at the very last item.
  changes[6][7][1]++;
  assert.deepEqual(Still.reviewBatch({ ...rows, current: JSON.stringify(changes) }), blocked);
  const late = { ...rows, now: rows.entries[7].saved.checked + rows.entries[7].grant.keep };
  assert.deepEqual(Still.reviewBatch(late), ["revoked", "replaced", ...Array(6).fill("expired")]);
});

test("a late malformed quote or mixed original cannot leak partial decisions", () => {
  const rows = batch([40, 32, "json"]);
  const first = rows.entries.slice(0, 16);
  const last = rows.entries.at(-1);
  last.saved.quote[2] += 1;
  assert.throws(() => Still.reviewBatch(rows));
  assert.deepEqual(Still.reviewBatch({ ...rows, entries: first }), bench.expected(16));
  const mixed = batch();
  mixed.entries[7] = batch([8, 8, "html"]).entries[7];
  assert.throws(() => Still.reviewBatch(mixed));
  const other = batch();
  const earlier = JSON.parse(other.entries[7].saved.text);
  earlier[6][0][1]++;
  other.entries[7].saved.text = JSON.stringify(earlier);
  assert.throws(() => Still.reviewBatch(other));
  assert.throws(() => Still.reviewBatch({ ...other, current: "broken" }));
});

test("same item, different authorizations, exact batch limits, no stale cross-call cache", () => {
  const rows = batch();
  const sample = rows.entries.at(-1);
  const entries = Array.from({ length: 2000 }, (_, i) => {
    const { grant, saved } = structuredClone(sample);
    grant.grant = "other" + i;
    saved.binding[1] = grant.grant;
    if (i === 9) grant.approved = false;
    return { grant, saved };
  });
  const wanted = Array(2000).fill("ready");
  wanted[9] = "revoked";
  assert.deepEqual(Still.reviewBatch({ ...rows, entries }), wanted);
  for (const invalid of [[], [...entries, sample], null, new Array(2)]) {
    assert.throws(() => Still.reviewBatch({ ...rows, entries: invalid }));
  }
  entries[8].grant.budget--;
  wanted[8] = "replaced";
  assert.deepEqual(Still.reviewBatch({ ...rows, entries }), wanted);
});

test("balanced schedule, time conservation and status fingerprints survive offline review", () => {
  const bytes = fs.readFileSync(bench.result);
  assert.equal(
    createHash("sha256").update(bytes).digest("hex"),
    "d2d114d33110c2c095ec5f1075eee78d8fcd43e249d641b21241d3fea57526f0",
  );
  const report = JSON.parse(bytes.toString("utf8"));
  bench.check(report);
  assert.equal(report.cases.length, 5);
  for (const { orders } of report.cases) {
    assert.equal(new Set(orders).size, 6);
    for (let i = 0; i < 3; i++) {
      for (const mode of "012") assert.equal(orders.filter((o) => o[i] === mode).length, 2);
    }
  }
  for (const row of report.cases.filter(({ spec }) => spec[0] <= 100)) {
    const data = bench.fixture(row.spec);
    const checkpoint = bench.encode(data.checkpoint);
    assert.equal(row.bytes.saved, checkpoint.length);
    assert.equal(row.checkpoint, createHash("sha256").update(checkpoint).digest("hex"));
    assert.equal(row.current, createHash("sha256").update(data.current).digest("hex"));
    assert.equal(row.bytes.current, data.current.length);
    assert.equal(row.bytes.grants, data.grants.length);
  }
  assert.equal(bench.median([4, 5, 1, 3, 8, 2]), 3.5);
  const sample = report.cases[0].samples[0][0];
  sample.total += 1;
  assert.throws(() => bench.check(report));
  sample.total -= 1;
  sample.decisions = "";
  assert.throws(() => bench.check(report));
});
