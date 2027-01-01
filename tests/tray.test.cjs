"use strict";
// Exercise the public tray API over its actual in-process loopback connection.
const test = require("node:test"),
  assert = require("node:assert/strict");
const { open } = require("../tools/tray.cjs"),
  { group } = require("../tools/refill.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const signal = () => new AbortController().signal;
const row = (id) => [id, "97000", "100000"];
const read = (names) => names.map(row);
const config = (extra = {}) => ({ scope, items: ["A", "B"], approved: true, read, ...extra });
const tasks = (names = ["A", "B"], extra = {}) => {
  const at = Date.now() - 1;
  return names.map((item) =>
    Object.freeze({
      ...scope,
      item,
      at,
      before: at + 4000,
      step: 1,
      price: "97000",
      total: "100000",
      ...extra,
    }),
  );
};
async function tray(t, extra = {}) {
  const server = await open(config(extra));
  t.after(() => server.close());
  return server;
}

test("Opening requires explicit consent and a bounded list of unique domestic SKUs", async (t) => {
  for (const patch of [
    { approved: false },
    { approved: 1 },
    { read: null },
    { scope: { ...scope, country: "US" } },
    { scope: { ...scope, currency: "USD" } },
    { items: [] },
    { items: ["A", "a"] },
    { items: ["A?"] },
    { items: Array.from({ length: 101 }, (_, i) => "A" + i) },
  ])
    await assert.rejects(tray(t, patch));
});

test("A request cannot cross markets, clocks, steps, deadlines or the original approved list", async (t) => {
  let reads = 0;
  const items = ["A", "B"],
    server = await tray(t, {
      items,
      read: (names) => {
        reads++;
        return read(names);
      },
    });
  items.push("C");
  const [a, b] = tasks();
  const invalid = [
    [],
    [a, a],
    tasks(["C"]),
    tasks(["a"]),
    tasks(["A"], { step: 0 }),
    tasks(["A"], { at: Date.now() + 60000 }),
    tasks(["A"], { before: Date.now() }),
    tasks(["A"], { before: Date.now() + 86460000 }),
    tasks(["A"], { before: NaN }),
    tasks(["A"], { step: 1.5 }),
    ...[
      { at: b.at - 1 },
      { before: b.before - 1 },
      { step: 2 },
      { store: "elsewhere" },
      { edition: "summer" },
      { currency: "USD" },
    ].map((change) => [a, { ...b, ...change }]),
  ];
  for (const set of invalid) await assert.rejects(server.quoteMany(set, signal()));
  await assert.rejects(server.quoteMany([a], null));
  await assert.rejects(server.quoteMany([a], AbortSignal.abort()));
  assert.equal(reads, 0);
  assert.deepEqual(server.measure(), []);
  assert.equal((await server.quoteMany([a], signal()))[0].forTask, a);
  assert.equal(reads, 1);
});

test("A batch of 100 preserves order, identity, separate shipping and an isolated traffic ledger", async (t) => {
  const items = Array.from({ length: 100 }, (_, i) => "I" + i);
  const ordered = items.toReversed();
  const server = await tray(t, {
    items,
    read: (names, cancel) => {
      assert(Object.isFrozen(names));
      assert(!cancel.aborted);
      return names.map((id, i) => [id, String(90000 + i), String(90000 + i * 2)]);
    },
  });
  const request = tasks(ordered);
  const values = await server.quoteMany(request, signal());
  assert.equal(values.length, items.length);
  for (const [i, q] of values.entries()) {
    assert.equal(q.forTask, request[i]);
    assert.deepEqual(q, {
      ...scope,
      item: ordered[i],
      step: 1,
      forTask: request[i],
      quantity: 1,
      available: true,
      price: String(90000 + i),
      total: String(90000 + i * 2),
      extra: String(i),
      observedAt: values[0].observedAt,
    });
    assert(q.observedAt >= request[i].at && q.observedAt <= Date.now());
  }
  await server.quoteMany(tasks(["I3"], { step: 2 }), signal());
  const ledger = server.measure();
  assert.deepEqual(
    ledger.map((e) => [e.count, e.reuse]),
    [
      [100, false],
      [1, true],
    ],
  );
  const id = "x".repeat(22); // Base64url length of one fresh 16-byte request ID.
  assert.equal(ledger[0].sent, Buffer.byteLength(JSON.stringify(["cart-1", id, ordered])));
  assert.equal(
    ledger[0].received,
    Buffer.byteLength(
      JSON.stringify([
        "cart-1",
        id,
        values[0].observedAt,
        values.map((q) => [q.item, q.price, q.total]),
      ]),
    ),
  );
  for (const e of ledger) assert(e.request > e.sent && e.response > e.received);
  ledger[0].count = 0;
  ledger.pop();
  assert.deepEqual(
    server.measure().map((e) => e.count),
    [100, 1],
  );
});

test("Wrong ordering, duplicate SKUs, invalid amounts and incomplete rows cannot yield partial carts", async (t) => {
  let reply;
  const server = await tray(t, { read: () => reply });
  for (const bad of [
    [row("B"), row("A")],
    [row("A"), row("A")],
    [row("A")],
    [row("A"), row("B"), row("C")],
    [row("A"), ["B", null, "97000"]],
    [row("A"), ["B", "97000", "96000"]],
    [row("A"), ["B", 97000, 100000]],
    [row("A"), ["B", "097000", "100000"]],
    [row("A"), row("C")],
    null,
  ]) {
    reply = bad;
    await assert.rejects(server.quoteMany(tasks(), signal()));
  }
  assert.deepEqual(server.measure(), []);
  reply = [row("A"), ["B", null, null]];
  const q = await server.quoteMany(tasks(), signal());
  assert.equal(q[0].item, "A");
  assert.equal(q[1], null);
  assert.equal(server.measure().length, 1);
});

test("The group denies a stale but affordable quote, a foreign task and an unavailable item", async (t) => {
  const items = ["A", "B", "C", "D"],
    now = Date.now();
  const grants = items.map((item) => ({
    scope,
    item,
    localId: "id" + item,
    approved: true,
    format: "meter-1",
    depth: 2,
    registeredAt: now - 2000,
    registeredStep: 0,
    until: now + 10000,
    maxAge: 4000,
    reserve: 20,
    maxChecks: 1,
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
  }));
  const g = group(grants);
  const packet = JSON.stringify([
    "meter-1",
    Object.values(scope),
    0,
    1,
    now,
    now + 5000,
    2,
    items.map(row),
  ]);
  const batch = g.observe(packet, now);
  g.checkpoint();
  const server = await tray(t, {
    items,
    read: () => [["A", "97000", "99000"], row("B"), ["C", null, null], row("D")],
  });
  const q = await server.quoteMany(batch, signal());
  assert.equal(q[0].extra, "2000");
  assert.equal(g.accepts(batch[0], q[0], Date.now()), false);
  assert.equal(g.accepts(batch[1], q[3], Date.now()), false);
  assert.equal(g.accepts(batch[2], q[2], Date.now()), false);
  assert(g.accepts(batch[3], q[3], Date.now()));
  assert(g.done());
});

test("Only one lookup may run at a time and caller abort releases the next lookup", async (t) => {
  const active = Promise.withResolvers();
  let reads = 0;
  const server = await tray(t, {
    read: (names, s) => {
      if (++reads === 1) {
        active.resolve(s);
        return new Promise(() => {});
      }
      return read(names);
    },
  });
  const controller = new AbortController();
  const first = server.quoteMany(tasks(), controller.signal);
  const pending = await active.promise;
  await assert.rejects(server.quoteMany(tasks(), signal()));
  assert.equal(reads, 1);
  controller.abort();
  await assert.rejects(first);
  assert(pending.aborted);
  assert.deepEqual(server.measure(), []);
  const q = await server.quoteMany(tasks(["B"]), signal());
  assert.equal(q[0].item, "B");
  assert.equal(reads, 2);
});

test("The local deadline cancels an unresponsive read without external intervention", async (t) => {
  let active;
  const server = await tray(t, {
    read: (_, s) => {
      active = s;
      return new Promise(() => {});
    },
  });
  await assert.rejects(server.quoteMany(tasks(["A"], { before: Date.now() + 300 }), signal()));
  assert(active.aborted);
  assert.deepEqual(server.measure(), []);
});

test("Closing interrupts a live read, is idempotent and permanently rejects new work", async (t) => {
  const active = Promise.withResolvers();
  const server = await tray(t, {
    read: (_, s) => {
      active.resolve(s);
      return new Promise(() => {});
    },
  });
  const pending = assert.rejects(server.quoteMany(tasks(), signal()));
  const live = await active.promise;
  await server.close();
  await pending;
  assert(live.aborted);
  await server.close();
  await assert.rejects(server.quoteMany(tasks(), signal()));
  assert.deepEqual(server.measure(), []);
});
