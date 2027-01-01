"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { start, queue } = require("../tools/twin_agent.cjs");

const script = require.resolve("../tools/twin_agent.cjs");
const examples = path.join(__dirname, "..", "examples", "twin");
const before = path.join(examples, "before.csv");
const after = path.join(examples, "after.csv");
const baseline = fs.readFileSync(before, "utf8");
const current = fs.readFileSync(after, "utf8");
const scope = { store: "local-example", currency: "KRW" };
const begin = (changes = {}, saved) =>
  start(
    {
      ...scope,
      baseline,
      registeredAt: 10,
      expiresAt: 100,
      maxAge: 10,
      approved: [1, 2, 3],
      ...changes,
    },
    saved,
  );
const snapshot = (t, changes = {}) => ({
  ...scope,
  current,
  now: t,
  observedAt: t,
  limit: 1,
  ...changes,
});
const ids = (tasks) => tasks.map((t) => t.before);
const cli = (...args) => {
  const run = spawnSync(process.execPath, [script, ...args], {
    cwd: __dirname,
    encoding: "utf8",
    timeout: 5000,
    env: {},
  });
  assert.ifError(run.error);
  assert.equal(run.signal, null);
  return run;
};

test("only distinct approved integers, including the last permitted row, can rotate", () => {
  for (const bad of [
    null,
    {},
    "1",
    [],
    [0],
    [-1],
    [50001],
    [true],
    [NaN],
    ["1"],
    [1.1],
    [1, 1],
    Array(2),
    Array(50001).fill(1),
  ]) {
    assert.throws(() => queue(bad));
  }
  const source = [50000, 2, 4];
  const q = queue(source);
  source.fill(5);
  const lower = new Set([5, 4, 2, 50000]);
  assert.throws(() => q.choose([2], 1));
  for (const cap of [null, undefined, 0, -1, 1.2, NaN, Infinity, "1", true, 50001]) {
    assert.throws(() => q.choose(lower, cap));
  }
  const first = q.choose(lower, 2);
  assert.deepEqual(first, [50000, 2]);
  first.fill(5);
  assert.deepEqual(q.choose(lower, 50000), [4, 50000, 2]);
  assert.equal(q.remove(2), true);
  assert.equal(q.remove(2), false);
  assert.deepEqual(q.choose(new Set([2, 5]), 1), []);
  q.clear();
  assert.deepEqual(q.choose(lower, 3), []);
});

test("the queue agrees with least-recently-selected order as eligibility changes", () => {
  const approved = [7, 5, 6, 1, 3, 2, 4];
  const q = queue(approved);
  const rank = new Map(approved.map((id, i) => [id, i]));
  let clock = rank.size;
  for (let i = 0; i < 512; i++) {
    const eligible = new Set([8, ...approved.filter((id) => ((i * 53) >> (id - 1)) & 1)]);
    const cap = 1 + (i % 4);
    const expected = [...rank.keys()]
      .filter((id) => eligible.has(id))
      .sort((a, b) => rank.get(a) - rank.get(b))
      .slice(0, cap);
    assert.deepEqual(q.choose(eligible, cap), expected);
    for (const id of expected) rank.set(id, clock++);
    if (i === 117 || i === 310) {
      const id = i === 117 ? 7 : 2;
      q.remove(id);
      rank.delete(id);
    }
  }
});

test("registration binds one store, currency, time span and eligible baseline rows", () => {
  for (const bad of [
    { store: "" },
    { store: " example" },
    { store: "x".repeat(257) },
    { store: 42 },
    { currency: "NO" },
    { baseline: "" },
    { registeredAt: -1 },
    { registeredAt: "10" },
    { expiresAt: 10 },
    { expiresAt: 9 },
    { expiresAt: Number.MAX_SAFE_INTEGER + 1 },
    { maxAge: 0 },
    { maxAge: 1.5 },
    { approved: [1, 5] },
    { approved: [10] },
    { approved: [3, 3] },
  ])
    assert.throws(() => begin(bad));
  const a = begin();
  for (const bad of [
    { store: "other" },
    { currency: "JPY" },
    { observedAt: 10 },
    { observedAt: 21 },
    { observedAt: "19" },
    { now: "20" },
    { now: 19.5 },
    { now: NaN },
    { limit: 0 },
    { limit: 50001 },
    { current: "not a snapshot" },
  ])
    assert.throws(() => a.plan(snapshot(20, bad)));
  assert.deepEqual(ids(a.plan(snapshot(20))), [1]);
});

test("duplicate, older and stale observations cannot rotate or reopen a plan", () => {
  const a = begin();
  assert.deepEqual(a.plan(snapshot(11, { now: 22 })), []);
  assert.deepEqual(a.plan(snapshot(12, { now: 22 })), [
    {
      before: 1,
      after: 1,
      kind: "sale",
      from: "119000",
      to: "99500",
      observedAt: 12,
      checkBefore: 23,
    },
  ]);
  assert.throws(() => a.plan(snapshot(21))); // wall clock went backwards
  assert.deepEqual(a.plan(snapshot(12, { now: 22 })), []);
  assert.deepEqual(a.plan(snapshot(23)), [
    {
      before: 3,
      after: 3,
      kind: "drop",
      from: "132000",
      to: "99000",
      observedAt: 23,
      checkBefore: 34,
    },
  ]);
  assert.deepEqual(a.plan(snapshot(22, { now: 23 })), []);
  assert.deepEqual(a.plan(snapshot(24, { current: baseline })), []);
  assert.deepEqual(a.plan(snapshot(24)), []); // an accepted empty observation also consumes its timestamp
  assert.deepEqual(ids(a.plan(snapshot(25))), [1]);
});

test("each export is compared to the original rows, never a later position or price", () => {
  const a = begin({ approved: [3] });
  const moved = current.trimEnd().split("\n");
  const [lamp] = moved.splice(3, 1);
  moved.push(lamp);
  const changed = moved.join("\n");
  const [one] = a.plan(snapshot(20, { current: changed }));
  assert.deepEqual([one.before, one.after, one.from, one.to], [3, 9, "132000", "99000"]);
  const [two] = a.plan(snapshot(21, { current: changed.replace("99000", "110000") }));
  assert.deepEqual([two.before, two.after, two.from, two.to], [3, 9, "132000", "110000"]);
  assert.deepEqual(a.plan(snapshot(22, { current: baseline })), []);
  assert.deepEqual(ids(a.plan(snapshot(23))), [3]);
});

test("remove and stop affect only one session, expiry shortens the exclusive deadline", () => {
  const a = begin(),
    b = begin();
  assert.deepEqual(ids(a.plan(snapshot(20, { limit: 3 }))), [1, 3]);
  assert.equal(a.remove(1), true);
  assert.equal(a.remove(1), false);
  assert.deepEqual(ids(a.plan(snapshot(21, { limit: 3 }))), [3]);
  a.stop();
  a.stop();
  assert.deepEqual(a.plan(snapshot(22, { current: null })), []);
  assert.equal(a.remove(3), false);
  const final = b.plan(snapshot(99, { limit: 2 }));
  assert.deepEqual(ids(final), [1, 3]);
  assert.deepEqual(
    final.map((t) => t.checkBefore),
    [100, 100],
  );
  assert.deepEqual(b.plan(snapshot(100, { current: null })), []);
  assert.deepEqual(b.plan(snapshot(101)), []);
  assert.equal(b.remove(1), false);
});

test("a fresh in-memory session has no replay ledger shared with earlier sessions", () => {
  const old = begin();
  assert.deepEqual(ids(old.plan(snapshot(32))), [1]);
  old.remove(1);
  old.stop();
  const fresh = begin();
  assert.deepEqual(ids(fresh.plan(snapshot(32))), [1]);
  assert.deepEqual(fresh.plan(snapshot(32)), []);
});

const checkpoint = (session) => JSON.parse(JSON.stringify(session.checkpoint()));
const allLower = current.replace("109000,119000", "97000,119000");
const fresh = { priority: "fresh", approved: [1, 3, 2] };

test("fresh puts new candidates first, including after JSON restoration", () => {
  for (const priority of ["rotation", "fresh", undefined]) {
    const config = { approved: [1, 3, 2] };
    if (priority) config.priority = priority;
    const live = begin(config);
    assert.deepEqual(ids(live.plan(snapshot(20))), [1]);
    const saved = checkpoint(live);
    const resumed = begin(config, saved);
    // Row 3 was eligible but not selected. Row 2 first becomes cheaper now.
    const offer = snapshot(21, { current: allLower, limit: 2 });
    const expected = priority === "fresh" ? [2, 3] : [3, 2];
    assert.deepEqual(ids(live.plan(offer)), expected);
    assert.deepEqual(ids(resumed.plan(offer)), expected);
    assert.deepEqual(checkpoint(resumed), checkpoint(live));
    assert.deepEqual(ids(resumed.plan({ ...offer, now: 22, observedAt: 22 })), [
      1,
      ...expected.slice(0, 1),
    ]);
  }
  for (const priority of ["unknown", true, 1, "", null]) {
    assert.throws(() => begin({ priority }));
  }
});

test("checkpoints contain only session counters, opaque binding and row references", () => {
  const s = begin(fresh);
  s.plan(snapshot(20, { now: 22 }));
  const save = checkpoint(s);
  assert.deepEqual(Object.keys(save).sort(), [
    "binding",
    "clock",
    "ended",
    "last",
    "pending",
    "previous",
  ]);
  assert.equal(save.clock, 22);
  assert.equal(save.last, 20);
  assert.equal(save.ended, false);
  assert.deepEqual(save.pending, [3, 2, 1]);
  assert.deepEqual([...save.previous].sort(), [1, 3]);
  assert.doesNotMatch(
    JSON.stringify(save),
    /local-example|KRW|AG-|quilt|이불|lamp|shopify|"(119000|99500|99000|132000)"|\bTitle\b/,
  );
  const restored = begin(fresh, save);
  assert.throws(() => restored.plan(snapshot(21)));
  assert.deepEqual(restored.plan(snapshot(20, { now: 22 })), []);
  assert.deepEqual(restored.plan(snapshot(19, { now: 22 })), []);
  assert.deepEqual(ids(restored.plan(snapshot(23, { current: allLower }))), [2]);
});

test("restoration refuses a different shop, registration, priority or approval order", () => {
  const s = begin(fresh);
  s.plan(snapshot(20));
  const state = checkpoint(s);
  for (const other of [
    { store: "another-shop" },
    { currency: "JPY" },
    { registeredAt: 9 },
    { expiresAt: 101 },
    { maxAge: 11 },
    { priority: "rotation" },
    { approved: [1, 2, 3] },
    { approved: [1, 3] },
    { approved: [1, 3, 2, 4] },
    { baseline: baseline.replace("119000", "119001") },
  ])
    assert.throws(() => begin({ ...fresh, ...other }, state));
  const implicit = begin();
  assert.deepEqual(
    checkpoint(begin({ priority: "rotation" }, checkpoint(implicit))),
    checkpoint(implicit),
  );
});

test("invalid restoration records cannot add unapproved rows or manufacture fresh time", () => {
  const s = begin(fresh);
  s.plan(snapshot(20));
  const saved = checkpoint(s);
  for (const invalid of [
    { binding: "" },
    { pending: [1, 1] },
    { pending: [1, 4] },
    { pending: [0] },
    { pending: "1" },
    { previous: [4] },
    { previous: [1, 1] },
    { previous: [true] },
    { clock: 19 },
    { last: 9 },
    { last: 21 },
    { clock: "20" },
    { ended: "false" },
    { ended: true },
  ])
    assert.throws(() => begin(fresh, { ...saved, ...invalid }));
  assert.deepEqual(checkpoint(begin(fresh, saved)), saved);
});

test("a checkpoint cannot mutate its source session or an already restored session", () => {
  const original = begin(fresh);
  original.plan(snapshot(20));
  const exported = original.checkpoint();
  const persisted = checkpoint(original);
  const restored = begin(fresh, persisted);
  for (const obj of [exported, persisted]) {
    Reflect.set(obj, "ended", true);
    Reflect.set(obj, "clock", 100);
    Reflect.set(obj.pending, "length", 0);
    Reflect.set(obj.previous, "length", 0);
  }
  for (const s of [original, restored]) {
    assert.deepEqual(ids(s.plan(snapshot(21, { current: allLower }))), [2]);
  }
  original.stop();
  assert.deepEqual(ids(restored.plan(snapshot(22, { current: allLower }))), [3]);
});

test("removal, explicit stop and expiration survive host restart", () => {
  for (const end of ["stop", "expiry"]) {
    const s = begin(fresh);
    s.plan(snapshot(20));
    assert.equal(s.remove(1), true);
    const alive = begin(fresh, checkpoint(s));
    assert.equal(alive.remove(1), false);
    assert.deepEqual(ids(alive.plan(snapshot(21, { limit: 3 }))), [3]);
    if (end === "stop") alive.stop();
    else assert.deepEqual(alive.plan(snapshot(100)), []);
    const saved = checkpoint(alive);
    assert.equal(saved.ended, true);
    assert.deepEqual(saved.pending, []);
    const closed = begin(fresh, saved);
    assert.deepEqual(closed.plan(snapshot(end === "stop" ? 22 : 101, { current: allLower })), []);
    assert.equal(closed.remove(3), false);
    assert.equal(checkpoint(closed).ended, true);
  }
});

test("only accepted observations advance fresh eligibility across restarts", () => {
  const active = begin(fresh);
  active.plan(snapshot(20));
  assert.deepEqual(active.plan(snapshot(20, { current: baseline })), []);
  assert.deepEqual(active.plan(snapshot(21, { current: baseline, now: 32 })), []);
  const restored = begin(fresh, checkpoint(active));
  assert.deepEqual(ids(restored.plan(snapshot(33, { current: allLower }))), [2]);
  // Row 2 ceases to qualify in an accepted snapshot, and is then fresh again.
  assert.deepEqual(ids(restored.plan(snapshot(34))), [3]);
  const again = begin(fresh, checkpoint(restored));
  assert.deepEqual(ids(again.plan(snapshot(35, { current: allLower }))), [2]);
  for (const row of fresh.approved) assert.equal(again.remove(row), true);
  const empty = begin(fresh, checkpoint(again));
  assert.deepEqual(empty.plan(snapshot(36, { current: allLower, limit: 3 })), []);
  assert.deepEqual(checkpoint(empty).pending, []);
});

test("demo works outside project root, exposes only bounded check tasks", () => {
  const { status, stdout, stderr } = cli("demo");
  assert.equal(status, 0);
  assert.equal(stderr, "");
  assert.deepEqual(JSON.parse(stdout), {
    first: [
      {
        before: 1,
        after: 1,
        kind: "sale",
        from: "119000",
        to: "99500",
        observedAt: 60,
        checkBefore: 91,
      },
    ],
    repeat: [],
    second: [
      {
        before: 3,
        after: 3,
        kind: "drop",
        from: "132000",
        to: "99000",
        observedAt: 120,
        checkBefore: 151,
      },
    ],
  });
});

test("summary prints aggregate JSON only, with neither prices nor local identifiers", () => {
  const { status, stdout, stderr } = cli("summary", "KRW", before, after);
  assert.equal(status, 0);
  assert.equal(stderr, "");
  const data = JSON.parse(stdout);
  assert.deepEqual(Object.keys(data).sort(), [
    "after",
    "before",
    "candidates",
    "counts",
    "currency",
    "ignored",
  ]);
  assert.deepEqual([data.currency, data.before, data.after, data.candidates], ["KRW", 9, 9, 2]);
  assert.doesNotMatch(stdout, /AG-|99500|119000|quilt|이불|\.csv|local-example/);
  assert.ok(Object.values(data.counts).every(Number.isSafeInteger));
});

test("CLI rejects unsupported operations, bad paths and invalid files without echoing inputs", () => {
  const missing = path.join(examples, "never-output-this-path.csv");
  for (const args of [
    [],
    ["unknown"],
    ["demo", "extra"],
    ["summary", "KRW", before],
    ["summary", "KRW", before, after, "extra"],
    ["summary", "BAD", before, after],
    ["summary", "KRW", missing, after],
    ["summary", "KRW", before, examples],
    ["summary", "KRW", before, __filename],
  ]) {
    const { status, stdout, stderr } = cli(...args);
    assert.equal(status, 1);
    assert.equal(stdout, "");
    assert.match(stderr, /summary KRW/);
    assert.ok(!stderr.includes(__dirname));
    assert.doesNotMatch(stderr, /never-output|AG-|ENOENT|TypeError|Error:|twin-session/);
  }
});
