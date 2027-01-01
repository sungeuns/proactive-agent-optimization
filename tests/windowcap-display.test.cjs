"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { start } = require("../tools/twin_agent.cjs");
const lab = require("../optional/windowcap_live.cjs");
const verify = require("../optional/windowcap_check.cjs");

const sample = (kind) => readFileSync(join(__dirname, "../examples/twin/", kind + ".csv"), "utf8");
const at = lab.epoch;
const scope = { store: "example", currency: "KRW" };
const config = {
  ...scope,
  approved: [1, 2, 3],
  baseline: sample("before"),
  registeredAt: at - 5000,
  expiresAt: at + 11000,
  maxAge: 1400,
  priority: "guarded",
  nextIn: 900,
  margin: 30,
};
const info = (observedAt = at) => ({
  ...scope,
  observedAt,
  confirmed: true,
  text: sample("merchant"),
  kind: "csv",
});
const snapshot = (now = at) => ({
  ...scope,
  current: sample("after"),
  observedAt: now,
  now,
  limit: 1,
  schedule: info(now),
});
const copy = (o) => JSON.parse(JSON.stringify(o));
const cartControl = lab.cart("lowerTotal", "D", 150);
const task = { before: 4, to: "97500", checkBefore: at + 2 };

test("A matched checkout keeps priority, a conflicting one suspends it across restarts", () => {
  for (const [due, disputed] of [
    [at + 600, false],
    [at + 599, true],
    [at + 10800, true],
  ]) {
    const session = start(config);
    const [selected] = session.plan(snapshot());
    assert.equal(selected.before, 3);
    assert.equal(selected.checkBefore, at + 570);
    assert.equal(session.observeEnd(selected, due), disputed);
    const state = copy(session.checkpoint());
    assert.equal(state.disputed, disputed);
    const next = start(config, state);
    assert.equal(next.plan(snapshot(at + 10))[0].before, disputed ? 1 : 3);
    assert.throws(() => next.observeEnd(selected, due));
    delete state.disputed;
    assert.throws(() => start(config, state));
  }
});
test("unknown current receipt, copied task, removed permission and duplicate feedback are rejected", () => {
  const session = start(config);
  const [selected] = session.plan(snapshot());
  assert.throws(() => session.observeEnd({ ...selected }, at + 600));
  for (const x of [0, -1, 1.1, "12", NaN, undefined])
    assert.throws(() => session.observeEnd(selected, x));
  assert.equal(session.observeEnd(selected, at + 600), false);
  assert.throws(() => session.observeEnd(selected, at + 500));
  assert.throws(() => {
    selected.before = 2;
  });
  const [other] = session.plan(snapshot(at + 1));
  session.remove(other.before);
  assert.throws(() => session.observeEnd(other, at + 500));
  session.stop();
  assert.throws(() => session.observeEnd(other, at + 500));
});
test("without a usable deadline a later current checkout cannot imply a contradiction", () => {
  const session = start(config);
  const [selected] = session.plan({ ...snapshot(), schedule: undefined });
  assert.equal(selected.before, 1);
  assert.equal(session.observeEnd(selected, at + 510), false);
  assert.equal(session.plan(snapshot(at + 20))[0].before, 3);
});
test("unseen remembers even the price cuts which were not selected across a gap or rebound", () => {
  const settings = { ...config, priority: "unseen", approved: [1, 3, 2] };
  const snap = (n, current) => ({ ...snapshot(at + n), current, schedule: undefined });
  const before = sample("before"),
    after = sample("after"),
    all = after.replace("109000", "89000");
  const s = start(settings);
  assert.equal(s.plan(snap(0, after))[0].before, 1);
  s.remove(1);
  assert.deepEqual(s.plan(snap(1, before)), []);
  const state = copy(s.checkpoint());
  assert.deepEqual(state.previous, [3]);
  assert.throws(() => start({ ...settings, priority: "fresh" }, state));
  const resumed = start(settings, state);
  assert.equal(resumed.plan(snap(2, all))[0].before, 2);
  assert.deepEqual(resumed.plan(snap(2, all)), []);
  assert.equal(resumed.plan(snap(3, all))[0].before, 3);
});
test("checkout accepts a lower total and refuses false sums, incorrect option, stock or expiry", () => {
  assert.equal(cartControl.total, 99999);
  assert.equal(lab.valid(cartControl, task, 0), true);
  for (const changes of [
    { shipping: -1, total: 97499 },
    { shipping: 0.5, total: 97500.5 },
    { shipping: 2501, total: 100001 },
    { total: 100000 },
    { id: "C" },
    { currency: "USD" },
    { quantity: 2 },
    { available: false },
    { price: 99500 },
    { end: at },
    { end: "9999999999" },
  ]) {
    assert.equal(lab.valid({ ...cartControl, ...changes }, task, 0), false);
  }
  assert.equal(lab.valid(cartControl, task, 2000), false);
});
test("pixel evidence distinguishes a single won, variants and blanks", () => {
  const r = JSON.parse(readFileSync(lab.followup));
  const classify = verify.classifier(r.calibration, 2);
  const baseline = classify({ png: r.calibration });
  assert.deepEqual(baseline.slice(0, 7), [
    "",
    "A   100,000 KRW",
    "B   100,000 KRW",
    "C   100,000 KRW",
    "D   100,000 KRW",
    "A   100,001 KRW",
    "D   99,999 KRW",
  ]);
  const scene = r.scenes.lowerTotal;
  assert.ok(scene.ticks.some((t) => classify(t.early).includes("D   99,999 KRW")));
  assert.ok(classify(scene.closed).every((x) => x === ""));
});
test("the screen verifier rejects altered images, cart totals and insufficient sampling time", () => {
  const read = () => JSON.parse(readFileSync(lab.file));
  for (const change of [
    (tick) => (tick.early.png = tick.clear.png),
    (tick) => (tick.late.start = tick.early.finish + 499),
    (tick) => (tick.clear.finish = 2000),
    (tick) => (tick.requests[0].body = tick.requests[0].body.replace("100000", "100001")),
    (tick) => (tick.offers[0].body = tick.offers[0].body.replace("97500", "97000")),
  ]) {
    const raw = read();
    change(raw.scenes.exact.ticks[0]);
    assert.throws(() => verify.inspect(raw));
  }
});
