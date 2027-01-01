"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { rule, preview } = require("../tools/patience.js");
const { start } = require("../tools/twin_agent.cjs");

const sample = (name) => readFileSync(join(__dirname, "../examples/twin", name + ".csv"), "utf8");
const baseline = sample("before"),
  current = sample("after");
const budget = Object.freeze({ ceiling: "101500", minFee: "2500" });
const scope = { store: "one-local-shop", currency: "KRW" };
const begin = (extra = {}, saved) =>
  start(
    {
      ...scope,
      baseline,
      registeredAt: 10,
      expiresAt: 100,
      maxAge: 10,
      approved: [1, 2, 3],
      budget,
      ...extra,
    },
    saved,
  );
const observe = (observedAt = 20, extra = {}) => ({
  ...scope,
  current,
  limit: 1,
  observedAt,
  now: observedAt,
  ...extra,
});
const quote = (extra = {}) => ({
  ...scope,
  before: 3,
  observedAt: 22,
  quantity: 1,
  available: true,
  price: "99000",
  extra: "2500",
  total: "101500",
  ...extra,
});
const ids = (tasks) => tasks.map((t) => t.before);
const checkpoint = (s) => JSON.parse(JSON.stringify(s.checkpoint()));
const example = (approved) => preview(baseline, current, "KRW", { ...budget, approved });

test("money uses exact currency precision, including prices beyond Number's safe minor units", () => {
  for (const currency of ["JPY", "KRW"]) {
    const b = rule(currency, { ceiling: "101500.00", minFee: "2500.0" });
    assert.equal(b.ceiling, "101500");
    assert.equal(b.minFee, "2500");
    assert.equal(b.permits("99000"), true);
    assert.equal(b.permits("99001"), false);
    assert.equal(b.minimum("99000.00"), "101500");
    assert.throws(() => b.minimum("99000.01"));
    assert.throws(() => rule(currency, { ceiling: "101500.10" }));
  }
  for (const currency of ["MYR", "USD", "EUR"]) {
    const b = rule(currency, { ceiling: "999999999999999.99", minFee: "0.01" });
    assert.equal(b.minimum("999999999999999.98"), b.ceiling);
    assert.equal(b.permits("999999999999999.98"), true);
    assert.equal(b.permits("999999999999999.99"), false);
    assert.equal(b.minimum("999999999999999.99"), "1000000000000000.00");
    const q = quote({ currency, price: "999999999999999.98", extra: "0.01", total: b.ceiling });
    assert.equal(b.verify(q.price, q), true);
    assert.equal(b.verify(q.price, { ...q, total: q.price }), false);
    assert.equal(rule(currency, { ceiling: "1.5" }).minFee, "0.00");
  }
});

test("an exhaustive small integer oracle agrees at both sides of every ceiling", () => {
  for (const currency of ["KRW", "MYR"]) {
    const money = currency === "KRW" ? String : (n) => "0." + String(n).padStart(2, "0");
    for (let cap = 1; cap <= 12; cap++)
      for (let floor = 0; floor < cap; floor++) {
        const b = rule(currency, { ceiling: money(cap), minFee: money(floor) });
        for (let unit = 1; unit <= 14; unit++) {
          const price = money(unit);
          assert.equal(b.minimum(price), money(unit + floor));
          assert.equal(b.permits(price), unit + floor <= cap);
          for (const extra of [0, floor, floor + 1]) {
            const q = quote({ currency, price, extra: money(extra), total: money(unit + extra) });
            assert.equal(b.verify(price, q), unit + extra <= cap);
            assert.equal(b.verify(price, { ...q, total: money(unit + extra + 1) }), false);
          }
        }
      }
  }
});

test("reject malformed budgets, negative fees and implicit numeric coercion", () => {
  for (const invalid of [
    false,
    true,
    null,
    1,
    [],
    {},
    "",
    "-1",
    " 1",
    "1 ",
    "+1",
    "1e3",
    "1,500",
    "001",
    "0.001",
    "1.",
    "１２",
    "1000000000000000",
  ]) {
    assert.throws(() => rule("USD", { ceiling: invalid }));
    assert.throws(() => rule("USD", { ceiling: "5000", minFee: invalid }));
    assert.throws(() => rule("USD", { ceiling: "5000" }).permits(invalid));
  }
  for (const currency of ["", "krw", "GBP", null]) assert.throws(() => rule(currency, budget));
  for (const bad of [
    {},
    { ceiling: "0" },
    { ceiling: "1", minFee: "1" },
    { ceiling: "2", minFee: "3" },
  ]) {
    assert.throws(() => rule("KRW", bad));
  }
  assert.throws(() => rule("KRW", budget).minimum("0"));
});

test("minimum cost is only a planning bound, the final decision uses the exact fresh quote", () => {
  const b = rule("KRW", budget);
  assert.equal(b.permits("99500"), false);
  assert.equal(b.verify("99500", quote({ price: "99500", extra: "0", total: "99500" })), true);
  assert.equal(b.verify("99000", quote()), true);
  for (const bad of [
    null,
    {},
    quote({ available: false }),
    quote({ available: "true" }),
    quote({ quantity: 2 }),
    quote({ quantity: "1" }),
    quote({ currency: "JPY" }),
    quote({ price: "98999", total: "101499" }),
    quote({ extra: "-1", total: "98999" }),
    quote({ extra: "2501", total: "101501" }),
    quote({ total: "101499" }),
    quote({ total: 101500 }),
    quote({ extra: null }),
  ])
    assert.equal(b.verify("99000", bad), false);
});

test("preview returns only authorized original rows, normalizes money and separates badge-only changes", () => {
  assert.deepEqual(example([1, 2, 3]), {
    eligible: 3,
    recheck: 1,
    over: 1,
    other: 1,
    rows: [
      { before: 1, after: 1, to: "99500", minimum: "102000", kind: "over" },
      { before: 2, after: 2, to: null, minimum: null, kind: "other" },
      { before: 3, after: 3, to: "99000", minimum: "101500", kind: "recheck" },
    ],
  });
  const others = example([9, 6, 4, 8, 7]);
  assert.deepEqual(ids(others.rows), [9, 6, 4, 8, 7]);
  assert.deepEqual(
    others.rows.map((r) => r.after),
    [null, null, 4, 8, 7],
  );
  assert.ok(others.rows.every((r) => r.kind === "other" && r.to === null && r.minimum === null));
  const lines = current.trimEnd().split("\n");
  lines.push(...lines.splice(3, 1));
  const moved = preview(baseline, lines.join("\n"), "MYR", { ...budget, approved: [3] });
  assert.deepEqual(moved.rows, [
    { before: 3, after: 9, to: "99000.00", minimum: "101500.00", kind: "recheck" },
  ]);
  assert.doesNotMatch(JSON.stringify(moved), /AG-|lamp|shopify|이불/);
});

test("preview never accepts a valid subset of a mixed or overlong approval list", () => {
  for (const invalid of [[], [3, 5], [1, 999], [3, 3], [0], [false], ["1"], [1.5], [null], "1,3", null])
    assert.throws(() => example(invalid));
  const header =
    "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity";
  const records = Array.from({ length: 21 }, (_, i) => i + 1);
  const catalog = (value) =>
    [
      header,
      ...records.map((i) => "item" + i + ",TRUE,active,K" + i + ",size,S," + value + ",,shopify,2"),
    ].join("\n");
  const trial = (approved) => preview(catalog(200), catalog(150), "KRW", { approved, ceiling: "150" });
  assert.equal(trial(records.slice(1)).recheck, 20);
  assert.throws(() => trial(records));
  const duplicate = baseline.replace("AG-QUILT-O", "AG-LAMP");
  assert.throws(() => preview(duplicate, current, "KRW", { ...budget, approved: [3] }));
});

test("legacy sessions keep the old task, while global and row-specific budgets constrain issuance", () => {
  const shot = observe(20, { limit: 3, now: 22 });
  const legacy = begin({ budget: undefined });
  const old = legacy.plan(shot);
  assert.deepEqual(ids(old), [1, 3]);
  assert.equal(legacy.accepts(old[1], quote(), 22), false);
  assert.deepEqual(old[0], {
    before: 1,
    after: 1,
    kind: "sale",
    from: "119000",
    to: "99500",
    observedAt: 20,
    checkBefore: 31,
  });
  const bounded = begin().plan(shot);
  assert.deepEqual(ids(bounded), [3]);
  assert.equal(bounded[0].issuedAt, 22);
  assert.equal(bounded[0].checkBefore, 31);
  const per = [
    { before: 3, ceiling: "98999" },
    { before: 1, ceiling: "99500" },
    { before: 2, ceiling: "110000" },
  ];
  assert.deepEqual(ids(begin({ budget: per }).plan(shot)), [1]);
  assert.deepEqual(ids(begin({ budget: { ceiling: "99000" } }).plan(shot)), [3]);
});

test("a budget must cover every authorized row exactly once and cannot silently ignore extra keys", () => {
  const [a, b, c] = [1, 2, 3].map((before) => ({ before, ...budget }));
  for (const invalid of [
    null,
    false,
    "101500",
    {},
    [],
    [a],
    [a, b, c, c],
    [a, b, b],
    [a, b, { ...c, before: 4 }],
    [a, b, { ...c, before: "3" }],
    [a, b, { ...c, extra: "0" }],
    [a, b, undefined],
    [a, b, { ...c, minFee: "-1" }],
    { ...budget, before: 1 },
    { ...budget, minimumFee: "1" },
    { ...budget, ceiling: 101500 },
  ])
    assert.throws(() => begin({ budget: invalid }));
});

test("first affordable observation stays new after an earlier over-budget drop and a restart", () => {
  const first = current.replace("109000,119000", "97000,119000");
  const second = first.replace("99500,119000", "99000,119000");
  for (const priority of ["fresh", "unseen"]) {
    const config = { approved: [3, 2, 1], priority };
    const s = begin(config);
    assert.deepEqual(ids(s.plan(observe(20, { current: first }))), [3]);
    const state = checkpoint(s);
    assert.deepEqual([...state.previous].sort(), [2, 3]);
    assert.deepEqual(state.pending, [2, 1, 3]);
    const resumed = begin(config, state);
    assert.deepEqual(ids(resumed.plan(observe(21, { current: second }))), [1]);
  }
});

test("restoration binds amounts to approved rows and cannot reinstate a live quote", () => {
  const active = begin();
  const [task] = active.plan(observe(20, { now: 22 }));
  const state = checkpoint(active);
  assert.doesNotMatch(JSON.stringify(state), /ceiling|minFee|issuedAt|AG-|quote|"(101500|2500)"/);
  assert.equal(begin({}, state).accepts(task, quote(), 22), false);
  for (const alternate of [undefined, { ...budget, ceiling: "101501" }, { ...budget, minFee: "2499" }])
    assert.throws(() => begin({ budget: alternate }, state));
  assert.throws(() => begin({}, checkpoint(begin({ budget: undefined }))));
  const per = [
    { before: 1, ceiling: "40000" },
    { before: 2, ...budget },
    { before: 3, ceiling: "99000" },
  ];
  const statePer = checkpoint(begin({ budget: per }));
  assert.throws(() =>
    begin({ budget: per.map((item) => ({ ...item, before: 4 - item.before })) }, statePer),
  );
  assert.throws(() =>
    begin(
      { budget: per.map((item) => (item.before === 2 ? { ...item, minFee: "0" } : item)) },
      statePer,
    ),
  );
});

test("only the original active task and a fresh response for that store and row can pass", () => {
  const s = begin(),
    other = begin();
  const shot = observe(20, { now: 22 });
  const [task] = s.plan(shot);
  const [another] = other.plan(shot);
  for (const t of [null, { ...task }, another, JSON.parse(JSON.stringify(task))])
    assert.equal(s.accepts(t, quote(), 22), false);
  for (const at of [21, 20, 23, "22", null, 22.5])
    assert.equal(s.accepts(task, quote({ observedAt: at }), 22), false);
  for (const patch of [
    { store: "other" },
    { before: 1 },
    { before: "3" },
    { currency: "USD" },
    { price: "98999", total: "101499" },
    { total: "101499" },
    { extra: "2501", total: "101501" },
    { available: false },
    { quantity: 2 },
  ])
    assert.equal(s.accepts(task, quote(patch), 22), false);
  for (const key of Object.keys(quote())) {
    const q = quote();
    delete q[key];
    assert.equal(s.accepts(task, q, 22), false, key);
  }
  for (const q of [null, undefined, {}, false]) assert.equal(s.accepts(task, q, 22), false);
  assert.equal(s.accepts(task, quote(), 22), true);
  assert.equal(s.accepts(task, quote(), 22), true);
  assert.equal(s.remove(3), true);
  assert.equal(s.accepts(task, quote(), 22), false);
});

test("a replacement plan, cancellation or exclusive cutoff invalidates the original quote task", () => {
  const s = begin();
  const [task] = s.plan(observe(20, { now: 22 }));
  for (const n of [21, 22.5, "22", null, NaN]) assert.equal(s.accepts(task, quote(), n), false);
  assert.equal(s.accepts(task, quote({ observedAt: 23 }), 30), true);
  assert.equal(s.accepts(task, quote({ observedAt: 30 }), 31), false);
  const brief = begin({ expiresAt: 23 });
  const [closing] = brief.plan(observe(20, { now: 22 }));
  assert.equal(closing.checkBefore, 23);
  assert.equal(brief.accepts(closing, quote(), 22), true);
  assert.equal(brief.accepts(closing, quote(), 23), false);
  assert.equal(brief.accepts(closing, quote(), 22), false);
  for (const replacement of [observe(23), observe(23, { current: baseline })]) {
    const a = begin();
    const [first] = a.plan(observe(20, { now: 22 }));
    assert.equal(a.accepts(first, quote(), 22), true);
    const next = a.plan(replacement);
    const q = quote({ observedAt: 23 });
    assert.equal(a.accepts(first, q, 23), false);
    if (next.length) assert.equal(a.accepts(next[0], q, 23), true);
    a.stop();
    if (next.length) assert.equal(a.accepts(next[0], q, 23), false);
  }
});

test("separate caps stay bound to registration rows after a catalog reorder or caller mutation", () => {
  const approved = [1, 3];
  const per = [
    { before: 3, ...budget },
    { before: 1, ceiling: "99500" },
  ];
  const s = begin({ approved, budget: per });
  approved.length = 0;
  per[0].ceiling = "101501";
  per[1].ceiling = "0";
  const lines = current.trimEnd().split("\n");
  lines.push(...lines.splice(3, 1));
  const [first, third] = s.plan(observe(20, { current: lines.join("\n"), limit: 2 }));
  assert.deepEqual([third.before, third.after], [3, 9]);
  assert.throws(() => {
    third.to = "98999";
  }, TypeError);
  const q1 = quote({ before: 1, price: "99500", extra: "0", total: "99500" });
  assert.equal(s.accepts(first, q1, 22), true);
  assert.equal(s.accepts(first, { ...q1, extra: "1", total: "99501" }, 22), false);
  assert.equal(s.accepts(third, quote({ before: 9 }), 22), false);
  assert.equal(s.accepts(third, quote({ extra: "2501", total: "101501" }), 22), false);
  assert.equal(s.remove(1), true);
  assert.equal(s.accepts(first, q1, 22), false);
  assert.equal(s.accepts(third, quote(), 22), true);
  assert.deepEqual(checkpoint(s).pending, [3]);
});

const at = 1798329600;
function scheduled(priority, withFeed = true) {
  const s = begin({
    registeredAt: at - 60,
    expiresAt: at + 1800,
    maxAge: 1200,
    priority,
    nextIn: 900,
    margin: 30,
  });
  const schedule = { ...scope, kind: "csv", text: sample("merchant"), confirmed: true, observedAt: at };
  const [task] = s.plan(observe(at, { now: at + 2, schedule: withFeed ? schedule : undefined }));
  return { s, task };
}

test("the announced deadline minus the safety margin beats otherwise fresh affordable quotes", () => {
  for (const priority of ["deadline", "guarded"]) {
    const { s, task } = scheduled(priority);
    assert.equal(task.before, 3);
    assert.equal(task.checkBefore, at + 570);
    const q = quote({ observedAt: at + 569 });
    assert.equal(s.accepts(task, q, at + 569), true);
    assert.equal(s.accepts(task, q, at + 570), false);
  }
});

test("a conflicting checkout deadline revokes the quote even after a successful first check", () => {
  const q = quote({ observedAt: at + 2 });
  for (const end of [at + 3, at + 5400]) {
    const { s, task } = scheduled("guarded");
    assert.equal(s.accepts(task, q, at + 2), true);
    assert.equal(s.observeEnd(task, end), true);
    assert.equal(s.accepts(task, q, at + 4), false);
    assert.equal(checkpoint(s).disputed, true);
    assert.ok(checkpoint(s).pending.includes(3));
  }
  const { s, task } = scheduled("guarded");
  assert.equal(s.observeEnd(task, at + 600), false);
  assert.equal(s.accepts(task, q, at + 4), true);
});

test("a checkout-only end shortens the active quote lifetime without extending the initial cutoff", () => {
  const q = quote({ observedAt: at + 2 });
  for (const [end, cutoff] of [
    [at + 60, at + 30],
    [at + 5400, at + 1201],
  ]) {
    const { s, task } = scheduled("guarded", false);
    assert.equal(task.checkBefore, at + 1201);
    assert.equal(s.accepts(task, q, at + 2), true);
    assert.equal(s.observeEnd(task, end), false);
    assert.equal(s.accepts(task, q, cutoff - 1), true);
    assert.equal(s.accepts(task, q, cutoff), false);
  }
});

test("personal CLI reports only the row and two decisions from the bundled samples", () => {
  const run = (...args) =>
    spawnSync(process.execPath, [require.resolve("../tools/twin_agent.cjs"), "personal", ...args], {
      cwd: __dirname,
      env: {},
      encoding: "utf8",
      timeout: 5000,
    });
  const result = run();
  assert.ifError(result.error);
  assert.equal(result.status, 0);
  assert.equal(result.stderr, "");
  assert.deepEqual(JSON.parse(result.stdout), { before: 3, atLimit: true, oneMore: false });
  const wrong = run("private-test-input");
  assert.ifError(wrong.error);
  assert.equal(wrong.status, 1);
  assert.equal(wrong.stdout, "");
  assert.doesNotMatch(wrong.stderr, /private-test-input/);
});
