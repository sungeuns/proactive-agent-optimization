"use strict";
// Independent wire fixtures. All seller responses, clocks, checkpoints and
// guest quotes stay in memory. No process, file or socket is opened.
const test = require("node:test");
const assert = require("node:assert/strict");
const { agent } = require("../tools/zone_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const prices = { A0: 97000, A1: 96000, A2: 95000, A3: 97000, A4: 98000 };
const preferred = ["A4", "A0", "A1", "A3", "A2"];
const items = (order = preferred) => order.map((k) => [k, "110000"]);
const config = (opts = {}) => ({
  scope: { ...scope },
  postcode: "63122",
  approved: true,
  registeredAt: 1000,
  until: 20000,
  maxAge: 10000,
  reserve: 50,
  items: items(),
  unitLimit: "98000",
  ceiling: "101000",
  maxShipping: "6000",
  strategy: "prefer",
  maxChecks: 1,
  format: "json",
  localId: "just-mine",
  ...opts,
});
const packet = ({
  format = "json",
  at = 2000,
  end = 9000,
  step = 1,
  fee = 6000,
  free = 100000,
  normal = 3000,
} = {}) => {
  const rows = Object.entries(prices).map(([k, p]) => [k, String(p)]);
  const rules = [
    ["63122", fee, free],
    ["default", normal, 100000],
  ];
  if (format === "json")
    return JSON.stringify(["zone-1", ["shop", "KR", "KRW", "winter"], step, at, end, rows, rules]);
  const lines = [
    `zone-1 shop KR KRW winter step ${step} at ${at} before ${end}`,
    "SKU Unit",
    ...rows.map((r) => r.join(" ")),
  ];
  if (format !== "price")
    lines.push(
      "Postcode Fee FreeFrom",
      ...(format === "flat" ? rules.slice(1) : rules).map((r) => r.join(" ")),
    );
  return "<pre>" + lines.join("<br>") + "</pre>";
};
const row = (name, fee = 6000, p = prices[name]) => [name, String(p), String(p + fee), String(fee)];
const reply = (r, t = 2100, rows = r.items.map((k) => row(k))) => ({
  forRequest: r,
  observedAt: t,
  postcode: r.postcode,
  rows,
});
function client(opts = {}, saved) {
  const cfg = config(opts);
  const user = agent(cfg, saved);
  const controller = new AbortController();
  const saves = [],
    requests = [],
    notices = [];
  let now = 2100;
  const run = (extra = {}) =>
    user.handle({
      text: packet({ format: cfg.format }),
      signal: controller.signal,
      clock: () => now,
      save(cp) {
        saves.push(structuredClone(cp));
      },
      quote(r) {
        requests.push(r);
        return reply(r, now);
      },
      report(n) {
        notices.push(n);
      },
      ...extra,
    });
  return {
    cfg,
    user,
    controller,
    run,
    saves,
    requests,
    notices,
    set(t) {
      now = t;
    },
  };
}

test("Exact registration, shipment cap and single-purpose quota are mandatory", () => {
  for (const changes of [
    { approved: false },
    { approved: 1 },
    { approved: undefined },
    { scope: { ...scope, edition: "x y" } },
    { scope: { ...scope, country: "US" } },
    { items: [] },
    { items: Array.from({ length: 101 }, (_, i) => ["B" + i, "110000"]) },
    { items: items(["A0", "a0"]) },
    { items: [["A0", "98000"]] },
    { items: [["A0", "110000", true]] },
    { until: 1000 },
    { reserve: 0 },
    { maxAge: 50 },
    { maxAge: 86400001 },
    { maxShipping: 6000 },
    { maxShipping: "-1" },
    { maxShipping: "06000" },
    { ceiling: "0" },
    { localId: "" },
    { format: "table" },
    { strategy: "random" },
    { strategy: "all", maxChecks: 4 },
    { strategy: "cheap", maxChecks: 2 },
    { maxChecks: 0 },
    { maxChecks: 5 },
    ...[null, undefined, "0452", "63122-0001", "1234*", "６３１２２", " 63122", 63122].map(
      (postcode) => ({ postcode }),
    ),
  ])
    assert.throws(() => agent(config(changes)));
  assert.doesNotThrow(() =>
    agent(config({ items: items(["A0"]), maxShipping: "0", postcode: "04524" })),
  );
});

test("The external cart sees one chosen item and destination, the private report omits the destination", async () => {
  const c = client();
  c.cfg.postcode = "04524";
  c.cfg.items.reverse();
  c.cfg.scope.store = "other";
  await c.run({
    quote(r) {
      assert.equal(c.saves.length, 1);
      assert.deepEqual(c.saves[0].state, [1, 9000, 2100, 1, true]);
      assert.deepEqual(r, { postcode: "63122", scope, items: ["A2"], step: 1, before: 9000 });
      assert(Object.isFrozen(r) && Object.isFrozen(r.items) && Object.isFrozen(r.scope));
      assert.throws(() => r.items.push("A1"));
      assert.throws(() => {
        r.scope.edition = "other";
      });
      return reply(r);
    },
  });
  assert.equal(c.notices.length, 1);
  assert(Object.isFrozen(c.notices[0]));
  assert.deepEqual(c.notices[0], {
    item: "A2",
    price: "95000",
    total: "101000",
    shipping: "6000",
    step: 1,
    before: 9000,
    localId: "just-mine",
  });
  assert.deepEqual(Object.keys(c.saves[0]).sort(), ["binding", "state"]);
  assert.equal(c.user.done(), true);
  await c.run();
  assert.equal(c.requests.length, 0);
  assert.equal(c.notices.length, 1);
});

test("A surcharge, lower fee and threshold change select different first choices for the same watch", async () => {
  for (const format of ["html", "json"]) {
    for (const [postcode, fee, free, normal, want, cost] of [
      ["04524", 6000, 100000, 3000, "A4", 3000],
      ["63122", 6000, 100000, 3000, "A2", 6000],
      ["63122", 3000, 100000, 6000, "A4", 3000],
      ["63122", 6000, 97000, 6000, "A4", 0],
      ["63122", 6000, 100000, 6001, "A2", 6000],
    ]) {
      const c = client({ format, postcode });
      await c.run({
        text: packet({ format, fee, free, normal }),
        quote(r) {
          assert.equal(r.postcode, postcode);
          assert.deepEqual(r.items, [want]);
          return reply(r, 2100, [row(want, cost)]);
        },
      });
      assert.deepEqual(
        c.notices.map((n) => n.item),
        [want],
      );
    }
  }
});

function* permutations(list) {
  if (list.length === 0) yield [];
  for (const item of list)
    for (const rest of permutations(list.filter((k) => k !== item))) yield [item, ...rest];
}
test("For every preference order both complete formats choose the first affordable product, not the cheapest", async () => {
  let count = 0;
  const actual = { A0: 101000, A1: 100000, A2: 99000, A3: 101000, A4: 102000 };
  for (const order of permutations(preferred)) {
    const wanted = order.find((k) => actual[k] <= 101000);
    for (const format of ["html", "json"]) {
      const c = client({ format, items: items(order) });
      await c.run({
        text: packet({ format, fee: 4000 }),
        quote(r) {
          assert.deepEqual(r.items, [wanted]);
          return reply(r, 2100, [row(wanted, 4000)]);
        },
      });
      assert.equal(c.notices[0].total, String(actual[wanted]));
      assert.equal(c.notices[0].item, wanted);
      count++;
    }
  }
  assert.equal(count, 240);
});

test("Unit-only, cheapest unit, common-rate and all-item controls spend only the allowed checks", async () => {
  for (const [format, strategy, maxChecks, asked, shown] of [
    ["price", "prefer", 1, ["A4"], []],
    ["price", "cheap", 1, ["A2"], ["A2"]],
    ["flat", "prefer", 1, ["A4"], []],
    ["price", "all", 5, preferred, ["A2"]],
  ]) {
    const c = client({ format, strategy, maxChecks });
    await c.run();
    assert.deepEqual(c.requests[0].items, asked);
    assert.deepEqual(
      c.notices.map((n) => n.item),
      shown,
    );
    assert.equal(c.saves[0].state[3], asked.length);
    assert.equal(c.user.done(), true);
  }
});

test("An all-item approval preserves preference, skips unavailable or changed units and commits only one alert", async () => {
  const c = client({ strategy: "all", format: "price", maxChecks: 5 });
  await c.run({
    quote: (r) =>
      reply(r, 2100, [
        ["A4", null, null, null],
        row("A0", 0, 96000),
        row("A1", 3000),
        row("A3", 0),
        row("A2", 0),
      ]),
  });
  assert.deepEqual(
    c.notices.map((n) => [n.item, n.total]),
    [["A1", "99000"]],
  );
  assert.deepEqual(c.saves[0].state, [1, 9000, 2100, 5, true]);
});

test("Only the newly confirmed amount is reported, including an approved fall to zero", async () => {
  for (const [fee, units] of [
    [0, "95000"],
    [3000, "98000"],
    [6000, "101000"],
    [6001, null],
  ]) {
    const c = client();
    await c.run({ quote: (r) => reply(r, 2100, [row("A2", fee)]) });
    assert.equal(c.notices[0]?.total ?? null, units);
    assert.equal(c.user.done(), true);
  }
  const c = client({ maxShipping: "0", format: "price" });
  await c.run({ quote: (r) => reply(r, 2100, [row("A4", 1)]) });
  assert.deepEqual(c.notices, []);
});

test("No affordable candidate saves a non-terminal step and can resume once in a later non-overlapping window", async () => {
  const c = client();
  const first = packet({ fee: 6001 });
  await c.run({ text: first });
  assert.deepEqual(c.saves[0].state, [1, 9000, 2100, 0, false]);
  assert(!c.user.done());
  assert.deepEqual(c.requests, []);
  const reopened = client({}, c.saves[0]);
  c.saves[0].state[4] = true;
  await reopened.run();
  assert.deepEqual(reopened.requests, []);
  reopened.set(9000);
  await reopened.run({ text: packet({ step: 3, at: 9000, end: 12000 }) });
  assert.equal(reopened.notices[0].step, 3);
  assert.deepEqual(reopened.saves[0].state, [3, 12000, 9000, 1, true]);
  const closed = client({}, reopened.saves[0]);
  assert(closed.user.done());
  await closed.run();
  assert.deepEqual([closed.requests, closed.notices, closed.saves], [[], [], []]);
});

test("A saved budget cannot be reused for a different destination, private watch, market, preference or consent", async () => {
  const c = client();
  await c.run();
  const cp = c.saves[0];
  for (const change of [
    { postcode: "04524" },
    { localId: "new" },
    { scope: { ...scope, store: "new" } },
    { scope: { ...scope, edition: "new" } },
    { until: 20001 },
    { unitLimit: "97000" },
    { ceiling: "100000" },
    { maxShipping: "5999" },
    { strategy: "cheap" },
    { strategy: "all", maxChecks: 5 },
    { items: items(preferred.toReversed()) },
    { format: "html" },
    { registeredAt: 1001 },
    { maxAge: 10001 },
    { reserve: 60 },
  ])
    assert.throws(() => agent(config(change), cp));
  for (let i = 0; i < 5; i++) {
    const bad = structuredClone(cp);
    bad.state[i] = i === 4 ? false : bad.state[i] + 1;
    assert.throws(() => agent(config(), bad));
  }
  const out = c.user.checkpoint();
  out.state[4] = false;
  assert(c.user.done());
});

test("A deadline is the intersection of subscription, maximum age and seller expiry", async () => {
  for (const [opts, before] of [
    [{}, 9000],
    [{ until: 6000 }, 6000],
    [{ maxAge: 3000 }, 5000],
  ]) {
    const silent = client(opts);
    silent.set(before - 50);
    await silent.run();
    assert.deepEqual([silent.requests, silent.notices], [[], []]);
    const right = client(opts);
    right.set(before - 51);
    await right.run();
    assert.equal(right.requests[0].before, before);
    assert.equal(right.notices[0].before, before);
    const late = client(opts);
    await late.run({
      quote(r) {
        late.set(before);
        return reply(r);
      },
    });
    assert.deepEqual(late.notices, []);
    assert(late.user.done());
  }
});

test("Already expired consent is persisted closed even with a valid seller announcement", async () => {
  const c = client({ until: 2100 });
  await c.run();
  assert.deepEqual(c.saves[0].state, [0, 1000, 2100, 0, true]);
  assert.deepEqual(c.requests, []);
  assert(client({ until: 2100 }, c.saves[0]).user.done());
});

test("Before calling the cart and the host, recheck time after saves and deferred callbacks", async () => {
  for (const [series, asked] of [
    [[2100, 8950], 0],
    [[2100, 2200, 8950], 0],
    [[2100, 2200, 2300, 2400, 9000], 1],
  ]) {
    let i = 0;
    const c = client();
    await c.run({
      clock: () => series[Math.min(i++, series.length - 1)],
      quote(r) {
        c.requests.push(r);
        return reply(r, 2300);
      },
    });
    assert.equal(c.requests.length, asked);
    assert.deepEqual(c.notices, []);
    assert(c.user.done());
  }
});

test("A quote observed between persistence and the actual request is stale", async () => {
  for (const stamp of [2019, 2020, 2029, 2030, 2040, 2041]) {
    const c = client();
    let now = 2000;
    const run = c.run({
      clock: () => (now += 10),
      quote(r) {
        assert.equal(now, 2030);
        return reply(r, stamp);
      },
    });
    if (stamp >= 2030 && stamp <= 2040) {
      await run;
      assert.equal(c.notices.length, 1);
    } else {
      await assert.rejects(run);
      assert.deepEqual(c.notices, []);
    }
  }
});

test("A stale, future, overlapping or cross-market announcement cannot spend another check", async () => {
  for (const text of [
    packet({ at: 1000 }),
    packet({ at: 2101 }),
    packet().replace("winter", "other"),
  ]) {
    const c = client();
    await assert.rejects(c.run({ text }));
    assert.deepEqual(c.requests, []);
  }
  const c = client();
  await c.run({ text: packet({ fee: 6001 }) });
  c.set(9000);
  await assert.rejects(c.run({ text: packet({ step: 2, at: 8999, end: 15000 }) }));
  assert.deepEqual(c.requests, []);
  const skew = client();
  await skew.run({ text: packet({ fee: 6001 }) });
  skew.set(2099);
  await assert.rejects(skew.run());
});

test("A quote cannot be replayed, redirected or extended with inconsistent market or quantity metadata", async () => {
  for (const alter of [
    (q) => (q.forRequest = structuredClone(q.forRequest)),
    (q) => (q.postcode = "04524"),
    (q) => (q.scope = { ...scope, store: "outside" }),
    (q) => (q.quantity = 2),
    (q) => (q.step = 2),
    (q) => (q.observedAt = 2100.5),
    (q) => (q.observedAt = 2099),
    (q) => (q.observedAt = 2101),
    (q) => (q.rows = []),
    (q) => q.rows.push(row("A0")),
    (q) => (q.rows[0] = row("A0")),
    (q) => q.rows[0].push("1"),
    (q) => (q.rows[0][1] = null),
    (q) => (q.rows[0][1] = "0"),
    (q) => (q.rows[0][2] = "100999"),
    (q) => (q.rows[0][3] = 6000),
    (q) => (q.rows[0][3] = "06000"),
    (q) => (q.rows[0][2] = "101000.0"),
    (q) => (q.rows[0][1] = "095000"),
  ]) {
    const c = client();
    await assert.rejects(
      c.run({
        quote(r) {
          const q = reply(r);
          alter(q);
          return q;
        },
      }),
    );
    assert.deepEqual(c.notices, []);
    assert(client({}, c.saves[0]).user.done());
  }
});

test("Even a valid first quote cannot be displayed from a partially mismatched batch", async () => {
  const c = client({ format: "price", strategy: "all", maxChecks: 5 });
  await assert.rejects(
    c.run({
      quote: (r) => reply(r, 2100, [row("A4", 0), row("A0"), row("A1"), row("A3"), row("A3")]),
    }),
  );
  assert.deepEqual(c.notices, []);
});

test("A lost reply, out-of-stock response or failed handoff cannot reopen the saved check", async () => {
  const error = new Error("disconnected");
  for (const [fails, hook] of [
    [false, { quote: () => null }],
    [false, { quote: (r) => reply(r, 2100, [["A2", null, null, null]]) }],
    [
      true,
      {
        quote: () => {
          throw error;
        },
      },
    ],
    [
      true,
      {
        report: () => {
          throw error;
        },
      },
    ],
  ]) {
    const c = client();
    const active = c.run(hook);
    if (fails) await assert.rejects(active, (e) => e === error);
    else await active;
    assert(c.user.done());
    const second = client({}, c.saves[0]);
    await second.run();
    assert.deepEqual([second.requests, second.notices], [[], []]);
  }
});

test("An uncertain save halts the live client with no quotation and a committed copy stays closed", async () => {
  const c = client();
  let durable;
  await assert.rejects(
    c.run({
      save(cp) {
        durable = structuredClone(cp);
        throw Error("storage");
      },
    }),
    /storage/,
  );
  assert(c.user.done());
  await c.run();
  assert.deepEqual(c.requests, []);
  assert(client({}, durable).user.done());
});

test("While a private save is outstanding concurrent handles cannot race it or refill the quota", async () => {
  const gate = Promise.withResolvers(),
    c = client();
  const first = c.run({
    save(cp) {
      c.saves.push(cp);
      return gate.promise;
    },
  });
  await assert.rejects(c.run());
  assert.deepEqual(c.requests, []);
  gate.resolve();
  await first;
  assert.equal(c.requests.length, 1);
  assert.equal(c.notices.length, 1);
});

test("Cancellation before or during the cart never hands a notice to the host", async () => {
  const reason = new Error("withdrawn");
  const early = client();
  early.controller.abort(reason);
  await assert.rejects(early.run(), (e) => e === reason);
  assert.deepEqual([early.requests, early.saves], [[], []]);
  const active = client();
  const started = Promise.withResolvers();
  const flight = active.run({
    quote(r, s) {
      started.resolve(s);
      return new Promise(() => {});
    },
  });
  const signal = await started.promise;
  active.controller.abort(reason);
  await assert.rejects(flight, (e) => e === reason);
  assert(signal.aborted);
  assert.deepEqual(active.notices, []);
  assert(client({}, active.saves[0]).user.done());
});

test("A late price correction cannot go back and inspect a more preferred item after selection", async () => {
  for (const format of ["html", "json"]) {
    const lower = client({ format });
    await lower.run({
      quote(r) {
        lower.requests.push(r);
        return reply(r, 2100, [row("A2", 3000)]);
      },
    });
    assert.deepEqual(lower.requests[0].items, ["A2"]);
    assert.deepEqual(
      lower.notices.map((n) => [n.item, n.total]),
      [["A2", "98000"]],
    );
    const higher = client({ format });
    await higher.run({ text: packet({ format, fee: 3000 }) });
    assert.deepEqual(higher.requests[0].items, ["A4"]);
    assert.deepEqual(higher.notices, []);
    const restored = client({ format }, higher.saves[0]);
    restored.set(9001);
    await restored.run({ text: packet({ format, at: 9000, end: 12000, step: 2 }) });
    assert.deepEqual([restored.requests, restored.notices], [[], []]);
  }
});

test("The advertised unit limit, total ceiling and shipping limit are independent before any private request", async () => {
  for (const [opts, fee] of [
    [{ unitLimit: "94999" }, 0],
    [{ ceiling: "94999" }, 0],
    [{ maxShipping: "2999" }, 3000],
    [{ items: items(["unknown"]) }, 0],
  ]) {
    const c = client(opts);
    await c.run({ text: packet({ fee }) });
    assert.deepEqual([c.requests, c.notices], [[], []]);
    assert.equal(c.saves[0].state[3], 0);
    assert.equal(c.user.done(), false);
  }
  const unit = client({ unitLimit: "96000", ceiling: "99000", maxShipping: "3000" });
  await unit.run({
    text: packet({ fee: 3000 }),
    quote(r) {
      assert.deepEqual(r.items, ["A1"]);
      return reply(r, 2100, [row("A1", 3000)]);
    },
  });
  assert.equal(unit.notices[0].total, "99000");
});

test("The cheapest unit strategy breaks ties by private preference and never asks about an unregistered product", async () => {
  const c = client({ items: items(["A3", "A0"]), strategy: "cheap", format: "price" });
  await c.run({
    quote(r) {
      assert.deepEqual(r.items, ["A3"]);
      return reply(r, 2100, [row("A3", 3000)]);
    },
  });
  assert.equal(c.notices[0].item, "A3");
});

test("A 100-item approval keeps independent rows and reports only the highest eligible private preference", async () => {
  const keys = Array.from({ length: 100 }, (_, i) => "part-" + i);
  const opts = { items: items(keys.toReversed()), strategy: "all", maxChecks: 100 };
  const c = client(opts);
  const body = JSON.parse(packet());
  body[5] = keys.map((k) => [k, "95000"]);
  await c.run({
    text: JSON.stringify(body),
    quote(r) {
      assert.deepEqual(r.items, keys.toReversed());
      assert.deepEqual(c.saves[0].state, [1, 9000, 2100, 100, true]);
      return reply(
        r,
        2100,
        r.items.map((k, i) => (i === 0 ? [k, null, null, null] : row(k, 6000, 95000))),
      );
    },
  });
  assert.deepEqual(
    c.notices.map((n) => n.item),
    ["part-98"],
  );
  assert(client(opts, c.saves[0]).user.done());
});
