"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const path = require("node:path");
const { trial, recorded } = require("../tools/tray_demo.cjs");
function cli(...args) {
  const proc = spawnSync(
    process.execPath,
    [path.join(__dirname, "../tools/tray_demo.cjs"), ...args],
    { encoding: "utf8", timeout: 15000 },
  );
  assert.ifError(proc.error);
  return proc;
}
test("No listening socket without the explicit local demo option", () => {
  for (const args of [[], ["--json"], ["--allow-local", "unknown"]]) {
    const proc = cli(...args);
    assert.equal(proc.status, 1);
    assert.equal(proc.stdout, "");
    assert.match(proc.stderr, /--allow-local/);
  }
});
test("The shipped demo preserves totals, limits private data and counts the reused connection", () => {
  const proc = cli("--allow-local", "--json");
  assert.equal(proc.status, 0, proc.stderr);
  const { source, runs } = JSON.parse(proc.stdout);
  assert.equal(source, "recorded-carts");
  const wanted = ["100000", "99000", "98000", "100000", "101000"].map((v, i) => [1, "A" + i, v]);
  assert.equal(runs.length, 2);
  for (const [i, r] of runs.entries()) {
    assert.deepEqual(r.reports, wanted);
    assert.equal(r.cartCount, 5);
    assert.equal(r.wire.length, i ? 1 : 5);
    assert(r.wire.every((x, j) => x.reuse === j > 0));
    assert.equal(
      r.privateBytes,
      r.wire.reduce((n, x) => n + x.response + x.request, 0),
    );
    assert.equal(r.total, r.privateBytes + r.publicRequest + r.publicResponse);
  }
  assert(runs[0].privateBytes > runs[1].privateBytes);
  assert.doesNotMatch(proc.stdout, /token|nonce|cookie|127\.0\.0\.1|registeredAt|localId/i);
});
test("Charging the same fee to each unit is essential even for nearby totals", async () => {
  const f = recorded();
  const shown = [];
  const r = await trial({
    ...f,
    batchSize: 5,
    approved: true,
    onReport: (t) => shown.push(t.item),
    read: async (names) => {
      const rows = structuredClone(await f.read(names));
      rows[1][2] = "96000";
      rows[2][2] = "101000";
      rows[3] = ["A3", null, null];
      return rows;
    },
  });
  assert.deepEqual(shown, ["A0", "A4"]);
  assert.deepEqual(r.reports, [
    [1, "A0", "100000"],
    [1, "A4", "101000"],
  ]);
});
test("A 25-item cap with five leading checks reports before the next request", async () => {
  const f = recorded(25);
  const events = [];
  await trial({
    ...f,
    batchSize: 25,
    firstBatchSize: 5,
    approved: true,
    onReport: (t, s) => {
      assert(!s.aborted);
      events.push(t.item);
    },
    read: async (names) => {
      events.push(names.length);
      return f.read(names);
    },
  });
  assert.deepEqual(events, [5, ...f.items.slice(0, 5), 20, ...f.items.slice(5)]);
});

test("Interrupted replies retain their outbound bytes but never count as confirmations", async () => {
  const recordedCart = recorded(5);
  let calls = 0,
    pending;
  const row = await trial({
    ...recordedCart,
    batchSize: 5,
    firstBatchSize: 1,
    duration: 1000,
    approved: true,
    read: (names, signal) => {
      if (!calls++) return recordedCart.read(names);
      pending = signal;
      return new Promise(() => {});
    },
  });
  assert.equal(calls, 2);
  assert(pending.aborted);
  assert.deepEqual(row.reports, [[1, "A0", "100000"]]);
  assert.equal(row.wire.length, 2);
  const [ok, expired] = row.wire;
  assert.deepEqual([expired.count, expired.cancelled, expired.response], [4, true, 0]);
  assert(expired.request > 0);
  assert.equal(row.privateBytes, ok.request + ok.response + expired.request);
});
