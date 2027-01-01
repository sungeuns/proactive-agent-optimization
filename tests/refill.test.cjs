"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { group } = require("../tools/refill.cjs"),
  R = require("../tools/rejoin.cjs");
const at = (step) => 1800000000000 + step * 1000;
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const copy = (x) => JSON.parse(JSON.stringify(x));
const grant = (item = "A", overrides = {}) => ({
  format: "meter-1",
  scope: { ...scope },
  approved: true,
  registeredStep: 0,
  registeredAt: at(0),
  price: "110",
  unitLimit: "97",
  ceiling: "100",
  item,
  localId: "private-" + item,
  depth: 2,
  until: at(256),
  reserve: 50,
  maxAge: 900,
  maxChecks: 2,
  ...overrides,
});
const row = (item = "A", p = 97, t = 100) => [item, String(p), String(t)];
const packet = (step, rows = [row()]) =>
  JSON.stringify([
    "meter-1",
    ["shop", "KR", "KRW", "winter"],
    0,
    step,
    at(step),
    at(step + 1),
    2,
    rows,
  ]);
const view = (step, rows) => ({
  scope,
  step,
  observedAt: at(step),
  validUntil: at(step + 1),
  depth: 2,
  rows,
});
const quote = (task, overrides = {}) => ({
  ...scope,
  forTask: task,
  step: task.step,
  item: task.item,
  quantity: 1,
  available: true,
  observedAt: task.at + 1,
  price: task.price,
  total: task.total,
  extra: String(Number(task.total) - Number(task.price)),
  ...overrides,
});
function reserve(g, step = 1, rows) {
  const tasks = g.observe(packet(step, rows), at(step) + 10);
  g.checkpoint();
  return tasks;
}
const restore = (grants, g) => group(copy(grants), copy(g.checkpoint()));

test("A failed first cart would disappear under adjacent filtering unless the host reconnects", () => {
  const g = group([grant()]);
  const a = view(1, [row()]),
    b = view(2, [row()]),
    c = view(3, [row()]);
  const [task] = g.observe(R.select(null, a), at(1) + 10);
  g.checkpoint();
  assert.equal(task.before, at(1) + 900);
  assert.equal(g.accepts(task, quote(task, { available: false }), task.at + 2), false);
  assert.equal(g.resumeAt(), at(2));
  assert.equal(g.done(), false);
  assert.equal(R.select(a, b), null);
  assert.equal(R.select(b, c), null);
  const [retry] = g.observe(R.select(null, b), g.resumeAt() + 10);
  g.checkpoint();
  assert.equal(retry.step, 2);
  assert.equal(g.resumeAt(), null);
  assert.equal(g.done(), false);
  assert(g.accepts(retry, quote(retry), retry.at + 2));
  assert(g.done());
  assert.deepEqual(reserve(g, 3), []);
});

test("A checkpoint written before a cart survives a crash, including its spent reservation", () => {
  for (const maxChecks of [1, 2]) {
    const grants = [grant("A", { maxChecks })],
      g = group(grants);
    const [task] = reserve(g, 129);
    const resumed = restore(grants, g);
    assert.equal(resumed.accepts(task, quote(task), task.at + 2), false);
    assert.deepEqual(resumed.observe(packet(129), task.at + 3), []);
    assert.equal(resumed.done(), maxChecks === 1);
    assert.equal(resumed.resumeAt(), maxChecks === 1 ? null : at(130));
    const retry = reserve(resumed, 130);
    assert.equal(retry.length, maxChecks - 1);
    if (retry.length) assert.equal(resumed.done(), false);
    const after = restore(grants, resumed);
    assert(after.done());
    assert.equal(after.resumeAt(), null);
    assert.deepEqual(reserve(after, 131), []);
  }
});

test("An invalid cart consumes exactly one reservation and cannot be corrected in place", () => {
  for (const patch of [
    null,
    { available: false },
    { quantity: 2 },
    { item: "a" },
    { step: 2 },
    { store: "other" },
    { edition: "summer" },
    { country: "US" },
    { currency: "USD" },
    { forTask: null },
    { price: "96", extra: "4" },
    { extra: "2", total: "99" },
    { total: "99" },
    { extra: "03" },
    { observedAt: at(1) + 9 },
    { observedAt: at(1) + 13 },
  ]) {
    const g = group([grant()]);
    const [task] = reserve(g);
    assert.equal(g.accepts(task, patch && quote(task, patch), task.at + 2), false);
    assert.equal(g.accepts(task, quote(task, { observedAt: task.at + 3 }), task.at + 4), false);
    assert.equal(g.resumeAt(), at(2));
    const [retry] = reserve(g, 2);
    g.fail(retry);
    assert.equal(g.accepts(retry, quote(retry), retry.at + 2), false);
    assert(g.done());
    assert.equal(g.resumeAt(), null);
  }
});

test("Only the issued object can approve a cart, and task and grant deadlines are exclusive", () => {
  const g = group([grant("A", { maxChecks: 1 })]);
  const [task] = reserve(g),
    clone = copy(task);
  assert(Object.isFrozen(task));
  assert.equal(g.accepts(clone, quote(clone), task.at + 2), false);
  assert.equal(g.accepts(task, quote(task), task.before), false);
  assert(g.done());
  const short = group([grant("A", { until: at(1) + 200 })]);
  const [early] = reserve(short);
  assert.equal(early.before, at(1) + 200);
  assert.equal(short.accepts(early, quote(early), early.before), false);
  assert(short.done());
  assert.equal(short.resumeAt(), null);
});

test("Reservations follow grant order, ignore out-of-policy rows and keep independent budgets", () => {
  const grants = [grant("B", { maxChecks: 1 }), grant(), grant("C"), grant("D")];
  const g = group(grants);
  const tasks = reserve(g, 1, [
    row("A"),
    row("C", 98, 98),
    row("B", 90, 90),
    row("D", 90, 101),
    row("E"),
  ]);
  assert.deepEqual(
    tasks.map((t) => [t.item, t.price, t.total, t.step, t.at, t.before]),
    [
      ["B", "90", "90", 1, at(1) + 10, at(1) + 900],
      ["A", "97", "100", 1, at(1) + 10, at(1) + 900],
    ],
  );
  assert(tasks.every(Object.isFrozen));
  const [b, a] = tasks;
  assert(g.accepts(b, quote(b), b.at + 2));
  assert.equal(g.accepts(b, quote(b), b.at + 3), false);
  g.fail(a);
  const resumed = restore(grants, g);
  assert.equal(resumed.resumeAt(), at(2));
  const next = reserve(resumed, 2, [row("D"), row("A"), row("B"), row("C")]);
  assert.deepEqual(
    next.map((t) => t.item),
    ["A", "C", "D"],
  );
  for (const task of next) assert(resumed.accepts(task, quote(task), task.at + 2));
  assert(resumed.done());
  const finished = restore(grants, resumed);
  assert(finished.done());
  assert.equal(finished.resumeAt(), null);
  assert.deepEqual(reserve(finished, 3, [row("D"), row("A"), row("C")]), []);
});

test("A newer full packet supersedes all old work, including an item no longer in stock", () => {
  const g = group([grant(), grant("B")]);
  const [a, b] = reserve(g, 1, [row(), row("B")]);
  g.fail(a);
  assert.equal(g.resumeAt(), at(2));
  const [other] = reserve(g, 2, [row("B")]);
  assert.equal(g.resumeAt(), null);
  assert.equal(g.accepts(b, quote(b), other.at + 1), false);
  assert(g.accepts(other, quote(other), other.at + 2));
  assert.equal(g.done(), false);
  const [restocked] = reserve(g, 4);
  assert.equal(restocked.item, "A");
  g.fail(restocked);
  assert(g.done());
});

test("Stop cancels callbacks, all recovery times and future work even after a restart", () => {
  const grants = [grant(), grant("B")],
    g = group(grants);
  const [a, b] = reserve(g, 1, [row(), row("B")]);
  g.fail(a);
  assert.equal(g.resumeAt(), at(2));
  g.stop();
  g.stop();
  assert.equal(g.accepts(b, quote(b), b.at + 2), false);
  assert(g.done());
  assert.equal(g.resumeAt(), null);
  const saved = restore(grants, g);
  assert(saved.done());
  assert.deepEqual(reserve(saved, 2, [row(), row("B")]), []);
});

test("Refuse invalid, duplicate or mixed grants and prevent checkpoint reuse under changed consent", () => {
  const hundred = Array.from({ length: 100 }, (_, i) => grant("A" + i));
  const full = group(hundred);
  assert.equal(
    reserve(
      full,
      1,
      hundred.map(({ item }) => row(item)),
    ).length,
    100,
  );
  for (const bad of [
    [],
    [...hundred, grant("extra")],
    [grant(), grant("a", { localId: "unique" })],
    [grant(), grant("B", { localId: "PRIVATE-A" })],
    [grant(), grant("B", { depth: 1 })],
    [grant(), grant("B", { registeredAt: at(0) + 1 })],
    [grant(), grant("B", { scope: { ...scope, edition: "summer" } })],
  ])
    assert.throws(() => group(bad));
  for (const patch of [
    { maxChecks: undefined },
    { maxChecks: 0 },
    { maxChecks: 3 },
    { maxChecks: "1" },
    { approved: false },
    { format: "front-1" },
    { registeredStep: 1 },
    { unitLimit: "110" },
  ])
    assert.throws(() => group([grant("A", patch)]));
  const g = group([grant()]);
  reserve(g);
  const saved = copy(g.checkpoint());
  for (const patch of [
    { maxChecks: 1 },
    { ceiling: "99" },
    { localId: "new" },
    { item: "B" },
    { depth: 1 },
  ]) {
    assert.throws(() => group([grant("A", patch)], copy(saved)));
  }
  assert.throws(() => group([grant()], {}));
});

test("A malformed, noncanonical, out-of-scope or future observation cannot authorize checks", () => {
  const good = packet(1);
  for (const text of [
    "oops",
    good + " ",
    good.replace("meter-1", "front-1"),
    good.replace("winter", "autumn"),
    good.replace("shop", "other"),
    packet(1, [row(), row("a")]),
    packet(1, [row("A", 97, 96)]),
    packet(2),
    packet(1, null),
    packet(1, []),
  ]) {
    const g = group([grant()]);
    assert.throws(() => g.observe(text, at(1) + 10));
  }
});

test("A late first alert schedules recovery without spending the cart budget", () => {
  const grants = [grant("A", { maxChecks: 1 })],
    g = group(grants);
  assert.deepEqual(g.observe(packet(1), at(1) + 850), []);
  assert.equal(g.resumeAt(), at(2));
  const resumed = restore(grants, g);
  assert.equal(resumed.resumeAt(), at(2));
  const [retry] = reserve(resumed, 2);
  assert(resumed.accepts(retry, quote(retry), retry.at + 2));
  assert(resumed.done());
  const expiring = group([grant("A", { until: at(2) })]);
  assert.deepEqual(expiring.observe(packet(1), at(1) + 850), []);
  assert.equal(expiring.resumeAt(), null);
});

test("Old and duplicate views preserve a live reservation and never trigger a second check", () => {
  const g = group([grant()]);
  const [task] = reserve(g, 2);
  for (const text of [packet(1), packet(2), packet(2, [row(), row("B")])]) {
    assert.deepEqual(g.observe(text, task.at + 1), []);
  }
  assert(g.accepts(task, quote(task), task.at + 2));
  assert(g.done());
});

test("An observation at registration must fail before it changes any grant or step", () => {
  const g = group([grant(), grant("B")]);
  const before = copy(g.checkpoint());
  const invalid = JSON.parse(packet(1));
  invalid[4] = at(0);
  assert.throws(() => g.observe(JSON.stringify(invalid), at(1) + 10));
  assert.deepEqual(g.checkpoint(), before);
  assert.equal(reserve(g, 1).length, 1);
});

test("Neither caller mutations nor an edited checkpoint can widen a depth-one grant", () => {
  const cfg = grant("A", { maxChecks: 1, depth: 1 });
  const g = group([cfg]);
  cfg.unitLimit = "109";
  cfg.maxChecks = 2;
  cfg.scope.store = "edited";
  const first = (step, rows) => R.select(null, { ...view(step, rows), depth: 1 });
  assert.deepEqual(g.observe(first(1, [row("A", 99, 99)]), at(1) + 10), []);
  const [task] = g.observe(first(2, [row()]), at(2) + 10);
  const saved = copy(g.checkpoint());
  saved.state[0] = 0;
  assert.throws(() => group([grant("A", { maxChecks: 1, depth: 1 })], saved));
  g.fail(task);
  assert(g.done());
  assert.equal(g.resumeAt(), null);
});

test("A replay advances the host clock and cannot keep expired reservations alive", () => {
  const g = group([grant("A", { maxChecks: 1 })]);
  const [task] = reserve(g);
  assert.deepEqual(g.observe(packet(1), task.before), []);
  assert(g.done());
  assert.equal(g.accepts(task, quote(task), task.at + 2), false);
  const h = group([grant("A", { maxChecks: 1, maxAge: 100 }), grant("B", { maxChecks: 1 })]);
  const [early, late] = reserve(h, 1, [row(), row("B")]);
  assert(h.accepts(late, quote(late), early.before));
  assert(h.done());
});

test("For every three-step path and offline and cart mask, filtered delivery checks the earliest affordable steps", () => {
  // Full-read oracle: ignore the protocol and spend one check on each online,
  // affordable observation until a successful cart or the approved limit.
  const choices = [null, [97, 100], [95, 99], [98, 98], [95, 101]];
  let cases = 0;
  for (const a of choices)
    for (const b of choices)
      for (const c of choices) {
        const tape = [a, b, c];
        const frames = tape.map((x, i) => view(i + 1, x ? [row("A", ...x)] : []));
        for (let online = 0; online < 8; online++)
          for (let carts = 0; carts < 8; carts++)
            for (const limit of [1, 2]) {
              const expected = [];
              for (const [i, offer] of tape.entries()) {
                if (!(online & (1 << i)) || !offer || offer[0] > 97 || offer[1] > 100) continue;
                const ok = !!(carts & (1 << i));
                expected.push([i + 1, ok]);
                if (ok || expected.length === limit) break;
              }
              const g = group([grant("A", { maxChecks: limit })]);
              const actual = [];
              let prior = null;
              for (const [i, frame] of frames.entries()) {
                if (!(online & (1 << i))) {
                  prior = null;
                  continue;
                }
                const reconnect = g.resumeAt();
                if (reconnect !== null && reconnect <= frame.observedAt) prior = null;
                const text = R.select(prior, frame);
                prior = frame;
                if (text === null) continue;
                const tasks = g.observe(text, frame.observedAt + 10);
                if (tasks.length) g.checkpoint();
                for (const task of tasks) {
                  const available = !!(carts & (1 << i));
                  actual.push([task.step, g.accepts(task, quote(task, { available }), task.at + 2)]);
                }
              }
              if (JSON.stringify(actual) !== JSON.stringify(expected)) {
                assert.fail(JSON.stringify({ tape, online, carts, limit, actual, expected }));
              }
              cases++;
            }
      }
  assert.equal(cases, 16000);
});
