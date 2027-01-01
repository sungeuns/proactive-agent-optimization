"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test");
const A = require("../tools/aisle.js"),
  C = require("../tools/carry.js"),
  { subscribe } = require("../tools/carry_agent.cjs");
const scope = { store: "local", country: "KR", currency: "KRW", edition: "one" };
const grant = {
  scope,
  parts: 1,
  index: 0,
  approved: true,
  localId: "demo",
  registeredAt: 10,
  registeredStep: 1,
  until: 100,
  reserve: 1,
  maxAge: 50,
  maxMessages: 5,
  maxReads: 2,
  items: [{ item: "X", price: "110", ceiling: "100", approved: true }],
};
const fixed = (step, x, y = 110, props = {}) =>
  A.create({
    scope,
    parts: 1,
    step,
    observedAt: 10 * step,
    validUntil: 10 * step + 10,
    prices: [...(x ? [["X", String(x)]] : []), ["Y", String(y)]],
    approved: true,
    ...props,
  });
const start = fixed(1, 110),
  sale = fixed(2, 90),
  next = fixed(3, 98, 80);
const issue = (history, kind = "group", opts = {}) =>
  C.issue(history, { kind, approved: true, ...opts }).packets[0]?.text;
const rows = (history, kind, options) => C.read(issue(history, kind, options), grant).prices;
const quote = (task, extra, observedAt = 22) => ({
  ...scope,
  forTask: task,
  step: task.step,
  item: task.item,
  quantity: 1,
  available: true,
  price: task.price,
  extra: String(extra),
  total: String(+task.price + extra),
  observedAt,
});
test("Only current prices can be included and an earlier missed sale can be recovered", () => {
  const inputs = [start, sale, next];
  const all = [
    ["X", "98"],
    ["Y", "80"],
  ];
  for (const k of ["group", "below", "recent"]) assert.deepEqual(rows(inputs, k), all);
  for (const k of ["once", "drops"]) assert.deepEqual(rows(inputs, k), [["Y", "80"]]);
  assert.deepEqual(rows(inputs, "once", { repeat: true }), all);
  const quiet = [...inputs, fixed(4, 99, 80)];
  assert.equal(issue(quiet), undefined);
  assert.deepEqual(rows(quiet, "recent", { repeat: true }), [["Y", "80"]]);
  assert.deepEqual(rows(quiet, "below", { termsChanged: true }), [
    ["X", "99"],
    ["Y", "80"],
  ]);
  assert.equal(issue([start, sale, fixed(3, 0)], "recent", { repeat: true }), undefined);
  assert.deepEqual(rows([start, fixed(2, 0), fixed(3, 88)], "drops"), [["X", "88"]]);
});
test("Newly cheap beneath a private threshold may follow a small first drop", () => {
  const input = [start, fixed(2, 105), fixed(3, 98)];
  assert.equal(issue(input, "once"), undefined);
  assert.deepEqual(rows(input, "drops"), [["X", "98"]]);
  assert.equal(issue([start, fixed(2, 110)], "below", { termsChanged: true }), undefined);
});
test("All publication paths enforce canonical group, complete source order and approval", () => {
  const valid = issue([start, sale]);
  for (const history of [
    [sale, start],
    [start, start],
    [start, fixed(2, 90, 110, { scope: { ...scope, edition: "two" } })],
    [start, fixed(2, 90, 110, { parts: 4 })],
    [start, fixed(2, 90, 110, { prices: [["x", "90"]] })],
    [start],
    [start, sale + " "],
  ])
    assert.throws(() => issue(history));
  for (const overrides of [
    { approved: false },
    { termsChanged: 1 },
    { repeat: 1 },
    { kind: "drops", termsChanged: true },
    { kind: "refresh", repeat: true },
  ])
    assert.throws(() => issue([start, sale], "group", overrides));
  for (const text of [
    valid + " ",
    valid + "\n",
    valid.replace("local", "another"),
    valid.replace('"90"', "90"),
    valid.replace('"90"', '"090"'),
    valid.replace("group", "refresh"),
    valid.replace("carry-1", "carry-2"),
  ])
    assert.throws(() => C.read(text, grant));
  for (const g of [
    { approved: false },
    { items: [...grant.items, ...grant.items] },
    { parts: 4 },
    { index: 1 },
    { maxReads: 10 },
  ])
    assert.throws(() => subscribe({ ...grant, ...g }));
});
test("A second current quote is required after high fees. Withdrawal and crash never repeat an alert", () => {
  const a = subscribe(grant);
  const [one] = a.receive(issue([start, sale]), 21).tasks;
  assert.ok(!a.accepts(one, quote(one, 11), 22));
  const resumed = subscribe(grant, a.checkpoint());
  assert.ok(!resumed.accepts(one, quote(one, 0), 23));
  const text = issue([start, sale, next], "below");
  const [two] = resumed.receive(text, 31).tasks;
  assert.equal(resumed.receive(text, 31).state, "old");
  assert.ok(!resumed.accepts(two, quote(two, 2, 30), 32));
  assert.ok(resumed.accepts(two, quote(two, 2, 32), 32));
  assert.ok(!resumed.accepts(two, quote(two, 2, 32), 33));
  assert.equal(subscribe(grant, resumed.checkpoint()).receive(text, 34).state, "closed");
  const b = subscribe(grant);
  b.remove("X");
  assert.equal(subscribe(grant, b.checkpoint()).receive(text, 32).state, "closed");
});
test("Exhausted message allowance and same-step conflict retire earlier private tasks", () => {
  for (const [input, state] of [
    [next, "limit"],
    [fixed(2, 99), "conflict"],
  ]) {
    const a = subscribe({ ...grant, maxMessages: 1, maxReads: 0 });
    const first = issue([start, fixed(2, 90, 110, { validUntil: 100 })]);
    const [t] = a.receive(first, 21).tasks;
    assert.equal(a.receive(issue([start, input]), 31).state, state);
    assert.ok(!a.accepts(t, quote(t, 1, 25), 32));
    assert.equal(a.status().messages, 1);
  }
});
test("An expired message never qualifies. Rechecking is charged before reading", () => {
  const txt = issue([start, sale]);
  const a = subscribe(grant);
  const d = a.receive(txt, 31);
  assert.deepEqual([d.state, d.request.newer], ["refresh", true]);
  const resumed = subscribe(grant, a.checkpoint());
  assert.equal(resumed.refresh(d.request, next, 31).state, "closed");
  assert.equal(resumed.receive(txt, 32).state, "old");
  assert.equal(resumed.status().reads, 1);
  assert.throws(() => a.refresh(d.request, sale, 31));
  assert.equal(a.refresh(d.request, next, 32).state, "closed");
  assert.equal(subscribe({ ...grant, maxReads: 0 }).receive(txt, 31).state, "expired");
  assert.equal(
    subscribe({ ...grant, matchingOnly: true }).receive(issue([start, fixed(2, 104)]), 31).state,
    "ignored",
  );
});
test("A partial or complete publication conflicting with a recovered price cancels its task", () => {
  for (const kind of ["group", "below", "drops"]) {
    const a = subscribe(grant);
    const { request } = a.receive(issue([start, sale]), 31);
    const [t] = a.refresh(request, next, 31).tasks;
    assert.equal(a.receive(issue([start, next], kind), 32).state, "old");
    assert.equal(a.receive(issue([start, fixed(3, 99, 80)], kind), 33).state, "conflict");
    assert.ok(!a.accepts(t, quote(t, 1, 32), 34));
  }
});
test("Oversize groups switch to one explicit request. No partial direct price", () => {
  const prices = Array.from({ length: 500 }, (_, i) => ["SKU" + i, "110"]);
  const text = issue([start, fixed(2, 90, 110, { prices: [...prices, ["X", "90"]] })]);
  assert.ok(Buffer.byteLength(text) <= 3072);
  assert.deepEqual(C.read(text, grant).prices, []);
  const a = subscribe(grant),
    d = a.receive(text, 21);
  assert.equal(d.state, "refresh");
  const full = fixed(2, 90, 110, { prices: [...prices, ["X", "90"]] });
  assert.equal(a.refresh(d.request, full, 21).tasks.length, 1);
  assert.equal(a.receive(text, 21).state, "old");
  assert.equal(a.status().reads, 1);
});
test("Late, future, changed and out-of-order inputs cannot restore budget", () => {
  const a = subscribe(grant),
    txt = issue([start, sale]);
  assert.throws(() => a.receive(txt, 19));
  a.receive(txt, 21);
  const saved = a.checkpoint();
  assert.throws(() => subscribe({ ...grant, maxReads: 1 }, saved));
  saved.state.messages = 0;
  assert.throws(() => subscribe(grant, saved));
  assert.throws(() => a.receive(txt, 20));
  assert.equal(a.receive(txt, grant.until - 1).state, "closed");
});
test("For all four-observation paths the first strict reduction is a drop and is present in every applicable current table", () => {
  const pairs = [0, 90, 100, 110, 120];
  let n = 0;
  for (const p of pairs)
    for (const q of pairs)
      for (const r of pairs)
        for (const t of pairs) {
          const values = [p, q, r, t];
          const hit = values.findIndex((n) => n && n < 110);
          if (hit < 0) continue;
          const list = [start, ...values.slice(0, hit + 1).map((v, i) => fixed(i + 2, v))];
          for (const mode of ["drops", "recent", "below", "group", "once"])
            assert.equal(new Map(rows(list, mode)).get("X"), String(values[hit]));
          n++;
        }
  assert.equal(n, 544);
});
