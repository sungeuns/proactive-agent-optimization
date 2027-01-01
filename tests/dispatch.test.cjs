"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { setImmediate: yieldTurn } = require("node:timers/promises");
const { dispatch, prepare, watch } = require("../tools/stamp_agent.cjs");
const S = require("../tools/stamp.js"),
  R = require("../tools/rung.js");
const market = ["studio", "autumn", "KRW", "base"];
const modes = [
  ...S.methods,
  ...[...R.modes, "below", "paired", "belowJSON", "pairedJSON"].map((m) => R.method(m, 500)),
];
const initial = S.next(null, {
  market,
  at: 1000,
  until: 9000,
  approved: true,
  rows: [
    ["One", 9700, 301],
    ["Two", 9700, 299],
    ["Three", null, null],
  ],
});
function doc(mode, state = initial) {
  return mode.includes("/") ? R.pack(state, R.parse(mode)) : S.pack(state, mode);
}
function job(localId, method = "rung-1/totalJSON/500", item = "Two", budget = 10000) {
  const controller = new AbortController(),
    events = [];
  const config = {
    market,
    registered: 900,
    until: 9000,
    maxAge: 8000,
    feeAge: 8000,
    reserve: 100,
    approved: true,
    item,
    budget,
    localId,
    checks: 1,
    method,
  };
  return {
    controller,
    config,
    signal: controller.signal,
    events,
    clock: () => 1500,
    save(x) {
      events.push(["save", structuredClone(x)]);
    },
    quote(r, s) {
      s.throwIfAborted();
      events.push(["quote", r]);
      const f = r.item === "Two" ? 299 : 301;
      return { forRequest: r, row: [r.item, 9700, 9700 + f, f], observedAt: 1500 };
    },
    report(n, s) {
      s.throwIfAborted();
      events.push(["report", n]);
    },
  };
}
const saved = (e) => e.events.filter(([key]) => key === "save").at(-1)?.[1];
const accept = (e, payload) => watch(e.config, e.saved).accept({ ...e, ...payload });
test("every wire-equivalent method shares a complete publication and only equivalent methods can do so", async () => {
  const wires = new Map(modes.map((m) => [m, doc(m)]));
  for (const [m, text] of wires) {
    const offer = prepare(text, m);
    assert(Object.isFrozen(offer));
    assert.deepEqual(Reflect.ownKeys(offer), []);
    for (const [k, expected] of wires) {
      for (const id of ["One", "Two", "Three"]) {
        const a = job("r", k, id),
          b = job("r", k, id);
        if (expected === text) {
          assert.equal(await accept(a, { text }), await accept(b, { offer }));
          assert.deepEqual(a.events, b.events);
        } else {
          await assert.rejects(accept(b, { offer }));
          assert.deepEqual(b.events, []);
        }
      }
    }
  }
});
test("an opaque token cannot be serialized, impersonated or combined with raw text", async () => {
  const e = job("a"),
    method = e.config.method,
    text = doc(method),
    offer = prepare(text, method);
  assert.throws(() => prepare(text + " ", method));
  assert.throws(() => prepare(text, "unknown"));
  assert.throws(() => prepare(text.replace("Three", "one"), method));
  for (const input of [
    { offer, text },
    { offer: {} },
    { offer: structuredClone(offer) },
    { offer: JSON.parse(text) },
    { offer: new Proxy(offer, {}) },
    { offer: null },
    {},
  ]) {
    await assert.rejects(accept(e, input));
    assert.deepEqual(e.events, []);
  }
  const other = job("x");
  other.config.market = [...market.slice(0, 3), "other"];
  await assert.rejects(accept(other, { offer }));
  assert.equal(await accept(e, { offer }), "reported");
});
test("the same public row can be held, checked or declined independently", async () => {
  const m = R.method("totalSafe", 500),
    p = R.method("totalPossible", 500);
  const entries = [
    job("a", m, "Two", 9999),
    job("b", p, "Two", 9999),
    job("c", p, "Two", 9750),
    job("d", m, "Two", 10000),
  ];
  const text = doc(m);
  assert.deepEqual(await dispatch({ text, entries }), ["held", "reported", "over", "reported"]);
  assert.deepEqual(
    entries.map((e) => e.events.filter(([k]) => k === "quote").length),
    [0, 1, 1, 1],
  );
  for (const e of entries.slice(1)) {
    const r = e.events[1][1];
    assert.deepEqual(Object.keys(r).sort(), ["before", "item", "market", "rev"]);
    assert.ok(!Object.hasOwn(r, "localId") && !Object.hasOwn(r, "budget"));
    if (saved(e).state.done) assert.equal(e.events.at(-1)[1].localId, e.config.localId);
  }
  assert.equal(new Set(entries.map((e) => saved(e).binding)).size, 4);
  const resumed = entries.map((e) => ({ ...e, saved: saved(e), events: [] }));
  assert.deepEqual(await dispatch({ text, entries: resumed }), [
    "duplicate",
    "closed",
    "closed",
    "closed",
  ]);
  await assert.rejects(dispatch({ text, entries: [{ ...resumed[0], saved: resumed[1].saved }] }));
  const a = job("a", m, "Two", 9999);
  const tampered = text.replace("Three", "Four");
  a.saved = saved(entries[0]);
  assert.deepEqual(await dispatch({ text: tampered, entries: [a] }), ["failed"]);
  assert.deepEqual(a.events, []);
});
test("group preflight refuses collisions and incompatible members before any spend", async () => {
  const text = doc(job("x").config.method);
  for (const change of [
    (e) => (e.config.item = "Gone"),
    (e) => (e.config.approved = false),
    (e) => (e.config.market = [...market.slice(0, 3), "remote"]),
    (e) => (e.config.localId = "One"),
    (e) => (e.config.method = R.method("totalSafe", 500)),
    (e) => (e.config.method = R.method("totalJSON", 100)),
    (e) => (e.save = 0),
    (e) => (e.quote = null),
    (e) => (e.signal = {}),
    (e) => (e.saved = {}),
  ]) {
    const entries = [job("one"), job("two")];
    change(entries[1]);
    await assert.rejects(dispatch({ text, entries }));
    assert.deepEqual(
      entries.map((e) => e.events),
      [[], []],
    );
  }
  for (const parallel of [0, NaN, 1.01, 33, null])
    await assert.rejects(dispatch({ text, entries: [job("x")], parallel }));
  for (const entries of [[], Array(2001), [job("x"), null]])
    await assert.rejects(dispatch({ text, entries }));
});
test("one failure or cancellation never retries, spends a neighbor's allowance or stops the queue", async () => {
  const entries = Array.from({ length: 12 }, (_, i) => job("w" + i));
  const text = doc(entries[0].config.method);
  entries[1].save = () => {
    throw Error("private write path");
  };
  entries[2].quote = () => {
    throw Error("cart rejected");
  };
  entries[3].report = () => {
    throw Error("display unavailable");
  };
  entries[4].controller.abort();
  entries[5].clock = () => 8950;
  entries[6].quote = (forRequest) => ({
    forRequest,
    row: ["Two", 9699, 9998, 299],
    observedAt: 1500,
  });
  entries[7].quote = (forRequest) => ({
    forRequest,
    row: ["Two", null, null, null],
    observedAt: 1500,
  });
  entries[8].save = () => entries[8].controller.abort();
  const results = await dispatch({ text, entries, parallel: 2 });
  assert.deepEqual(results, [
    "reported",
    "failed",
    "failed",
    "failed",
    "aborted",
    "late",
    "changed",
    "unavailable",
    "aborted",
    "reported",
    "reported",
    "reported",
  ]);
  assert.equal(saved(entries[2]).state.spent, 1);
  assert.equal(saved(entries[3]).state.done, true);
  assert.deepEqual(
    [1, 4, 5, 8].map((i) => entries[i].events),
    [[], [], [], []],
  );
  const again = [2, 3, 6, 7].map((i) => ({ ...entries[i], saved: saved(entries[i]) }));
  assert.deepEqual(await dispatch({ text, entries: again }), Array(4).fill("closed"));
});
test("parallel limit and queued revocation are effective even with a pending first quote", async () => {
  const entries = Array.from({ length: 75 }, (_, i) => job("w" + i));
  const text = doc(entries[0].config.method);
  let active = 0,
    peak = 0;
  for (const e of entries) {
    const quote = e.quote;
    e.quote = async (r, s) => {
      peak = Math.max(peak, ++active);
      await yieldTurn();
      active--;
      return quote(r, s);
    };
  }
  const p = dispatch({ text, entries, parallel: 3 });
  entries[50].controller.abort();
  entries[60].config.approved = false;
  const results = await p;
  assert.equal(peak, 3);
  assert.equal(results[50], "aborted");
  assert.deepEqual(entries[50].events, []);
  // Config was copied at dispatch. Only an AbortSignal cancels a live job.
  assert.equal(results.filter((v) => v === "reported").length, 74);
});
test("2000 subscriptions on a 2000-row edition preserve exact order and no credentials", async () => {
  const entries = Array.from({ length: 2000 }, (_, i) => job("w" + i, undefined, "sku" + i));
  const state = S.next(null, {
    approved: true,
    market,
    at: 1000,
    until: 9000,
    rows: entries.map((e, i) => [e.config.item, i % 2 ? 12000 : 9700, 301]),
  });
  assert.deepEqual(
    await dispatch({ text: doc(entries[0].config.method, state), entries }),
    Array(2000).fill("held"),
  );
  assert(entries.every((e) => e.events.length === 1 && saved(e).state.spent === 0));
});

const { readyFirst } = require("../tools/dispatch_first.cjs");
const { newHolds } = require("../tools/dispatch_holds.cjs");

test("unit and upper reorder work, preserve output positions and never authorize a stale receipt", async () => {
  for (const mode of ["totalSafe", "totalJSON"]) {
    const method = R.method(mode, 500);
    const text = doc(method);
    for (const order of ["unit", "upper"]) {
      const entries = [
        job("a", method, "One"),
        job("b", method, "Two"),
        job("c", method, "Three"),
        job("d", method, "Two"),
        job("e", method, "Two"),
      ];
      const writes = [];
      entries[3].quote = (forRequest) => ({
        forRequest,
        row: ["Two", 9700, 10001, 301],
        observedAt: 1500,
      });
      entries[4].controller.abort();
      for (const e of entries) {
        const save = e.save;
        e.save = (v) => {
          writes.push(e.config.localId);
          return save(v);
        };
      }
      assert.deepEqual(await readyFirst({ text, entries, order, parallel: 1 }), [
        "held",
        "reported",
        "held",
        "changed",
        "aborted",
      ]);
      assert.deepEqual(
        writes,
        order === "unit" ? ["a", "b", "b", "d", "c"] : ["b", "b", "d", "a", "c"],
      );
      assert.equal(saved(entries[3]).state.done, false);
      assert.equal(saved(entries[3]).state.spent, 1);
      assert.equal(entries[1].events.at(-1)[1].total, 9999);
    }
  }
});

test("ordering rejects ambiguous approvals, other editions, non-total inputs and duplicates", async () => {
  const e = job("one");
  const text = doc(e.config.method);
  for (const v of [
    { ...e, config: { ...e.config, localId: "two", approved: false } },
    { ...e, config: { ...e.config, localId: "two", market: ["studio", "other", "KRW", "base"] } },
    { ...e, config: { ...e.config, localId: "two", method: R.method("totalPossible", 500) } },
    { ...e, config: { ...e.config, localId: "two", item: "gone" } },
    e,
  ])
    await assert.rejects(readyFirst({ entries: [e, v], text }));
  await assert.rejects(readyFirst({ entries: [e], text, order: "other" }));
  for (const m of ["stamp", R.method("paired", 500), R.method("price", 500)]) {
    await assert.rejects(readyFirst({ entries: [job("x", m)], text: doc(m) }));
  }
  assert.deepEqual(e.events, []);
});

function dbFixture(t) {
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(":memory:");
  t.after(() => db.close());
  db.exec("CREATE TABLE states (k TEXT PRIMARY KEY, record TEXT NOT NULL)");
  const queue = newHolds(db);
  const all = () =>
    db
      .prepare("SELECT k FROM states ORDER BY k")
      .all()
      .map((r) => r.k);
  return { db, queue, all };
}
async function sampleHold() {
  const e = job("w", undefined, "One");
  assert.equal(await accept(e, { text: doc(e.config.method) }), "held");
  return saved(e);
}
test("a first hold only resolves after the group commits; cancellation and spend are excluded", async (t) => {
  const { db, queue, all } = dbFixture(t);
  const x = await sampleHold();
  const a = new AbortController(),
    b = new AbortController();
  const first = queue("1", x, a.signal),
    second = queue("2", x, b.signal),
    third = queue("3", x, a.signal);
  assert.deepEqual(all(), []);
  const initial = structuredClone(x);
  x.state.spent = 1;
  b.abort();
  await assert.rejects(queue("4", x, a.signal));
  await assert.rejects(queue("5", initial, b.signal));
  await assert.rejects(second, { name: "AbortError" });
  assert.deepEqual(await Promise.all([first, third]), [2, 0]);
  assert.deepEqual(all(), ["1", "3"]);
  assert.equal(db.isTransaction, false);
  assert.deepEqual(
    JSON.parse(db.prepare("SELECT record FROM states WHERE k='1'").get().record),
    initial,
  );
  initial.state.done = true;
  await assert.rejects(queue("6", initial, a.signal));
});

test("a conflicting key rolls back the entire hold group without overwriting any live watch", async (t) => {
  const { db, queue, all } = dbFixture(t);
  const x = await sampleHold(),
    s = new AbortController().signal;
  await queue("a", x, s);
  const tries = await Promise.allSettled(["b", "a", "c"].map((k) => queue(k, x, s)));
  assert(tries.every((t) => t.status === "rejected"));
  assert.deepEqual(all(), ["a"]);
  assert.equal(db.isTransaction, false);
  db.exec("BEGIN IMMEDIATE");
  await assert.rejects(queue("d", x, s));
  assert.equal(db.isTransaction, true);
  db.exec("ROLLBACK");
  assert.equal(await queue("d", x, s), 1);
  assert.deepEqual(all(), ["a", "d"]);
});
test("the per-turn hold limit fails closed leaving other pending jobs and a new turn unaffected", async (t) => {
  const { queue, all } = dbFixture(t);
  const x = await sampleHold(),
    s = new AbortController().signal;
  const tasks = Array.from({ length: 32 }, (_, i) => queue(String(i), x, s));
  await assert.rejects(queue("another", x, s));
  assert.equal(
    (await Promise.all(tasks)).reduce((a, b) => a + b, 0),
    32,
  );
  assert.equal(await queue("another", x, s), 1);
  assert.equal(all().length, 33);
});
