"use strict";
// Independent oracle: retain all quotes, including suppressed ones, for each SKU.
// No PHP, network calls, seller credentials, or archived fixtures are needed.
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../tools/meter.cjs");
const { watch } = require("../tools/frontier_agent.cjs");

const scope = { edition: "winter", currency: "KRW", store: "shop", country: "KR" };
const duration = 1000,
  base = 1800000000000;
const at = (step) => base + step * duration;
const defaults = (depth = 1, pairs = [[10, "A0"]]) => ({
  approved: true,
  depth,
  pairs,
  scope: { ...scope },
  duration,
});
const product = (id, sku, p) => ({
  id,
  sku,
  type: "simple",
  prices: {
    price: String(p ?? 110000),
    currency_code: "KRW",
    currency_minor_unit: 0,
    price_range: null,
  },
  on_sale: p !== null && p < 110000,
  is_in_stock: p !== null,
  is_purchasable: true,
  is_on_backorder: false,
  has_options: false,
});
const frame = (price, fee = 0, threshold = 100000) => ({
  fee,
  threshold,
  products: [product(10, "A0", price)],
});
const copy = (x) => JSON.parse(JSON.stringify(x));
function freeze(x) {
  if (x && typeof x === "object") {
    for (const y of Object.values(x)) freeze(y);
    Object.freeze(x);
  }
  return x;
}
function expected(depth, step, rows) {
  return rows.length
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
}
function first(depth = 1) {
  const empty = M.start(defaults(depth));
  assert.equal(empty.step, -1);
  const start = M.observe(empty, frame(110000), at(0));
  assert.equal(start.state.step, 0);
  assert.equal(start.file, null);
  return start.state;
}
// No incremental summary, deduplication, histogram, or Pareto pruning here.
function brute(previous, p, total, depth) {
  if (p === null || p >= previous[0][0]) return false;
  let hits = 0;
  for (let i = 1; i < previous.length; i++) {
    const [old, paid] = previous[i];
    if (old !== null && old <= p && paid <= total) hits++;
  }
  return hits < depth;
}

test("Every prefix of 16,807 five-observation tapes agrees with full receipt histories at both depths", () => {
  const choices = [
    [90000, 10000],
    [95000, 0],
    [95000, 5000],
    [90000, 0],
    [97000, 3000],
    [110000, 0],
    [null, 0],
  ];
  const frames = choices.map(([p, fee]) => freeze(frame(p, fee)));
  let prefixes = 0,
    leaves = 0;
  for (const depth of [1, 2]) {
    const prior = [[110000, 110000]];
    function visit(state) {
      const step = prior.length;
      if (step > 5) {
        leaves++;
        return;
      }
      const before = JSON.stringify(state);
      for (const [i, [p, fee]] of choices.entries()) {
        const total = p === null ? null : p + fee;
        const want = brute(prior, p, total, depth) ? [["A0", String(p), String(total)]] : [];
        const out = M.observe(state, frames[i], at(step));
        assert.equal(out.file, expected(depth, step, want));
        assert.equal(out.state.step, step);
        prefixes++;
        prior.push([p, total]);
        visit(out.state);
        prior.pop();
      }
      assert.equal(JSON.stringify(state), before);
    }
    visit(first(depth));
  }
  assert.equal(leaves, 2 * 7 ** 5);
  assert.equal(prefixes, 2 * (7 + 49 + 343 + 2401 + 16807));
});

test("Two incomparable earlier prices already cover depth two, and repeated ties each count", () => {
  let state = first(2);
  const quotes = [
    frame(90000, 10000),
    frame(95000, 0),
    frame(95000, 5000),
    frame(89000),
    frame(90000, 10000),
    frame(null),
    frame(89000),
    frame(89000),
  ];
  const sent = [];
  for (const [i, q] of quotes.entries()) {
    const out = M.observe(state, q, at(i + 1));
    if (out.file) sent.push(i + 1);
    state = copy(out.state);
  }
  assert.deepEqual(sent, [1, 2, 4, 7]);
});

test("Flat fee, an inclusive waiver threshold and a later policy-only change use the current quote", () => {
  let state = first();
  const prices = [
    frame(97000, 6000),
    frame(97000, 3000),
    frame(97000, 6000, 97001),
    frame(97000, 6000, 97000),
    frame(97000, 9000, 0),
  ];
  const paid = [];
  for (const [i, q] of prices.entries()) {
    const out = M.observe(state, q, at(i + 1));
    paid.push(out.file === null ? null : JSON.parse(out.file)[7][0][2]);
    state = out.state;
  }
  assert.deepEqual(paid, ["103000", "100000", null, "97000", null]);
});

test("2,048 updates with fee changes, crossed prices, stockouts, SKU reordering and cold restarts", () => {
  const pairs = [
    [10, "A0"],
    [11, "A1"],
    [12, "A2"],
  ];
  for (const depth of [1, 2]) {
    let state = M.start(defaults(depth, copy(pairs)));
    const ledger = pairs.map(() => []);
    let emitted = 0;
    for (let step = 0; step <= 2048; step++) {
      // First generate a long antichain. Follow with gradual declines and partial ties.
      const fee = step < 161 ? step * 310 : (step % 11) * 503;
      const threshold = step < 161 ? 200000 : [100000, 97000, 90000][step % 3];
      const prices =
        step === 0
          ? [110000, 98000, 101000]
          : [
              step < 161 ? 108000 - step * 100 : 94000 - Math.floor((step - 161) / 3),
              step % 19 === 0 ? null : 98000 - ((step * 17) % 3100),
              step % 7 === 0 ? null : 102000 - step * 5,
            ];
      const rows = [];
      const products = pairs.map(([id, sku], i) => {
        const p = prices[i];
        const t = p === null ? null : p + (p >= threshold ? 0 : fee);
        if (step && brute(ledger[i], p, t, depth)) rows.push([sku, String(p), String(t)]);
        ledger[i].push([p, t]);
        return product(id, sku, p);
      });
      const input = { fee, threshold, products: step % 2 ? products.reverse() : products };
      const out = M.observe(state, input, at(step));
      assert.equal(out.file, expected(depth, step, rows), "depth " + depth + " step " + step);
      emitted += rows.length;
      state = step % 17 === 0 ? copy(out.state) : out.state;
    }
    assert.equal(state.step, 2048);
    assert(emitted > 500);
  }
});

test("Snapshot inputs are immutable, approved identities are detached, and branches cannot alias", () => {
  const spec = defaults();
  const empty = M.start(spec);
  spec.scope.store = "other";
  spec.pairs[0][1] = "B0";
  const original = frame(110000);
  const enrolled = M.observe(empty, original, at(0)).state;
  original.products[0].prices.price = "10000";
  const sale = frame(97000, 5000);
  const out = M.observe(freeze(enrolled), sale, at(1));
  assert.equal(out.file, expected(1, 1, [["A0", "97000", "102000"]]));
  const before = copy(out.state);
  sale.products[0].sku = "OTHER";
  sale.products[0].prices.price = "20000";
  assert.deepEqual(copy(out.state), before);
  const next = M.observe(freeze(out.state), freeze(frame(97000, 3000)), at(2));
  const alternate = M.observe(copy(out.state), frame(97000, 6000), at(2));
  assert.equal(next.file, expected(1, 2, [["A0", "97000", "100000"]]));
  assert.equal(alternate.file, null);
});

test("Reject inactive or malformed approvals and substituted or incomplete products", () => {
  for (const change of [
    { approved: false },
    { approved: 1 },
    { depth: 0 },
    { depth: 3 },
    { depth: "2" },
    { duration: 999 },
    { duration: 86400001 },
    { scope: { ...scope, currency: "USD" } },
    { scope: { ...scope, country: "US" } },
    { pairs: [] },
    {
      pairs: [
        [1, "A"],
        [2, "a"],
      ],
    },
    {
      pairs: [
        [1, "A"],
        [1, "B"],
      ],
    },
    { pairs: [[0, "A0"]] },
    { pairs: [[10, "BAD/ID"]] },
    { pairs: Array.from({ length: 101 }, (_, i) => [i + 1, "S" + i]) },
  ])
    assert.throws(() => M.start({ ...defaults(), ...change }), JSON.stringify(change));
  assert.throws(() => M.observe(M.start(defaults()), frame(null), at(0)));
  const state = first();
  const old = JSON.stringify(state);
  for (const change of [
    { fee: -1 },
    { fee: 0.1 },
    { fee: "0" },
    { threshold: -1 },
    { threshold: "0" },
    { threshold: 0.5 },
    { products: [] },
    { products: [product(11, "A0", 91000)] },
    { products: [product(10, "a0", 91000)] },
    { products: [product(10, "A0", 91000), product(11, "A1", 92000)] },
    { products: [{ ...product(10, "A0", 91000), is_on_backorder: true }] },
    { products: [{ ...product(10, "A0", 91000), type: "variable" }] },
    {
      products: [
        {
          ...product(10, "A0", 91000),
          prices: { price: "91000", currency_code: "USD", currency_minor_unit: 0 },
        },
      ],
    },
  ])
    assert.throws(
      () => M.observe(state, { ...frame(91000), ...change }, at(1)),
      JSON.stringify(change),
    );
  for (const t of [-1, at(0), at(1) - 1, at(1) + 0.5, Number.MAX_SAFE_INTEGER, NaN])
    assert.throws(() => M.observe(state, frame(90000), t), String(t));
  assert.equal(JSON.stringify(state), old);
  assert.equal(
    M.observe(state, frame(90000), at(1)).file,
    expected(1, 1, [["A0", "90000", "90000"]]),
  );
});

const grant = {
  scope,
  format: "meter-1",
  item: "A0",
  localId: "phone",
  registeredStep: 0,
  registeredAt: base,
  depth: 2,
  price: "110000",
  unitLimit: "97000",
  ceiling: "100000",
  maxAge: 800,
  reserve: 10,
  approved: true,
  until: at(4096),
};
const trusted = (step, depth = 2) => ({
  scope,
  registeredStep: 0,
  step,
  observedAt: at(step),
  validUntil: at(step + 1),
  depth,
  approved: true,
});
const quote = (task, extra = "3000", observedAt = task.at + 1) => ({
  ...scope,
  item: task.item,
  forTask: task,
  quantity: 1,
  step: task.step,
  available: true,
  price: task.price,
  extra,
  total: String(Number(task.price) + Number(extra)),
  observedAt,
});

test("Dropped first hit beyond step 64 and a cold restart still produce a single verified receipt", () => {
  let state = first(2),
    agent = watch(grant),
    notices = [];
  for (let step = 1; step <= 1030; step++) {
    // The same listing price survives a stockout. Shipping only changes at step 1025.
    const snap = frame(step === 819 ? null : 97000, step >= 1025 ? 3000 : 6000);
    const result = M.observe(state, snap, at(step));
    state = step % 64 === 0 ? copy(result.state) : result.state;
    if (step === 1024) agent = watch(grant, copy(agent.checkpoint()));
    if (!result.file) continue;
    notices.push(step);
    if (step === 1025) continue;
    const d = agent.observe(result.file, trusted(step), at(step) + 1);
    if (step <= 2) {
      assert.equal(d.state, "quiet");
      continue;
    }
    assert.equal(step, 1026);
    assert.equal(d.state, "check");
    assert.equal(d.task.total, "100000");
    assert.equal(agent.accepts(d.task, quote(d.task), at(step) + 3), true);
    agent = watch(grant, copy(agent.checkpoint()));
    assert.equal(agent.observe(result.file, trusted(step), at(step) + 4).state, "closed");
    assert.equal(agent.accepts(d.task, quote(d.task), at(step) + 4), false);
  }
  assert.deepEqual(notices, [1, 2, 1025, 1026]);
});

test("A restarted reader at step 256 rejects old messages and pending carts, then verifies today's exact fee", () => {
  const price = [["A0", "97000", "100000"]],
    file = (i) => expected(2, i, price);
  let reader = watch(grant);
  const old = reader.observe(file(256), trusted(256), at(256) + 1).task;
  const saved = copy(reader.checkpoint());
  reader = watch(grant, saved);
  assert.equal(reader.accepts(old, quote(old), at(256) + 2), false);
  for (const step of [1, 63, 64, 255, 256])
    assert.equal(reader.observe(file(step), trusted(step), at(256) + 3).state, "old");
  assert.throws(() => watch({ ...grant, format: "front-1" }, saved));
  assert.throws(() => watch({ ...grant, localId: "different" }, saved));
  assert.throws(() => reader.observe(file(257), trusted(258), at(257) + 1));
  const d = reader.observe(file(257), trusted(257), at(257) + 2);
  assert.equal(d.state, "check");
  assert.equal(d.task.total, "100000");
  assert.equal(reader.accepts(d.task, quote(d.task, "2000"), at(257) + 4), false);
  assert.equal(reader.accepts(d.task, quote(d.task, "3000", at(257) + 5), at(257) + 6), true);
});

test("Early-step meter notices cannot cross into legacy grants or be downgraded", () => {
  const file = expected(2, 1, [["A0", "97000", "100000"]]);
  const legacy = { ...grant };
  delete legacy.format;
  const old = watch(legacy),
    meter = watch(grant);
  assert.throws(() => old.observe(file, trusted(1), at(1) + 1));
  assert.throws(() => meter.observe(file.replace("meter-1", "front-1"), trusted(1), at(1) + 1));
  assert.throws(() => watch(grant, copy(old.checkpoint())));
  assert.throws(() => watch(legacy, copy(meter.checkpoint())));
  for (const extra of [
    { approved: false },
    { registeredStep: 1 },
    { depth: 1 },
    { validUntil: at(2) + 1 },
    { scope: { ...scope, edition: "spring" } },
  ])
    assert.throws(() => meter.observe(file, { ...trusted(1), ...extra }, at(1) + 1));
  const task = meter.observe(file, trusted(1), at(1) + 1).task;
  assert.equal(meter.accepts(task, quote(task), task.before), false);
});

test("All 100 approved products fit the full file even when the last row is past a 3,072-byte signal", () => {
  const pairs = Array.from({ length: 100 }, (_, i) => [i + 10, "ITEM" + i + "X".repeat(29)]);
  const spec = defaults(2, pairs);
  const batch = (p) => ({
    ...frame(p, 3000),
    products: pairs.map(([id, sku]) => product(id, sku, p)),
  });
  const seeded = M.observe(M.start(spec), batch(110000), at(0)).state;
  const { file } = M.observe(seeded, batch(97000), at(1));
  assert(Buffer.byteLength(file) > 3072 && Buffer.byteLength(file) <= 16384);
  assert.equal(
    file,
    expected(
      2,
      1,
      pairs.map(([, sku]) => [sku, "97000", "100000"]),
    ),
  );
  const last = pairs.at(-1)[1];
  const reader = watch({ ...grant, item: last });
  const d = reader.observe(file, trusted(1), at(1) + 1);
  assert.equal(d.state, "check");
  assert.equal(d.task.item, last);
  assert.equal(reader.accepts(d.task, quote(d.task), at(1) + 3), true);
});

test("Policy changes are distinguished from product edits, even when no notice is due", () => {
  let state = M.start(defaults());
  const changes = [
    [frame(110000, 3000), false, false],
    [frame(110000, 6000), true, false],
    [frame(97000, 6000), false, true],
    [frame(97000, 6000, 97001), true, false],
    [frame(97000, 6000, 97000), true, true],
    [frame(97000, 6000, 97000), false, false],
  ];
  for (const [step, [snapshot, change, send]] of changes.entries()) {
    const out = M.observe(copy(state), snapshot, at(step));
    assert.equal(out.changed, change);
    assert.equal(!!out.file, send);
    state = out.state;
  }
  const saved = JSON.stringify(state);
  for (const mutate of [
    (s) => (s.scope.edition = "different"),
    (s) => (s.pairs[0][1] = "A1"),
    (s) => s.step++,
    (s) => s.validUntil--,
    (s) => s.last.fee++,
    (s) => s.kept[0].pop(),
    (s) => s.initial[0]++,
  ]) {
    const corrupted = JSON.parse(saved);
    mutate(corrupted);
    assert.throws(() => M.observe(corrupted, frame(96000), at(changes.length)));
  }
  assert.equal(JSON.stringify(state), saved);
});

test("Repeated declines and ties do not retain a full price tape, but incomparable points can grow", () => {
  for (const depth of [1, 2]) {
    let state = first(depth);
    for (let i = 1; i <= 512; i++) {
      state = M.observe(state, frame(100000 - i), at(i)).state;
      assert.equal(state.kept[0].length, Math.min(i, depth));
    }
    for (let i = 513; i <= 1024; i++) state = M.observe(state, frame(99488), at(i)).state;
    assert.deepEqual(
      state.kept[0],
      Array.from({ length: depth }, () => [99488, 99488]),
    );
    state = first(depth);
    for (let i = 1; i <= 128; i++) {
      state = M.observe(state, frame(90000 - i, i * 2), at(i)).state;
      assert.equal(state.kept[0].length, i);
    }
  }
});

test("A reader validates canonical full bodies, times and step numbers beyond 32-bit boundaries", () => {
  const step = 2 ** 32 + 67,
    t = at(step),
    normal = [["A0", "97000", "100000"]];
  const config = { ...grant, until: at(step + 2) };
  const file = expected(2, step, normal);
  for (const bad of [
    file + " ",
    file.replace('"97000"', '"097000"'),
    file.replace('"100000"', '"95000"'),
    file.replace(JSON.stringify(normal), "null"),
    file.replace(JSON.stringify(normal), "[]"),
    file.replace(JSON.stringify(normal), JSON.stringify([...normal, ["a0", "97000", "100000"]])),
    file.replace(
      JSON.stringify(normal),
      JSON.stringify(Array.from({ length: 101 }, (_, i) => ["A" + i, "1", "2"])),
    ),
  ]) {
    assert.throws(() => watch(config).observe(bad, trusted(step), t + 1));
  }
  const agent = watch(config);
  assert.equal(agent.observe(file, trusted(step), t + 1).task.step, step);
  const resumed = watch(config, copy(agent.checkpoint()));
  assert.equal(resumed.observe(file, trusted(step), t + 2).state, "old");
  assert.equal(
    resumed.observe(expected(2, step + 1, normal), trusted(step + 1), at(step + 1) + 1).state,
    "check",
  );
});
