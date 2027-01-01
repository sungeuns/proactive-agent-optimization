"use strict";
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const { act, demo } = require("../tools/offerwatch_renew_dropgate_reader.cjs");
const { schedule } = require("../tools/offerwatch_renew_dropgate_recovery.js");
const api = require("../tools/offerwatch_renew_dropgate.js");
const dir = fs.mkdtempSync(path.join(process.cwd(), ".gate-test-"));
const name = path.join(dir, "fixture.db");
const call = (at, op, o = {}) => act(name, op, o, () => at);
const setup = { cap: 110000, version: 0 };
const commit = (version, price = 105000, stock = 1) => ({
  version,
  price,
  stock,
});
const low = (version, attempt, end, amount = 105000) => ({
  version,
  attempt,
  end,
  amount,
  status: 201,
});

async function exercise() {
  assert.deepEqual(
    demo().map((r) => r.status),
    "watching check show check hold superseded hold current check high quiet retired retired".split(
      " ",
    ),
  );
  assert.throws(() => call(10, "enroll", { ...setup, cap: 120000 }));
  assert.equal(call(10, "enroll", setup).status, "watching");
  assert.throws(() => call(10, "enroll", setup));
  assert.equal(fs.statSync(name).mode & 0o077, 0);
  const link = path.join(dir, "alias");
  fs.symlinkSync(name, link);
  assert.throws(() => act(link, "view"));
  assert.throws(() => call(9, "view"));
  assert.equal(call(10, "view").status, "quiet");
  assert.equal(call(11, "commit", commit(1)).attempt, 1);
  assert.equal(call(12, "quote", low(1, 1, 12, 110000)).amount, 110000);
  assert.equal(call(13, "quote", low(1, 1, 13)).status, "superseded");
  assert.equal(call(15, "view").amount, 110000);
  assert.equal(call(20, "refresh").attempt, 2);
  const hold = { version: 2, retry: 65 };
  assert.equal(call(30, "pending", hold).checkAt, 95);
  assert.equal(call(31, "pending", hold).checkAt, 95);
  assert.equal(call(33, "commit", commit(1)).status, "hold");
  assert.equal(call(34, "quote", low(1, 2, 29)).status, "superseded");
  assert.equal(call(94, "poll").status, "hold");
  for (const [i, at] of [95, 115, 155, 235].entries()) {
    assert.equal(call(at, "poll").attempt, i);
    assert.equal(call(at, "poll").status, "hold");
  }
  assert.equal(call(1500, "poll").checkAt, null);
  assert.equal(call(1500, "refresh").status, "hold");
  assert.equal(call(1501, "commit", commit(2)).attempt, 3);
  assert.equal(call(1502, "quote", low(3, 3, 1502)).status, "uncertain");
  assert.equal(call(1503, "refresh").attempt, 4);
  assert.equal(call(1504, "quote", low(2, 4, 1502)).status, "uncertain");
  assert.equal(call(1505, "refresh").attempt, 5);
  assert.equal(call(1506, "quote", low(2, 5, 1507)).status, "uncertain");
  assert.equal(call(1507, "refresh").attempt, 6);
  assert.equal(call(1508, "quote", low(2, 6, 1508, 110001)).status, "high");
  assert.equal(call(1508, "refresh").attempt, 7);
  assert.equal(call(1509, "quote", low(2, 7, 1509)).until, 2509);
  assert.equal(call(2508, "view").status, "show");
  assert.equal(call(2509, "view").status, "quiet");
  assert.equal(call(2510, "commit", commit(3, 105000, 0)).status, "quiet");
  assert.equal(call(2511, "commit", commit(4)).attempt, 8);
  assert.equal(
    call(2512, "quote", { ...low(4, 8, 2512, null), status: 400 }).status,
    "empty",
  );
  assert.equal(call(2513, "refresh").attempt, 9);
  assert.equal(call(2514, "quote", low(4, 9, 2514)).status, "show");
  assert.equal(call(2515, "commit", commit(4, 100000)).status, "hold");
  assert.equal(call(2515, "refresh").status, "hold");
  assert.equal(call(2515, "view").status, "hold");
  assert.equal(call(2516, "commit", commit(5)).attempt, 10);
  assert.equal(call(2516, "refresh").attempt, 11);
  assert.equal(call(2517, "quote", low(5, 10, 2516)).status, "superseded");
  assert.equal(call(2517, "quote", low(5, 11, 2517)).status, "show");
  assert.throws(() => call(2517, "pending", { version: 6, retry: 0 }));
  assert.throws(() => call(2517, "pending", { version: 6, retry: 1001 }));
  assert.equal(call(1, "retire").status, "retired");
  assert.equal(call(2520, "commit", commit(6)).status, "retired");
  assert.equal(call(2520, "refresh").status, "retired");
  const db = new DatabaseSync(name, { readOnly: true });
  try {
    assert.equal(db.prepare("SELECT value FROM gate").get().value, "{}");
  } finally {
    db.close();
  }
  for (const stop of ["none", "commit", "pending", "retire", "inactive"]) {
    const state = api.initial("pause", 110000, 0);
    api.pause(state, 1);
    const queue = [],
      calls = [];
    let active = true;
    schedule({
      name: "hint",
      state,
      version: 1,
      retry: 65,
      run: async (n) => calls.push(n),
      later: (ms, fn) => queue.push([ms, fn]),
      active: () => active,
    });
    const times = [];
    while (queue.length) {
      const [ms, fn] = queue.shift();
      times.push(ms);
      if (times.length === 2) {
        if (stop === "commit") api.commit(state, commit(1));
        if (stop === "pending") api.pause(state, 2);
        if (stop === "retire") api.revoke(state);
        if (stop === "inactive") active = false;
      }
      await fn();
    }
    assert.deepEqual(times, stop === "none" ? [65, 20, 40, 80] : [65, 20]);
    assert.deepEqual(calls, stop === "none" ? [0, 1, 2, 3] : [0]);
  }
  console.log(
    "DropGate SQLite replay, delayed responses, retirement and retry timers passed.",
  );
}
exercise().finally(() => fs.rmSync(dir, { recursive: true, force: true }));
