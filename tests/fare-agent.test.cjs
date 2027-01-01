"use strict";
// Product-level limits are private. Both the stream and the quotes in these
// tests stay in memory, including cancellation and restoration.
const test = require("node:test");
const assert = require("node:assert/strict");
const { group } = require("../tools/refill.cjs");
const { run } = require("../tools/refill_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const grant = (item = "A", options = {}) => ({
  format: "meter-1",
  scope: { ...scope },
  approved: true,
  registeredStep: 0,
  registeredAt: 1000,
  price: "110000",
  unitLimit: "98000",
  ceiling: "101000",
  item,
  localId: "mine-" + item,
  depth: 2,
  until: 10000,
  reserve: 50,
  maxAge: 900,
  maxChecks: 1,
  ...options,
});
const row = (item = "A", price = "95000", total = "98000") => [item, price, total];
const packet = (rows = [row()], step = 1, at = 2000, end = 3000) =>
  JSON.stringify(["meter-1", Object.values(scope), 0, step, at, end, 2, rows]);
const cart = (t, fee = "6000") => ({
  ...scope,
  forTask: t,
  item: t.item,
  price: t.price,
  step: t.step,
  total: String(Number(t.price) + Number(fee)),
  available: true,
  shipping: fee,
  extra: fee,
  quantity: 1,
  observedAt: t.at + 1,
});
function first(options = {}, rows = [row()]) {
  const grants = [grant("A", { maxShipping: "6000", ...options })];
  const g = group(grants);
  const [task] = g.observe(packet(rows), 2010);
  return { g, task, grants };
}

test("Absent option preserves original checkpoint bytes, task identity and strict totals", () => {
  // These three checkpoint bodies were captured with the old group implementation.
  const g = group([grant()]);
  assert.equal(
    JSON.stringify(g.checkpoint()),
    '{"state":[0,1000,1000,[[0,false,false]]],"binding":"3d5ae9bab6a5b4b8727e8e2161b82b168520696e92a966074a1f5d343f52652c"}',
  );
  const [t] = g.observe(packet(), 2010);
  assert.equal(
    JSON.stringify(g.checkpoint()),
    '{"state":[1,3000,2010,[[1,false,false]]],"binding":"7a419336a40cb97bae818945196fb0ae7aacf59d21488bc38db7ebf03aeda2f6"}',
  );
  const q = cart(t, "3000");
  delete q.shipping;
  assert.equal(g.confirm(t, q, 2012), t);
  assert.equal(
    JSON.stringify(g.checkpoint()),
    '{"state":[1,3000,2012,[[1,true,false]]],"binding":"d6246d3e83e6831b8445a181ebbc73a1252734b4df92958e1988267feaf5c981"}',
  );
  for (const fee of ["0", "6000"]) {
    const strict = group([grant()]);
    const [task] = strict.observe(packet(), 2010);
    assert.equal(strict.confirm(task, cart(task, fee), 2012), null);
  }
});

const badFees = [
  undefined,
  null,
  0,
  1,
  false,
  true,
  "",
  " ",
  "00",
  "03",
  "-1",
  "-0",
  "0.0",
  "1e3",
  "1\n",
  "1 ",
  "+1",
  "０",
  "1000000000000",
  [],
  ["1"],
  {},
];
test("A shipping cap must be an explicit canonical won amount, including zero", () => {
  for (const maxShipping of badFees) assert.throws(() => group([grant("A", { maxShipping })]));
  for (const maxShipping of ["0", "1", "999999999999"])
    assert.doesNotThrow(() => group([grant("A", { maxShipping })]));
});

test("A changed or removed cap, including an explicit free-only grant, cannot resume the old budget", () => {
  const options = [{}, { maxShipping: "0" }, { maxShipping: "6000" }, { maxShipping: "6001" }];
  for (const from of options) {
    const g = group([grant("A", from), grant("B")]);
    g.observe(packet(), 2010);
    const saved = JSON.parse(JSON.stringify(g.checkpoint()));
    for (const to of options) {
      const restore = () => group([grant("A", to), grant("B")], saved);
      if (to === from) assert.deepEqual(restore().checkpoint(), saved);
      else assert.throws(restore);
    }
  }
});

test("A confirmed fee can rise to the ceiling, fall to zero or stay the same without changing the issued task", () => {
  for (const fee of ["6000", "3000", "1", "0"]) {
    const { g, task, grants } = first({ maxShipping: fee });
    const q = cart(task, fee);
    assert(!Object.hasOwn(task, "maxShipping"));
    const result = g.confirm(task, q, 2012);
    assert.deepEqual(result, { ...task, total: q.total, publishedTotal: "98000", shipping: fee });
    assert(Object.isFrozen(result));
    assert.throws(() => {
      result.total = "98000";
    });
    q.total = "1";
    assert.equal(result.total, String(95000 + Number(fee)));
    assert.equal(task.total, "98000");
    assert.equal(g.confirm(task, cart(task, fee), 2013), null);
    assert(g.done() && group(grants, g.checkpoint()).done());
    assert.deepEqual(g.checkpoint().state[3], [[1, true, false]]);
  }
});

test("Existing boolean callers can check acceptance, including corrections and duplicates", () => {
  const { g, task } = first();
  assert.equal(g.accepts(task, cart(task), 2012), true);
  assert.equal(g.accepts(task, cart(task), 2013), false);
  const bad = first({ maxShipping: "5999" });
  assert.equal(bad.g.accepts(bad.task, cart(bad.task), 2012), false);
});

test("Proof of shipping is mandatory even if the published total matched", () => {
  for (const malformed of [...badFees, "2999", "3001"]) {
    const { g, task } = first();
    const q = { ...cart(task, "3000"), shipping: malformed };
    assert.equal(g.confirm(task, q, 2012), null);
  }
  for (const inherited of [true, false]) {
    const { g, task } = first();
    const q = cart(task, "3000");
    delete q.shipping;
    if (inherited) Object.setPrototypeOf(q, { shipping: "3000" });
    assert.equal(g.confirm(task, q, 2012), null);
  }
  const { g, task } = first({ maxShipping: "2999" });
  assert.equal(g.confirm(task, cart(task, "3000"), 2012), null);
});

test("The fee limit is independent of the final ceiling, and changing the caller's grant cannot widen it", () => {
  for (const [cap, ceiling, fee] of [
    ["5999", "101000", "6000"],
    ["6001", "101000", "6001"],
    ["0", "101000", "1"],
    ["10000", "100999", "6000"],
  ]) {
    const { g, task, grants } = first({ maxShipping: cap, ceiling });
    grants[0].maxShipping = "12000";
    grants[0].ceiling = "120000";
    assert.equal(g.confirm(task, cart(task, fee), 2012), null);
    assert.deepEqual(g.checkpoint().state[3], [[1, false, false]]);
  }
});

test("Largest supported total is exact, overflow by one won is rejected", () => {
  for (const fee of ["999999904999", "999999905000"]) {
    const { g, task } = first({ maxShipping: "999999999999", ceiling: "999999999999" });
    const r = g.confirm(task, cart(task, fee), 2012);
    if (fee === "999999904999") assert.equal(r.total, "999999999999");
    else assert.equal(r, null);
  }
});

test("Reject wrong identity, scope, task, unit, quantity, stock, arithmetic and quote age once per reservation", () => {
  for (const bad of [
    null,
    { item: "B" },
    { step: 2 },
    { store: "other" },
    { edition: "new" },
    { currency: "USD" },
    { country: "US" },
    { quantity: 2 },
    { quantity: "1" },
    { available: false },
    { available: 1 },
    { price: "94000", total: "100000" },
    { price: "96000", shipping: "5000", extra: "5000" },
    { extra: "5000" },
    { extra: 6000 },
    { total: "100999" },
    { total: 101000 },
    { total: "0101000" },
    { observedAt: 2009 },
    { observedAt: 2013 },
    { observedAt: 2010.5 },
    { observedAt: NaN },
    { forTask: null },
  ]) {
    const { g, task } = first();
    const q = bad && { ...cart(task), ...bad };
    assert.equal(g.confirm(task, q, 2012), null);
    assert.equal(g.confirm(task, cart(task), 2013), null);
    assert(g.done());
    assert.deepEqual(g.checkpoint().state[3], [[1, false, false]]);
  }
});

test("A cloned request cannot consume the real reservation or identify its quote", () => {
  const { g, task } = first();
  const clone = { ...task };
  assert.equal(g.confirm(clone, cart(clone), 2012), null);
  assert(!g.done());
  assert.equal(g.confirm(task, cart(clone), 2012), null);
  assert(g.done());
});

test("Expiry, local consent and fresh-quote deadlines are all exclusive", () => {
  for (const [options, expected] of [
    [{ maxAge: 4000 }, 3000],
    [{ maxAge: 4000, until: 2400 }, 2400],
    [{}, 2900],
  ]) {
    for (const delta of [-1, 0]) {
      const { g, task } = first(options);
      assert.equal(task.before, expected);
      assert.equal(Boolean(g.confirm(task, cart(task), expected + delta)), delta < 0);
    }
  }
  for (const now of [2010, 2011.1, NaN]) {
    const { g, task } = first();
    assert.equal(g.confirm(task, cart(task), now), null);
  }
});

test("Application stop, failed tasks, clock reversal and newer publications cancel old corrections", () => {
  for (const action of ["stop", "fail", "clock", "newer"]) {
    const { g, task } = first({ maxChecks: 2 });
    if (action === "stop") g.stop();
    if (action === "fail") g.fail(task);
    if (action === "clock") g.observe(packet(), 2015);
    if (action === "newer") g.observe(packet([row()], 2, 3000, 4000), 3010);
    assert.equal(g.confirm(task, cart(task), action === "newer" ? 3011 : 2012), null);
  }
});

test("Public unit and delivered ceilings still gate cart use, only a new publication can unlock it", () => {
  const grants = ["A", "B", "C"].map((item) => grant(item, { maxShipping: "6000" }));
  const g = group(grants);
  const tasks = g.observe(
    packet([row("A", "95000", "101001"), row("B", "98001", "98001"), row("C", "95000", "101000")]),
    2010,
  );
  assert.deepEqual(
    tasks.map((x) => x.item),
    ["C"],
  );
  assert.deepEqual(
    g.checkpoint().state[3].map((x) => x[0]),
    [0, 0, 1],
  );
  assert.equal(g.confirm(tasks[0], cart(tasks[0], "3000"), 2012).total, "98000");
  const next = g.observe(packet([row("A"), row("B"), row("C")], 2, 3000, 4000), 3010);
  assert.deepEqual(
    next.map((x) => x.item),
    ["A", "B"],
  );
});

test("One failed attempt can use only the remaining approved check after restart", () => {
  const { g, task, grants } = first({ maxChecks: 2 });
  assert.equal(g.confirm(task, cart(task, "6001"), 2012), null);
  const restored = group(grants, g.checkpoint());
  assert.equal(restored.resumeAt(), 3000);
  assert.equal(restored.confirm(task, cart(task), 2013), null);
  const [retry] = restored.observe(packet([row()], 2, 3000, 4000), 3010);
  assert.equal(restored.confirm(retry, cart(retry), 3012).total, "101000");
  assert.deepEqual(restored.checkpoint().state[3], [[2, true, false]]);
  assert(group(grants, restored.checkpoint()).done());
});

// Exercise the production reader, checkpoint and report paths with a single
// in-memory SSE response. No ports, seller accounts or external services.
function observer(t, overrides = {}) {
  const start = Date.now() - 100;
  const grants = ["A", "B", "C", "D", "E"].map((item, i) =>
    grant(item, {
      registeredAt: start - 1000,
      until: start + 20000,
      maxAge: 10000,
      ...(i === 1 || i === 2 ? {} : { maxShipping: i === 3 ? "5999" : "6000" }),
    }),
  );
  const file = packet(
    grants.map((c) => row(c.item)),
    1,
    start,
    start + 10000,
  );
  const calls = [],
    reports = [],
    copies = [];
  const controller = new AbortController();
  t.mock.method(globalThis, "fetch", async (url, { signal }) => {
    assert.equal(url, "http://127.0.0.1:4782/offers");
    const body = new ReadableStream({
      start(stream) {
        stream.enqueue(Buffer.from("retry: 1000\n: open\n\ndata: " + file + "\n\n"));
        signal.addEventListener("abort", () => stream.close(), { once: true });
      },
    });
    return {
      url,
      status: 200,
      headers: new Headers({ "content-type": "text/event-stream; charset=utf-8" }),
      body,
    };
  });
  const quote = (task) => {
    assert.equal(copies[0].state[3].filter(([n]) => n === 1).length, 5);
    calls.push(task);
    assert(!("maxShipping" in task) && !("ceiling" in task));
    return {
      ...cart(task, task.item === "B" ? "3000" : task.item === "E" ? "0" : "6000"),
      observedAt: Date.now(),
    };
  };
  const report = (tasks) => {
    assert(tasks.every(Object.isFrozen));
    for (const task of tasks) {
      const i = grants.findIndex((g) => g.item === task.item);
      assert(copies.at(-1).state[3][i][1]);
      assert.equal(Object.hasOwn(task, "maxShipping"), false);
    }
    reports.push(tasks);
  };
  const options = {
    port: 4782,
    grants,
    signal: controller.signal,
    retries: 0,
    timeoutMs: 3000,
    save(cp) {
      copies.push(structuredClone(cp));
    },
    ...overrides,
  };
  return { options, copies, calls, controller, quote, report, reports };
}
for (const mode of ["individual", "batch", "split"]) {
  test(
    "The host gets each corrected amount after saving the closed watches via " + mode,
    async (t) => {
      const f = observer(t);
      const many = mode !== "individual";
      await run({
        ...f.options,
        ...(many
          ? {
              quoteMany: (tasks) => tasks.map(f.quote),
              reportMany(tasks) {
                assert(Object.isFrozen(tasks));
                f.report(tasks);
              },
              reportSize: mode === "batch" ? 25 : 2,
            }
          : { quote: f.quote, report: (task) => f.report([task]) }),
      });
      assert.deepEqual(
        f.calls.map((t) => t.total),
        Array(5).fill("98000"),
      );
      assert.deepEqual(
        f.reports.map((x) => x.length),
        mode === "individual" ? [1, 1, 1] : mode === "batch" ? [3] : [2, 1],
      );
      const items = f.reports.flat();
      assert.deepEqual(
        items.map((t) => [t.item, t.total, t.shipping, t.publishedTotal]),
        [
          ["A", "101000", "6000", "98000"],
          ["B", "98000", undefined, undefined],
          ["E", "95000", "0", "98000"],
        ],
      );
      assert.equal(items[1], f.calls[1]);
      assert.equal(f.copies.length, 1 + f.reports.length);
      assert(group(f.options.grants, f.copies.at(-1)).done());
      assert.deepEqual(
        f.copies.at(-1).state[3].map((x) => x[1]),
        [true, true, false, false, true],
      );
    },
  );
}
test("Cancellation after saving the closed watches prevents host delivery and duplicate checks", async (t) => {
  const f = observer(t);
  await assert.rejects(
    run({
      ...f.options,
      quoteMany: (tasks) => tasks.map(f.quote),
      reportMany: f.report,
      save(cp) {
        f.options.save(cp);
        if (f.copies.length === 2) f.controller.abort();
      },
    }),
    { name: "AbortError" },
  );
  assert.equal(f.copies.length, 2);
  assert.deepEqual(f.reports, []);
  assert(group(f.options.grants, f.copies.at(-1)).done());
});
