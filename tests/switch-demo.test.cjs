"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { sample, config, demo } = require("../tools/switch_demo.cjs");
const { reconcile } = require("../tools/switch_terms.cjs");
const { listen } = require("../tools/switch_listen.cjs");
const { agent } = require("../tools/switch_agent.cjs");
const { publisher } = require("../tools/switch.cjs");
function fixture() {
  const initial = sample(37);
  const after = sample(38);
  const terms = { items: after.items.map(([s, p, r, c]) => [s, c]), zones: after.zones };
  return { initial, terms, at: 1100, observedAt: 2100, approved: true };
}
test("class-only update carries old money and its original observation time", () => {
  const change = fixture();
  const r = reconcile(change);
  assert.deepEqual(r, { snapshot: sample(38), at: 1100 });
  assert.deepEqual(change, fixture());
  change.terms.zones.default[0] = 7;
  assert.equal(r.snapshot.zones.default[0], 301);
  const sold = fixture();
  sold.initial.items[38] = ["X38", null, null, false];
  assert.deepEqual(reconcile(sold).snapshot.items[38], ["X38", null, null, true]);
});
test("terms update will not silently change the price catalog or geography", () => {
  for (const mutate of [
    (s) => (s.approved = false),
    (s) => s.terms.items.pop(),
    (s) => s.terms.items.reverse(),
    (s) => (s.terms.items[1][1] = 1),
    (s) => (s.terms.items[1][0] = "X00"),
    (s) => s.terms.items[0].push("100"),
    (s) => (s.terms.zones["63122"][0] = -1),
    (s) => (s.observedAt = s.at - 1),
    (s) => (s.terms.zones = { 12345: [0, 100, 101], default: [0, 100, 200] }),
    (s) => (s.terms.next = true),
  ]) {
    const x = fixture();
    mutate(x);
    assert.throws(() => reconcile(x));
  }
});
test("cached unit prices cannot be made young again by a new shipping rate", async () => {
  const c = { ...config(1000, 10000), maxAge: 1000 };
  const before = fixture(),
    doc = publisher({ scope: c.scope, end: 8000, approved: true }),
    a = agent(c);
  const first = doc.scan(before.initial, before.at),
    next = reconcile(before);
  const updated = doc.scan(next.snapshot, next.at);
  const saves = [];
  for (const [m, t] of [
    [first, 1200],
    [updated, 2100],
  ]) {
    await a.handle({
      text: m.docs.json,
      clock: () => t,
      save: (r) => saves.push(r.state),
      quote: assert.fail,
      report: assert.fail,
      signal: new AbortController().signal,
    });
  }
  assert.deepEqual(
    saves.map((r) => [r[0], r[5]]),
    [
      [1, false],
      [2, false],
    ],
  );
});
test("explicit approval precedes every public exercise and cancellation stops before a fetch", async () => {
  await assert.rejects(demo([]));
  await assert.rejects(demo(["--allow-local", "wrong"]));
  await assert.rejects(listen({ config: config(1, 5000), signal: AbortSignal.abort() }));
  await listen({
    config: config(1, 5000),
    signal: new AbortController().signal,
    port: 1,
    save: assert.fail,
    quote: assert.fail,
    report: assert.fail,
  });
});
for (const args of [["--allow-local"], ["--allow-local", "--rate"]])
  test("separate process recovery: " + args.join(" "), async () => {
    const lines = (await demo(args)).split("\n");
    assert.equal(lines.length, 4);
    assert.match(lines[0], args.includes("--rate") ? /요금만 변경$/ : /등급 이동$/);
    assert.match(lines[1], /10,039원 · 조회 0회/);
    assert.match(lines[2], /X38 총액 9,738원 · 조회 1회/);
    assert.match(lines[3], /추가 조회 0회 · 중복 알림 0회/);
  });
