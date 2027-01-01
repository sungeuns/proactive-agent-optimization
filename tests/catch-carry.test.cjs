"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { once } = require("node:events");
const { text } = require("node:stream/consumers");
const { runInNewContext } = require("node:vm");
const { Worker } = require("node:worker_threads");
const base = require("../docs/catch-reader.js");
const script = require.resolve("../docs/catch-carry.js");
const { inspect, step } = require(script);
const watch = { series: "Store", sku: "BOOK", cap: 100, stop: 30_000 };
const sync = (times, prices, now = times.at(-1)) => [
  "sync",
  now,
  times.at(-1),
  JSON.stringify([
    "OfferWatch-Run-1",
    "Store",
    times,
    prices.length ? [["BOOK", prices]] : [],
  ]),
];
const peek = (at, now = at) => ["peek", now, at];
const take = (at, now = at) => ["take", now, at];
const review = (observed, total, over_at = 1) => ({
  status: "review",
  observed,
  total,
  over_at,
});
const start = sync([1], [120]);
const entry = sync([1, 2], [120, 99]);
const update = sync([2, 3], [99, 100]);
const next = sync([3, 4], [100, 94]);
const carried = [start, entry, update];
const empty = { status: "empty" };
const reject = { status: "reject" };

function results(...events) {
  const out = inspect({ watch, events });
  assert.equal(out.status, "ok");
  assert.equal(out.results.length, events.length);
  return out.results;
}

test("opt in to carry only with continuity, refreshing a changed price in either direction", () => {
  const events = [...carried, peek(3), next, take(4)];
  const old = base.inspect({ watch, events });
  assert.deepEqual(old.results.at(-1), empty);
  assert.deepEqual(results(...events), [
    { status: "stored" },
    { status: "stored" },
    { status: "stored" },
    review(3, 100),
    { status: "stored" },
    review(4, 94),
  ]);
  // An earlier high in the overlapping prefix must not break the low run.
  assert.deepEqual(
    results(start, entry, sync([1, 2, 3], [120, 99, 99]), take(3)).at(-1),
    review(3, 99),
  );
});

test("many adjacent overlapping windows survive state restoration without mutating old state", () => {
  let state = step(step(null, watch, start).state, watch, entry).state;
  let total = 99;
  for (let at = 3; at <= 150; at++) {
    const latest = at % 2 ? 100 : 90;
    const event = sync([at - 1, at], [total, latest]);
    const packet = base.parse(event[3], watch.series, at);
    const before = JSON.stringify(state);
    const changed = step(state, watch, event, packet);
    assert.equal(JSON.stringify(state), before);
    state = JSON.parse(JSON.stringify(changed.state));
    assert.deepEqual(state.pending, review(at, latest));
    const pending = step(state, watch, peek(at)).reply;
    pending.total = 42;
    assert.equal(state.pending.total, latest);
    total = latest;
  }
  assert.deepEqual(step(state, watch, take(150)).reply, review(150, total));
});

test("replay keeps pending, repeated take and subsequent low updates cannot restore it", () => {
  const out = results(
    ...carried,
    update,
    peek(3),
    take(3),
    update,
    take(3),
    next,
    take(4),
  );
  assert.deepEqual(out.slice(3), [
    { status: "replay" },
    review(3, 100),
    review(3, 100),
    { status: "replay" },
    empty,
    { status: "stored" },
    empty,
  ]);
  const result = results(
    start,
    entry,
    take(2),
    sync([1, 2, 3], [120, 99, 95]),
    take(3),
  );
  assert.deepEqual(result.at(-1), empty);
});

test("missing, partial and disjoint prices break continuity", () => {
  for (const event of [
    sync([3, 4], [99, 98]),
    sync([1, 2, 3, 4], [99]),
    sync([2, 3, 4, 5], [98, 99]),
    sync([2, 3], []),
    sync([2, 3], [99, 101]),
  ])
    assert.deepEqual(
      results(start, entry, event, take(event[2])).at(-1),
      empty,
    );
  assert.deepEqual(
    results(start, entry, sync([2, 3], []), sync([3, 4], [99]), peek(4)).at(-1),
    empty,
  );
});

test("a fresh crossing supersedes the carried one, including a new pair after a gap", () => {
  for (const event of [
    sync([3, 4, 5, 6], [100, 130, 140, 87]),
    sync([3, 4, 5, 6], [140, 87]),
  ]) {
    assert.deepEqual(
      results(...carried, event, take(6)).at(-1),
      review(6, 87, 5),
    );
  }
  assert.deepEqual(
    results(...carried, take(3), sync([3, 4, 5], [100, 115, 88]), take(5)).at(
      -1,
    ),
    review(5, 88, 4),
  );
});

test("carry never extends the inclusive three-hour evidence period", () => {
  for (const now of [10801, 10802]) {
    const out = results(
      ...carried,
      sync([3, 4], [100, 92], now),
      peek(4, now),
      take(4, 10802),
    );
    assert.deepEqual(out.at(-2), now === 10801 ? review(4, 92) : empty);
    assert.deepEqual(out.at(-1), empty);
  }
  assert.deepEqual(
    results(
      ...carried,
      sync([3, 4], [100, 94], 10801),
      sync([4, 5], [94, 96], 10802),
      take(5, 10802),
    ).at(-1),
    empty,
  );
});

test("withdrawal, conflict and expiry erase pending and cannot reopen", () => {
  const old = carried.reduce((s, e) => step(s, watch, e).state, null);
  for (const [event, status] of [
    [["withdraw"], "withdrawn"],
    [sync([2, 3], [99, 98]), "conflict"],
    [sync([3, 4], [100, 87], watch.stop), "expired"],
  ]) {
    const closed = step(old, watch, event);
    assert.deepEqual(closed, { state: { closed: status }, reply: { status } });
    assert.deepEqual(step(closed.state, watch, next), closed);
    assert.deepEqual(step(closed.state, watch, take(4)), closed);
    assert.deepEqual(step(closed.state, watch, ["withdraw"]).state, {
      closed: "withdrawn",
    });
  }
});

test("only validated matching packets can update the original pending state", () => {
  const state = carried.reduce((s, e) => step(s, watch, e).state, null);
  const before = JSON.stringify(state);
  const handle = base.parse(update[3], watch.series, 3);
  for (const event of [
    sync([3, 4], [99, 90]),
    ["sync", 3, 3, update[3] + " "],
    take(2, 3),
    peek(4),
    ["sync", 4, 4, next[3].replace("]]]]", ']],["PEN",[0]]]]')],
  ]) {
    assert.throws(() => step(state, watch, event));
    assert.deepEqual(inspect({ watch, events: [...carried, event] }), reject);
  }
  assert.throws(() => step(state, watch, next, handle));
  assert.throws(() => step(state, { ...watch, cap: 101 }, next));
  assert.equal(JSON.stringify(state), before);
  assert.deepEqual(step(state, watch, take(3)).reply, review(3, 100));
});

test("registration uses the local receipt clock and exact call shape", () => {
  assert.deepEqual(
    results(sync([1], [120], 2), entry, update, take(3)).at(-1),
    empty,
  );
  const valid = { watch, events: carried };
  for (const call of [
    null,
    [],
    {},
    { ...valid, extra: 1 },
    { ...valid, watch: { ...watch, extra: 1 } },
    { watch, events: [] },
    { watch, events: Array(129).fill(start) },
    { watch, events: [take(1)] },
  ])
    assert.deepEqual(inspect(call), reject);
  assert.equal(
    inspect({ watch, events: Array(128).fill(start) }).results.length,
    128,
  );
});

test("browser reuses handles already verified by the local reader", () => {
  const window = {};
  const context = { window, TextEncoder };
  for (const path of [require.resolve("../docs/catch-reader.js"), script])
    runInNewContext(readFileSync(path, "utf8"), context);
  const reader = window.CatchCarry;
  const packets = carried.map((e) =>
    window.CatchReader.parse(e[3], watch.series, e[2]),
  );
  for (const cap of [99, 100, 101, 120]) {
    const local = { ...watch, cap };
    const state = carried.reduce(
      (s, e, i) => reader.step(s, local, e, packets[i]).state,
      null,
    );
    const reply = reader.step(state, local, take(3)).reply;
    assert.equal(reply.status, cap >= 100 && cap < 120 ? "review" : "empty");
  }
});

test("CLI rejects invalid lines independently and emits only local response fields", async () => {
  const call = { watch, events: [...carried, take(3)] };
  const line = JSON.stringify(call);
  const cli = new Worker(script, { stdin: true, stdout: true, stderr: true });
  const done = Promise.all([
    once(cli, "exit"),
    text(cli.stdout),
    text(cli.stderr),
  ]);
  cli.stdin.write(Buffer.from([0xff, 10]));
  cli.stdin.write(line.padEnd(16 * 1024 * 1024 + 1, " ") + "\n");
  cli.stdin.end(line + "\n{\n" + line);
  const [[status], stdout, stderr] = await done;
  assert.equal(status, 0);
  assert.equal(stderr, "");
  assert.equal(
    stdout,
    [reject, reject, inspect(call), reject, inspect(call)]
      .map((x) => JSON.stringify(x) + "\n")
      .join(""),
  );
});
