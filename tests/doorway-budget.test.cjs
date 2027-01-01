"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { create } = require("../tools/doorway_budget.cjs");

const range = (n) => Array.from({ length: n }, (_, i) => i);
const watch = (n) => range(n).map((id) => ({ id, cap: 100 }));
const price = (id, unit = 90, revision = "v1", low = unit) => ({
  id,
  unit,
  low,
  revision,
});
function turn(b, t, rows, receipts = []) {
  const selected = b.select(t);
  const jobs = b.choose(t, rows);
  const hits = b.accept(t, receipts);
  return { selected, jobs, hits };
}

test("one public read rotates 16 watches, separately from the quote cursor", () => {
  const b = create(watch(20));
  const a = turn(b, 0, [price(15), price(2)], [{ id: 2, total: 100 }]);
  assert.deepEqual(a.selected, range(16));
  assert.deepEqual(a.jobs, [2]);
  assert.deepEqual(a.hits, [{ id: 2, total: 100, tick: 0 }]);
  const c = turn(b, 1, [price(16), price(0)]);
  assert.deepEqual(c.selected, [
    16,
    17,
    18,
    19,
    0,
    1,
    ...range(10).map((i) => i + 3),
  ]);
  assert.deepEqual(c.jobs, [16]);
  assert.equal(b.stats().reads, 2);
});

test("one, burst4, burst8 and fresh8 never borrow from a future tick", () => {
  for (const [name, capacity] of Object.entries({
    one: 1,
    burst4: 4,
    burst8: 8,
    fresh8: 8,
  })) {
    const b = create(watch(12), name);
    assert.deepEqual(
      turn(
        b,
        0,
        range(12).map((i) => price(i)),
      ).jobs,
      [0],
    );
    for (let t = 1; t <= 8; t++) assert.deepEqual(turn(b, t, []).jobs, []);
    assert.deepEqual(
      turn(
        b,
        9,
        range(12).map((i) => price(i)),
      ).jobs,
      range(capacity).map((i) => i + 1),
    );
    assert.deepEqual(b.stats(), {
      tick: 9,
      reads: 10,
      carts: 1 + capacity,
      tokens: 0,
      peak: capacity,
      pending: 12,
    });
  }
});

test("skipped visits replenish the bounded balance without making reads", () => {
  const b = create(watch(18), "burst4");
  turn(b, 0, []);
  const a = turn(b, 7, [price(16), price(17), price(0)]);
  assert.deepEqual(a.selected.slice(0, 3), [16, 17, 0]);
  assert.deepEqual(a.jobs, [0, 16, 17]);
  assert.equal(b.stats().reads, 2);
  assert.equal(b.stats().tokens, 1);
  assert.throws(() => b.select(7));
});

test("learned fees are private to the exact watch and the version", () => {
  const b = create(watch(2));
  assert.deepEqual(
    turn(b, 0, [price(0, 90, [1, true])], [{ id: 0, total: 120 }]).jobs,
    [0],
  );
  assert.deepEqual(
    turn(b, 1, [price(0, 89, [1, true]), price(1, 89, [1, true])]).jobs,
    [1],
  );
  assert.deepEqual(turn(b, 2, [price(0, 75, [1, true])]).jobs, []);
  assert.deepEqual(
    turn(b, 3, [price(0, 90, [1, false])], [{ id: 0, total: 100 }]).hits,
    [{ id: 0, total: 100, tick: 3 }],
  );
});

test("fresh8 ranks newly observed or lower floors before previously seen slack", () => {
  const b = create(watch(3), "fresh8");
  assert.deepEqual(turn(b, 0, [price(0, 20), price(1, 70)]).jobs, [0]);
  assert.deepEqual(
    turn(b, 1, [price(0, 20), price(1, 70), price(2, 99)]).jobs,
    [2],
  );
  assert.deepEqual(
    turn(b, 2, [price(0, 20), price(1, 69), price(2, 99)]).jobs,
    [1],
  );
  assert.deepEqual(
    turn(b, 3, [price(0, 20), price(1, 69), price(2, 99)]).jobs,
    [0],
  );
});

test("only current public fields are allowed and choice precedes hidden receipts", () => {
  const watches = watch(2);
  const b = create(watches);
  watches[0].cap = 9999;
  const ids = b.select(0);
  ids.pop();
  assert.throws(() => b.choose(0, [{ ...price(1), total: 99 }]));
  assert.throws(() => b.choose(0, [price(1), price(1)]));
  assert.throws(() => b.choose(0, [price(2)]));
  assert.throws(() => b.choose(0, [price(0, 95, "v1", 94)]));
  assert.deepEqual(b.choose(0, [price(1), price(0)]), [0]);
  assert.deepEqual(b.accept(0, [{ id: 0, total: 101 }]), []);
  assert.equal(b.stats().pending, 2);
});

test("consumption is immediate, missing receipts and replay cannot restore tokens", () => {
  const b = create(watch(4), "burst8");
  b.select(2);
  assert.deepEqual(b.choose(2, [price(0), price(1), price(2)]), [0, 1, 2]);
  assert.equal(b.stats().carts, 3);
  assert.equal(b.stats().tokens, 0);
  assert.throws(() => b.select(3));
  assert.throws(() => b.choose(2, [price(3)]));
  assert.throws(() => b.accept(1, []));
  assert.deepEqual(b.accept(2, []), []);
  assert.throws(() => b.accept(2, []));
  assert.deepEqual(turn(b, 3, [price(1), price(3)]).jobs, [3]);
});

test("withdrawals before and after reservation suppress pending matches", () => {
  const b = create(watch(3), "burst4");
  b.select(2);
  assert.equal(b.withdraw(0), true);
  assert.deepEqual(b.choose(2, [price(0), price(1), price(2)]), [1, 2]);
  b.withdraw(1);
  assert.deepEqual(
    b.accept(2, [
      { id: 1, total: 95 },
      { id: 2, total: 90 },
    ]),
    [{ id: 2, total: 90, tick: 2 }],
  );
  assert.equal(b.withdraw(2), false);
  assert.equal(b.stats().carts, 2);
  assert.deepEqual(b.select(3), []);
  assert.equal(b.stats().reads, 1);
});

test("inconsistent receipts fail atomically and cannot be resubmitted", () => {
  const b = create(watch(2), "burst4");
  b.select(1);
  b.choose(1, [price(0), price(1)]);
  assert.throws(() =>
    b.accept(1, [
      { id: 0, total: 100 },
      { id: 1, total: 89 },
    ]),
  );
  assert.equal(b.stats().pending, 2);
  assert.equal(b.stats().carts, 2);
  assert.throws(() => b.accept(1, [{ id: 0, total: 99 }]));
  assert.deepEqual(turn(b, 2, [price(0)], [{ id: 0, total: 95 }]).hits, [
    { id: 0, total: 95, tick: 2 },
  ]);
});

test("a successful quote cannot silently change the fee under the same revision", () => {
  const b = create(watch(1));
  turn(b, 0, [price(0)], [{ id: 0, total: 110 }]);
  b.select(1);
  assert.deepEqual(b.choose(1, [price(0, 70)]), [0]);
  assert.throws(() => b.accept(1, [{ id: 0, total: 91 }]));
  assert.equal(b.stats().pending, 1);
});

test("68 ticks and stable ties, with or without later price information", () => {
  const b = create(watch(3), "fresh8");
  for (let t = 0; t < 68; t++) {
    const r = turn(b, t, [price(2), price(0), price(1)]);
    assert.deepEqual(r.jobs, [t % 3]);
    assert.equal(b.stats().carts, t + 1);
  }
  assert.throws(() => b.select(68));
  assert.equal(b.stats().peak, 1);
});

test("reject unsupported policies, duplicate watches and ambiguous values", () => {
  for (const mode of ["daily8", "guard8", "constructor", "single", "fresh4"])
    assert.throws(() => create(watch(1), mode));
  assert.throws(() => create([]));
  assert.throws(() => create([...watch(1), ...watch(1)]));
  assert.throws(() => create([{ id: "X", cap: 0.5 }]));
  const b = create(watch(1));
  assert.throws(() => b.select(-1));
  b.select(0);
  assert.throws(() => b.choose(0, [price(0, 90, [0, 1])]));
  assert.throws(() => b.choose(0, [price(0, Number.NaN)]));
  assert.throws(() => b.choose(0, [price(0, Number.MAX_SAFE_INTEGER + 1)]));
});
