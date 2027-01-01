"use strict";
// Each mask describes which complete observations a single receiver saw.
// A missed post-filter message must not advance its stored observation.
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../tools/meter.cjs");
const R = require("../tools/rejoin.cjs");
const { watch } = require("../tools/frontier_agent.cjs");
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const at = (i) => 1800000000000 + i * 1000;
const enroll = (depth = 1, pairs = [[10, "A0"]]) =>
  M.start({ scope, pairs, depth, duration: 1000, approved: true });
const sku = (id, item, p) => ({
  id,
  sku: item,
  type: "simple",
  prices: {
    price: String(p ?? 110),
    currency_code: "KRW",
    currency_minor_unit: 0,
    price_range: null,
  },
  is_in_stock: p !== null,
  is_on_backorder: false,
  has_options: false,
  is_purchasable: true,
  on_sale: p !== null && p < 110,
});
const snapshot = (p, fee = 0, threshold = 110) => ({ fee, threshold, products: [sku(10, "A0", p)] });
const instant = (step, rows, depth = 1) => ({
  scope: { ...scope },
  step,
  observedAt: at(step),
  validUntil: at(step + 1),
  depth,
  rows,
});
const item = (p, t, id = "A0") => [id, String(p), String(t)];
const file = ({ step, depth, rows }) =>
  rows.length
    ? JSON.stringify([
        "meter-1",
        ["shop", "KR", "KRW", "winter"],
        0,
        step,
        at(step),
        at(step + 1),
        depth,
        rows,
      ])
    : null;
const copy = (x) => JSON.parse(JSON.stringify(x));
function advance(prior, input) {
  const step = prior.step + 1;
  const result = M.observe(prior, input, at(step));
  const current = R.view(result.state, input);
  return { ...result, current };
}

test("Every price path, availability mask and pair of spending limits preserves the first reachable purchase", () => {
  // Include a stockout, a regular price, incomparable prices, a repeated unit
  // price with a different total, and a fee just above the 100-won ceiling.
  const options = [null, [110, 110], [90, 100], [95, 95], [95, 100], [97, 101]];
  const prices = [1, 89, 90, 94, 95, 96, 97, 98, 100, 109];
  const totals = [1, 89, 90, 94, 95, 96, 97, 99, 100, 101, 102];
  let cases = 0,
    masks = 0,
    paths = 0;
  const tape = [];
  function visit() {
    if (tape.length < 4) {
      for (const x of options) {
        tape.push(x);
        visit();
        tape.pop();
      }
      return;
    }
    paths++;
    const views = tape.map((x, i) => instant(i + 1, x && x[0] < 110 ? [item(...x)] : []));
    for (let mask = 0; mask < 16; mask++) {
      masks++;
      let previous = instant(0, []),
        sent = 0;
      for (let i = 0; i < 4; i++) {
        if (!(mask & (1 << i))) continue;
        const packet = R.select(previous, views[i]);
        if (packet !== null) {
          assert.equal(packet, file(views[i]));
          sent |= 1 << i;
        }
        previous = views[i];
      }
      for (const unit of prices)
        for (const total of totals) {
          // Independent oracle enumerates receipts. It knows neither the selection
          // rule nor the content of the preceding view.
          let full = 0,
            filtered = 0;
          for (let i = 0; i < 4; i++) {
            const x = tape[i];
            if (!x || x[0] > unit || x[1] > total) continue;
            if (!full && mask & (1 << i)) full = i + 1;
            if (!filtered && sent & (1 << i)) filtered = i + 1;
          }
          if (full !== filtered)
            assert.fail(JSON.stringify({ tape, mask, unit, total, full, filtered }));
          cases++;
        }
    }
  }
  visit();
  assert.deepEqual({ paths, masks, cases }, { paths: 1296, masks: 20736, cases: 2280960 });
});

test("A reconnect after two lost notices finds the live price even if both seller slots were spent", () => {
  const config = {
    format: "meter-1",
    scope,
    registeredStep: 0,
    registeredAt: at(0),
    item: "A0",
    localId: "private",
    approved: true,
    price: "110",
    unitLimit: "97",
    ceiling: "100",
    depth: 2,
    until: at(9),
    maxAge: 900,
    reserve: 50,
  };
  const reader = watch(config);
  let { state, current: seen } = advance(enroll(2), snapshot(110));
  assert.deepEqual(seen, instant(0, [], 2));
  assert.equal(R.select(null, seen), null);
  const lost = [];
  for (const i of [1, 2, 3]) {
    const result = advance(state, snapshot(97, 3));
    state = copy(result.state);
    assert.deepEqual(result.current, instant(i, [item(97, 100)], 2));
    if (i < 3) {
      lost.push(result.file);
      continue;
    }
    assert.equal(result.file, null);
    const packet = R.select(seen, result.current);
    assert.equal(packet, file(result.current));
    assert.equal(R.select(null, result.current), packet);
    const task = reader.observe(
      packet,
      { step: i, observedAt: at(i), validUntil: at(i + 1) },
      at(i) + 10,
    ).task;
    assert.equal(task.total, "100");
    const quote = {
      ...scope,
      item: "A0",
      forTask: task,
      step: i,
      quantity: 1,
      available: true,
      observedAt: at(i) + 20,
      price: "97",
      extra: "3",
      total: "100",
    };
    assert(reader.accepts(task, quote, at(i) + 21));
    const resumed = watch(config, copy(reader.checkpoint()));
    assert.equal(
      resumed.observe(packet, { step: i, observedAt: at(i), validUntil: at(i + 1) }, at(i) + 22)
        .state,
      "closed",
    );
    seen = result.current;
  }
  assert(lost.every(Boolean));
  const next = advance(state, snapshot(97, 3));
  assert.equal(R.select(seen, next.current), null);
  assert.equal(R.select(null, next.current), file(next.current));
});

test("Adjacent comparisons are SKU-specific and numerical, even across different digit lengths", () => {
  const then = instant(8, [
    item(100, 110),
    item(95, 110, "B"),
    item(95, 100, "C"),
    item(90, 95, "D"),
    item(96, 106, "G"),
  ]);
  const now = instant(9, [
    item(99, 115),
    item(97, 109, "B"),
    item(95, 100, "C"),
    item(100, 110, "D"),
    item(95, 100, "F"),
  ]);
  // A: lower unit only. B: lower total only. C: tied. D: both higher.
  // F: appeared. G: disappeared and cannot be emitted from the old view.
  const before = copy([then, now]);
  assert.equal(R.select(then, now), file(instant(9, [now.rows[0], now.rows[1], now.rows[4]])));
  assert.equal(R.select(null, now), file(now));
  assert.equal(R.select(instant(7, then.rows), now), file(now));
  assert.equal(R.select(then, instant(9, [])), null);
  assert.deepEqual([then, now], before);
});

test("A waiver at equality and a return from stockout are visible even when a prior minimum covers both", () => {
  let { state, current } = advance(enroll(), snapshot(110));
  const steps = [
    [snapshot(97, 6), [item(97, 103)], true],
    [snapshot(97, 6, 97), [item(97, 97)], true],
    [snapshot(97, 6, 98), [item(97, 103)], false],
    [snapshot(97, 6, 97), [item(97, 97)], true],
    [snapshot(null), [], false],
    [snapshot(97, 6, 97), [item(97, 97)], true],
    [snapshot(110), [], false],
    [snapshot(111), [], false],
    [snapshot(99, 1), [item(99, 100)], true],
  ];
  for (const [i, [input, rows, emit]] of steps.entries()) {
    const result = advance(state, input);
    assert.deepEqual(result.current, instant(i + 1, rows));
    assert.equal(R.select(current, result.current), emit ? file(result.current) : null);
    if ([3, 5, 8].includes(i)) assert.equal(result.file, null);
    state = result.state;
    current = result.current;
  }
});

test("The view uses each original registration price and the approved IDs rather than raw product order", () => {
  const pairs = [
    [10, "A0"],
    [11, "B"],
    [12, "C"],
  ];
  const fixture = (prices) => ({
    fee: 3,
    threshold: 95,
    products: pairs.map(([id, key], i) => sku(id, key, prices[i])).reverse(),
  });
  const init = advance(enroll(2, pairs), fixture([100, 90, 110]));
  const data = fixture([94, 91, 95]);
  const result = advance(init.state, data);
  assert.deepEqual(result.current, instant(1, [item(94, 97), item(95, 95, "C")], 2));
  const saved = copy(result.current);
  data.products[0].prices.price = "10";
  assert.deepEqual(result.current, saved);
  assert.equal(R.select(init.current, result.current), file(saved));
  const later = advance(result.state, fixture([95, 89, 95]));
  assert.equal(
    R.select(result.current, later.current),
    file(instant(2, [item(95, 95), item(89, 92, "B")], 2)),
  );
});

test("Do not bridge a replay, overlap, clock reversal or a foreign enrollment", () => {
  const prior = instant(9, [item(95, 100)]);
  const next = instant(10, [item(90, 95)]);
  for (const bad of [
    instant(8, []),
    instant(9, []),
    { ...next, step: 9 },
    { ...next, observedAt: at(10) - 1 },
    { ...next, observedAt: at(8), validUntil: at(9) },
    { ...next, scope: { ...scope, edition: "new" } },
    { ...next, scope: { ...scope, store: "other" } },
    { ...next, depth: 2 },
  ])
    assert.throws(() => R.select(prior, bad));
  assert.equal(R.select(prior, next), file(next));
});

test("Invalid observations cannot be treated as empty or as reconnects", () => {
  const single = instant(1, [item(97, 100)]);
  const next = instant(2, [item(97, 100)]);
  for (const broken of [
    { ...single, step: 0 },
    { ...single, observedAt: NaN },
    { ...single, validUntil: single.observedAt },
    { ...single, depth: 3 },
    { ...single, scope: { ...scope, currency: "USD" } },
    { ...single, rows: null },
    { ...single, rows: [["A0", null, null]] },
    { ...single, rows: [item(97, 96)] },
    { ...single, rows: [item(97, 100), item(97, 100, "a0")] },
    { ...single, rows: Array.from({ length: 101 }, (_, i) => item(90, 96, "P" + i)) },
  ]) {
    assert.throws(() => R.select(null, broken));
    assert.throws(() => R.select(broken, next));
  }
  const init = advance(enroll(), snapshot(110));
  const result = advance(init.state, snapshot(97, 3));
  assert.throws(() => R.view(result.state, snapshot(97, 4)));
  assert.throws(() => R.view(result.state, snapshot(97, 3, 99)));
  assert.throws(() => R.view({ ...result.state, step: 20 }, snapshot(97, 3)));
});

test("A failed cart or downstream delivery needs a reconnect if the previous view was already consumed", () => {
  const one = instant(1, [item(97, 100)]);
  const two = instant(2, [item(97, 100)]);
  assert.equal(R.select(null, one), file(one));
  assert.equal(R.select(one, two), null);
  assert.equal(R.select(null, two), file(two));
  assert.equal(R.select(null, instant(3, [])), null);
});
