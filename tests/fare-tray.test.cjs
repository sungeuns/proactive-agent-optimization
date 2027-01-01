"use strict";
// Real HTTP over the temporary loopback-only tray. The fixed cart reader
// never sees the private per-item limits, group checkpoint or local IDs.
const test = require("node:test");
const assert = require("node:assert/strict");
const { open } = require("../tools/tray.cjs");
const { group } = require("../tools/refill.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const signal = () => new AbortController().signal;
const cart = (item, fee) => [item, "97000", String(97000 + Number(fee)), fee];
function request(options) {
  const at = Date.now();
  const grants = options.map(([item, extra], i) => ({
    item,
    localId: "private-" + i,
    scope,
    format: "meter-1",
    approved: true,
    registeredStep: 0,
    registeredAt: at - 1000,
    depth: 2,
    price: "110000",
    unitLimit: "98000",
    ceiling: "103000",
    maxChecks: 1,
    until: at + 30000,
    maxAge: 20000,
    reserve: 100,
    ...extra,
  }));
  const g = group(grants);
  const rows = options.map(([item]) => [item, "97000", "100000"]);
  const text = JSON.stringify(["meter-1", Object.values(scope), 0, 1, at, at + 10000, 2, rows]);
  const tasks = g.observe(text, at);
  assert.deepEqual(
    tasks.map((t) => t.item),
    options.map(([item]) => item),
  );
  return { g, tasks };
}
async function tray(t, items, read, extra = { shipping: true }) {
  const server = await open({ scope, approved: true, items, read, ...extra });
  t.after(() => server.close());
  return server;
}

test("The shipping transport needs a boolean option and the original seller approval", async (t) => {
  for (const shipping of [null, 0, 1, "true", {}, []])
    await assert.rejects(tray(t, ["A"], () => [], { shipping }));
  await assert.rejects(tray(t, ["A"], () => [], { shipping: true, approved: false }));
});

test("Four-column replies preserve a higher, lower, unchanged or zero shipping fee and isolate sold-out items", async (t) => {
  const options = [
    ["A", { maxShipping: "6000" }],
    ["B", { maxShipping: "0" }],
    ["C", { maxShipping: "3000" }],
    ["D", { maxShipping: "6000" }],
    ["E", { maxShipping: "1000" }],
  ];
  const items = options.map(([item]) => item);
  const rows = [
    cart("A", "6000"),
    cart("B", "0"),
    cart("C", "3000"),
    ["D", null, null, null],
    cart("E", "1000"),
  ];
  let seen;
  const server = await tray(t, items, (ids, cancel) => {
    seen = ids;
    assert(Object.isFrozen(ids));
    assert(!cancel.aborted);
    return rows;
  });
  const { g, tasks } = request(options);
  const quotes = await server.quoteMany(tasks, signal());
  assert.deepEqual(seen, items);
  assert.equal(quotes[3], null);
  const [entry] = server.measure();
  const id = "x".repeat(22);
  assert.equal(entry.sent, Buffer.byteLength(JSON.stringify(["cart-fee-1", id, items])));
  assert.equal(
    entry.received,
    Buffer.byteLength(JSON.stringify(["cart-fee-1", id, quotes[0].observedAt, rows])),
  );
  const now = Date.now();
  for (const [i, task] of tasks.entries()) {
    const q = quotes[i];
    const result = g.confirm(task, q, now);
    if (i === 3) {
      assert.equal(result, null);
      continue;
    }
    const [item, price, total, shipping] = rows[i];
    assert.equal(q.forTask, task);
    assert(q.observedAt >= task.at && q.observedAt <= now);
    assert.deepEqual(q, {
      ...scope,
      item,
      price,
      total,
      shipping,
      extra: shipping,
      forTask: task,
      step: 1,
      observedAt: quotes[0].observedAt,
      quantity: 1,
      available: true,
    });
    assert.deepEqual(result, { ...task, publishedTotal: "100000", total, shipping });
  }
  assert.deepEqual(
    g.checkpoint().state[3].map((slot) => slot[1]),
    [true, true, true, false, true],
  );
});

test("A valid cart still needs both private limits, the exact unit price and a live task", async (t) => {
  const { g, tasks } = request([
    ["A", { maxShipping: "3999" }],
    ["B", { maxShipping: "4000", ceiling: "100999" }],
    ["C", { maxShipping: "4000" }],
    ["D", {}],
    ["E", { maxShipping: "4000" }],
  ]);
  const server = await tray(
    t,
    tasks.map((t) => t.item),
    () => [
      cart("A", "4000"),
      cart("B", "4000"),
      ["C", "96999", "100999", "4000"],
      cart("D", "4000"),
      cart("E", "4000"),
    ],
  );
  const quotes = await server.quoteMany(tasks, signal());
  assert.equal(quotes.length, tasks.length);
  for (const [i, q] of quotes.entries()) {
    assert.equal(q.shipping, "4000");
    assert.equal(g.confirm(tasks[i], q, i === 4 ? tasks[i].before : Date.now()), null);
  }
  assert(g.checkpoint().state[3].every(([, accepted]) => !accepted));
});

test("A malformed shipping row rejects the entire reply without counting partial carts", async (t) => {
  let second;
  const server = await tray(t, ["A", "B"], () => [cart("A", "3000"), second]);
  const { tasks } = request([
    ["A", {}],
    ["B", {}],
  ]);
  const valid = cart("B", "3000");
  for (const bad of [
    valid.slice(0, 3),
    [...valid, "extra"],
    ["B", null, null, "0"],
    ["B", null, "100000", null],
    ["B", "97000", "100001", "3000"],
    ["B", "97000", null, "3000"],
    ["B", "97000", "100000", null],
    ["B", "97000", "97000", null],
    cart("A", "3000"),
    cart("C", "3000"),
    ...[
      0,
      3000,
      true,
      "",
      "-1",
      "-0",
      "00",
      "03000",
      "3e3",
      "3000.0",
      "+3000",
      "3000 ",
      "3000\n",
      "1000000000000",
      ["3000"],
    ].map((fee) => cart("B", fee)),
  ]) {
    second = bad;
    await assert.rejects(server.quoteMany(tasks, signal()));
  }
  assert.deepEqual(server.measure(), []);
  second = valid;
  const values = await server.quoteMany(tasks, signal());
  assert.deepEqual(
    values.map((q) => q.shipping),
    ["3000", "3000"],
  );
  assert.equal(server.measure().length, 1);
});

test("A legacy three-column cart is never proof of shipping even if both totals match", async (t) => {
  for (const extra of [{}, { shipping: false }]) {
    const { g, tasks } = request([
      ["A", {}],
      ["B", { maxShipping: "3000" }],
    ]);
    let rows = [cart("A", "3000"), cart("B", "3000")];
    const server = await tray(t, ["A", "B"], () => rows, extra);
    await assert.rejects(server.quoteMany(tasks, signal()));
    rows = rows.map((r) => r.slice(0, 3));
    const quotes = await server.quoteMany(tasks, signal());
    for (const q of quotes) {
      assert.equal(q.extra, "3000");
      assert(!Object.hasOwn(q, "shipping"));
    }
    assert.equal(g.confirm(tasks[0], quotes[0], Date.now()), tasks[0]);
    assert.equal(g.confirm(tasks[1], quotes[1], Date.now()), null);
    const [entry] = server.measure();
    assert.equal(
      entry.sent,
      Buffer.byteLength(JSON.stringify(["cart-1", "x".repeat(22), ["A", "B"]])),
    );
  }
});

test("One hundred independent carts with long SKUs and twelve-digit totals fit the fee frame", async (t) => {
  const items = Array.from({ length: 100 }, (_, i) => ("I" + i).padEnd(50, "X"));
  const server = await tray(t, items, (ids) =>
    ids.map((item) => [item, "100000000000", "999999999999", "899999999999"]),
  );
  const { tasks } = request(items.map((item) => [item, {}]));
  const quotes = await server.quoteMany(tasks, signal());
  assert.deepEqual(
    quotes.map((q) => q.item),
    items,
  );
  assert(quotes.every((q) => q.shipping === "899999999999" && q.extra === q.shipping));
  assert.equal(server.measure()[0].count, 100);
});
