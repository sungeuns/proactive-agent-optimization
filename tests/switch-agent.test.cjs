"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { agent } = require("../tools/switch_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const base = {
  scope,
  postcode: "04524",
  item: "X37",
  approved: true,
  localId: "private",
  price: "11000",
  ceiling: "10000",
  unitLimit: "9800",
  maxShipping: "301",
  maxChecks: 1,
  registeredAt: 1000,
  until: 12000,
  maxAge: 8000,
  reserve: 50,
  format: "json",
};

// Handwritten wire examples, independent of the seller encoder.
function frame({
  step = 1,
  at = 2000,
  end = 9000,
  unit = 9737,
  cls = 1,
  fee = 0,
  absent = false,
  format = "json",
} = {}) {
  const items = absent ? [] : [["X37", String(unit), cls]];
  if (format === "json")
    return JSON.stringify([
      "switch-1",
      ["shop", "KR", "KRW", "winter"],
      step,
      at,
      end,
      items,
      [
        ["04524", 301, fee, 20000],
        ["default", 301, 301, 20000],
      ],
    ]);
  const lines = [
    ["switch-1 shop KR KRW winter revision", step, "from", at, "until", end].join(" "),
  ];
  if (format === "price") lines.push("SKU Price", ...items.map((r) => r.slice(0, 2).join(" ")));
  else
    lines.push(
      "SKU Price Class",
      ...items.map((r) => r.join(" ")),
      "Postcode Standard Class1 FreeFrom",
      "04524 301 " + fee + " 20000",
      "default 301 301 20000",
    );
  return "<pre>" + lines.join("<br>") + "</pre>";
}
function receipt(r, t = 2100, p = 9737, f = 0) {
  return {
    forRequest: r,
    postcode: r.postcode,
    observedAt: t,
    row: ["X37", String(p), String(p + f), String(f)],
  };
}
function client(changes = {}, saved) {
  const cfg = { ...base, ...changes };
  const user = agent(cfg, saved),
    control = new AbortController();
  const state = { user, control, saves: [], requests: [], shown: [], now: 2100 };
  state.run = (opts = {}, extra = {}) =>
    user.handle({
      signal: control.signal,
      clock: () => state.now,
      text: frame({ format: cfg.format, ...opts }),
      save(cp) {
        state.saves.push(structuredClone(cp));
      },
      quote(r) {
        state.requests.push(r);
        return receipt(r, state.now, opts.unit, opts.fee);
      },
      report(n) {
        state.shown.push(n);
      },
      ...extra,
    });
  return state;
}

test("Switch requires single-item approval and bounded Korean money, time and destination", () => {
  for (const key of Object.keys(base)) assert.throws(() => client({ [key]: undefined }), key);
  for (const patch of [
    { approved: 1 },
    { postcode: 4524 },
    { postcode: "0452*" },
    { price: "9800" },
    { maxShipping: "0301" },
    { until: 1000 },
    { maxAge: 86400001 },
    { maxChecks: 2 },
    { reserve: 0 },
    { format: "flat" },
  ])
    assert.throws(() => client(patch));
});

test("Switch over-budget estimate, removal, missed revision and recovery preserve one check for a corrected offer", async () => {
  for (const format of ["json", "html"]) {
    const a = client({ format });
    await a.run({ cls: 0 });
    await a.run({ cls: 0 });
    await a.run({ step: 3, absent: true, at: 2050 });
    assert.equal(a.saves.length, 2);
    assert.equal(a.requests.length, 0);
    assert(!a.user.done());
    const b = client({ format }, a.saves.at(-1));
    await b.run({ step: 2 });
    await b.run({ step: 3, absent: true, at: 2050 });
    assert.equal(b.saves.length, 0);
    await b.run({ step: 5, at: 2060 });
    assert.deepEqual(b.requests, [
      { scope, postcode: "04524", item: "X37", step: 5, before: 9000 },
    ]);
    assert(Object.isFrozen(b.requests[0]) && Object.isFrozen(b.requests[0].scope));
    assert.deepEqual(b.shown, [
      {
        localId: "private",
        step: 5,
        item: "X37",
        price: "9737",
        shipping: "0",
        total: "9737",
        before: 9000,
      },
    ]);
    const c = client({ format }, b.saves[0]);
    assert(c.user.done());
    await c.run({ step: 6, at: 2100 });
    assert.deepEqual([c.saves, c.requests, c.shown], [[], [], []]);
  }
});

test("Switch fallback quote is never inferred from a cheaper exception, but price alone can spend the check", async () => {
  const c = client({ postcode: "63122" });
  await c.run();
  assert.equal(c.requests.length, 0);
  const simple = client({ format: "price" });
  await simple.run({ fee: 301 });
  await simple.run({ step: 2, fee: 0 });
  assert.equal(simple.requests.length, 1);
  assert.equal(simple.shown.length, 0);
});

test("Switch checks independent inclusive unit, total and freight boundaries against actual and estimated amounts", async () => {
  for (const unit of [9699, 9700, 9701, 9799, 9800, 9801])
    for (const fee of [0, 199, 200, 201, 299, 300, 301, 302])
      for (const charged of [0, 200, 300, 301, 302]) {
        const eligible = (f) => unit <= 9800 && f <= 301 && BigInt(unit) + BigInt(f) <= 10000n;
        const c = client();
        let requests = 0;
        await c.run(
          { unit, fee },
          {
            quote(r) {
              requests++;
              return receipt(r, 2100, unit, charged);
            },
          },
        );
        assert.equal(requests, Number(eligible(fee)));
        const expected = eligible(fee) && eligible(charged) ? [String(unit + charged)] : [];
        assert.deepEqual(
          c.shown.map((n) => n.total),
          expected,
        );
      }
});

test("Switch later fee correction can help a stale watch but cannot reopen the deadline", async () => {
  const c = client({ maxAge: 500 });
  c.now = 2500;
  await c.run();
  assert(!c.user.done());
  await c.run({ step: 2, at: 2400 });
  assert.equal(c.shown[0].before, 2900);
  for (const [until, now] of [
    [7000, 7000],
    [12000, 9000],
  ]) {
    const d = client({ until });
    d.now = now;
    await d.run();
    assert(d.user.done());
    assert(client({ until }, d.user.checkpoint()).user.done());
    assert.deepEqual([d.requests, d.shown], [[], []]);
  }
});

test("Switch reserve is exclusive; the earliest of registration, sale or age controls final delivery", async () => {
  for (const [options, end] of [
    [{}, 9000],
    [{ maxAge: 3000 }, 5000],
    [{ until: 4000 }, 4000],
  ]) {
    const c = client(options);
    c.now = end - 50;
    await c.run();
    assert.equal(c.requests.length, 0);
    for (const delta of [-1, 0, 1]) {
      const d = client(options);
      await d.run(
        {},
        {
          quote(r) {
            assert.equal(r.before, end);
            d.now = end + delta;
            return receipt(r);
          },
        },
      );
      assert.equal(d.shown.length, Number(delta < 0));
    }
  }
});

test("Switch refuses conflicting replay, revised deadline, future and backward timestamps", async () => {
  for (const input of [
    { step: 1 },
    { step: 2, end: 9001 },
    { step: 2, at: 1999 },
    { step: 2, at: 2101 },
  ]) {
    const c = client();
    await c.run({ cls: 0 });
    await assert.rejects(c.run(input));
    assert(c.user.done());
    assert.equal(c.requests.length, 0);
  }
  const c = client();
  await c.run({ cls: 0 });
  c.now--;
  await assert.rejects(c.run({ step: 2 }));
});

test("Switch restoration binds every authorization field and detects edited state", async () => {
  const c = client();
  await c.run({ cls: 0 });
  const [cp] = c.saves;
  for (const patch of [
    { localId: "p" },
    { postcode: "63122" },
    { item: "X38" },
    { format: "price" },
    { maxShipping: "0" },
    { scope: { ...scope, edition: "next" } },
    { until: 13000 },
  ]) {
    assert.throws(() => client(patch, cp));
  }
  cp.state[0]++;
  assert.throws(() => client({}, cp));
});

test("Switch checks the exact receipt owner, shape, item and actual invocation time", async () => {
  for (const mutate of [
    (q) => (q.postcode = "63122"),
    (q) => (q.other = true),
    (q) => delete q.row,
    (q) => (q.forRequest = { ...q.forRequest }),
    (q) => (q.row[0] = "X38"),
    (q) => q.row.pop(),
    (q) => q.observedAt--,
    (q) => q.observedAt++,
    (q) => (q.row = [q.row[0], null, null, "0"]),
    (q) => {
      const { postcode, row } = q;
      delete q.postcode;
      delete q.row;
      q["postcode,row"] = true;
      Object.setPrototypeOf(q, { postcode, row });
    },
  ]) {
    const c = client();
    await assert.rejects(
      c.run(
        {},
        {
          save() {
            c.now = 2200;
          },
          quote(r) {
            const q = receipt(r, c.now);
            mutate(q);
            return q;
          },
        },
      ),
      String(mutate),
    );
    assert.equal(c.shown.length, 0);
  }
});

test("Switch suppresses missing stock, price drift and invalid cart arithmetic after spending once", async () => {
  for (const row of [
    ["X37", null, null, null],
    ["X37", "9736", "9736", "0"],
    ["X37", "9737", "9738", "0"],
    ["X37", "9737", "9737", "00"],
  ]) {
    const c = client();
    await c.run({}, { quote: (r) => ({ ...receipt(r), row }) });
    assert(c.user.done());
    assert.equal(c.shown.length, 0);
  }
});

test("Switch failed or slow checkpoint prevents a private request", async () => {
  const a = client();
  await assert.rejects(
    a.run(
      {},
      {
        save() {
          throw Error("storage");
        },
      },
    ),
    /storage/,
  );
  assert(a.user.done());
  assert.equal(a.requests.length, 0);
  const b = client();
  await b.run(
    {},
    {
      save() {
        b.now = 8950;
      },
    },
  );
  assert.equal(b.requests.length, 0);
});

for (const target of ["quote", "report"])
  test("Switch cancels pending " + target + " without granting a second check", async () => {
    const c = client(),
      entered = Promise.withResolvers(),
      pending = Promise.withResolvers();
    const work = c.run(
      {},
      {
        [target](value, signal) {
          entered.resolve([value, signal]);
          return pending.promise;
        },
      },
    );
    const [value, signal] = await entered.promise;
    assert.equal(c.saves.length, 1);
    await assert.rejects(c.run({ step: 2 }));
    c.control.abort();
    await assert.rejects(work, { name: "AbortError" });
    assert(signal.aborted);
    pending.resolve(target === "quote" ? receipt(value) : undefined);
    await Promise.resolve();
    assert.equal(c.shown.length, 0);
    const after = client({}, c.saves[0]);
    await after.run({ step: 2 });
    assert.deepEqual([after.requests, after.shown], [[], []]);
  });

test("Switch only the shipping fee, then accept an exact-budget correction after reconnection", async () => {
  const a = client();
  await a.run({ fee: 264 });
  assert.deepEqual(a.requests, []);
  const b = client({}, a.saves[0]);
  b.now = 4000;
  await b.run({ step: 2, at: 3999, fee: 263 });
  assert.equal(b.requests.length, 1);
  assert.equal(b.shown[0].total, "10000");
  assert.equal(b.shown[0].shipping, "263");
});

test("Switch replay does not renew an unchanged publication or its fixed deadline", async () => {
  const a = client();
  await a.run({ cls: 0 });
  const b = client({}, a.saves[0]);
  b.now = 9000;
  await b.run({ cls: 0 });
  assert(b.user.done());
  assert.deepEqual([b.requests, b.shown], [[], []]);
  assert(client({}, b.user.checkpoint()).user.done());
});
