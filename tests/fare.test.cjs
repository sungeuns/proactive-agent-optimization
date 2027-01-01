"use strict";
// No store or WP-CLI process. Only the private SQLite file is real.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { policy, revise } = require("../tools/fare.cjs");
const { run, read } = require("../tools/meter_watch.cjs");
const encoded = (fee, threshold) => JSON.stringify({ fee, threshold }) + "\n";
const product = (id, price, stock = true) => ({
  id,
  sku: "P" + id,
  type: "simple",
  prices: { price: String(price), currency_code: "KRW", currency_minor_unit: 0, price_range: null },
  is_in_stock: stock,
  is_purchasable: true,
  has_options: false,
  is_on_backorder: false,
  on_sale: price < 110000,
});
const snapshot = () => ({
  fee: 6000,
  threshold: 100000,
  products: [product(1, 96999), product(2, 97000), product(3, 97001), product(4, 96000, false)],
});

test("Shipping settings accept exactly two canonical won integers, including zero and the maximum", () => {
  for (const fee of [0, 1, 999999999999])
    for (const threshold of [0, 1, 999999999999])
      assert.deepEqual(policy(encoded(fee, threshold)), { fee, threshold });
  for (const value of [undefined, null, true, "1000", -1, 1.25, 1e12, [], {}]) {
    assert.throws(() => policy(encoded(value, 1)));
    assert.throws(() => policy(encoded(1, value)));
  }
  const valid = encoded(0, 1);
  for (const invalid of [
    null,
    {},
    valid.trim(),
    valid + "\n",
    valid.repeat(5),
    valid.replace("\n", "\r\n"),
    '{"threshold":1,"fee":0}\n',
    '{"fee":0,"fee":0,"threshold":1}\n',
    '{"fee":0,"\\u0066ee":0,"threshold":1}\n',
    '{"fee":0,"threshold":1,"products":[]}\n',
    ...["-0", "0.0", "0e1", " 0"].map((v) => valid.replace("0", v)),
  ])
    assert.throws(() => policy(invalid));
});

test("Revision copies the approved products and bounds both fees even when shipping would be free", () => {
  const input = snapshot(),
    original = structuredClone(input);
  const updated = revise(input, { fee: 0, threshold: 0 });
  assert.deepEqual(updated, { ...input, fee: 0, threshold: 0 });
  updated.products[0].prices.price = "1";
  assert.deepEqual(input, original);
  const limit = 999999999999 - 97001;
  assert.equal(revise(input, { fee: limit, threshold: 0 }).fee, limit);
  assert.throws(() => revise({ ...input, fee: limit + 1 }, { fee: 0, threshold: 0 }));
  for (const patch of [
    { fee: limit + 1 },
    { threshold: -0 },
    { fee: 1.5 },
    { fee: "0" },
    { products: [] },
    { validUntil: 1 },
  ]) {
    assert.throws(() => revise(input, { fee: 0, threshold: 0, ...patch }));
  }
  for (const patch of [
    { fee: null },
    { threshold: 1e12 },
    { scope: {} },
    { products: [] },
    { products: [product(1, 1), product(1, 2)] },
    { products: [{ ...product(1, 1), has_options: true }] },
  ])
    assert.throws(() => revise({ ...input, ...patch }, { fee: 0, threshold: 0 }));
});

const at = (i) => 1800000000000 + i * 1000;
function fixture(t) {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "fare-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const dir = path.join(root, "merchant");
  const calls = [];
  const start = [
    "start",
    dir,
    root,
    "shop",
    "winter",
    "1=P1,2=P2,3=P3,4=P4",
    "1",
    "2",
    "--rejoin",
    "--approve",
  ];
  const poll = ["poll", dir, "--check-shipping"];
  const capture = (args, clock, terms = () => encoded(3000, 97000), data = snapshot()) =>
    run(
      args,
      (cwd, ids) => {
        calls.push(["products", cwd, ids]);
        return JSON.stringify(data);
      },
      clock,
      (cwd) => {
        calls.push(["shipping", cwd]);
        return terms();
      },
    );
  capture(start, () => at(0), undefined, {
    ...snapshot(),
    products: [1, 2, 3, 4].map((id) => product(id, 110000)),
  });
  assert.deepEqual(calls.splice(0), [["products", root, [1, 2, 3, 4]]]);
  return { dir, root, calls, capture, start, poll };
}

test("A single approved poll refreshes the same store before publishing and saving the rejoin view", (t) => {
  const { dir, root, calls, capture, poll } = fixture(t);
  const result = capture(poll, () => at(1));
  assert.deepEqual(calls, [
    ["products", root, [1, 2, 3, 4]],
    ["shipping", root],
  ]);
  const rows = [
    ["P1", "96999", "99999"],
    ["P2", "97000", "97000"],
    ["P3", "97001", "97001"],
  ];
  assert.equal(result.changed, true);
  assert.deepEqual(JSON.parse(result.file), [
    "meter-1",
    ["shop", "KR", "KRW", "winter"],
    0,
    1,
    at(1),
    at(2),
    2,
    rows,
  ]);
  const { record } = read(dir);
  assert.deepEqual(record.state.last, { fee: 3000, threshold: 97000 });
  assert.deepEqual(record.view.rows, rows);
  assert.equal(record.view.observedAt, at(1));
  assert.equal(record.view.validUntil, at(2));
  assert.equal(capture(["current", dir], () => at(2) - 1).file, result.file);
  assert.throws(() => capture(["current", dir], () => at(2)));
  calls.length = 0;
  const plain = capture(["poll", dir], () => at(2));
  assert.deepEqual(calls, [["products", root, [1, 2, 3, 4]]]);
  assert.deepEqual(JSON.parse(plain.file)[7][0], ["P1", "96999", "102999"]);
  assert.deepEqual(read(dir).record.state.last, { fee: 6000, threshold: 100000 });
});

test("A shipping change alone can reopen a suppressed discount without restarting the cohort", (t) => {
  const { dir, capture, poll } = fixture(t);
  for (const i of [1, 2, 3]) {
    const result = capture(["poll", dir], () => at(i));
    assert.equal(!!result.file, i < 3);
  }
  const before = read(dir).record.state;
  const result = capture(
    poll,
    () => at(4),
    () => encoded(0, 100000),
  );
  assert.equal(result.changed, true);
  assert.deepEqual(JSON.parse(result.file)[7], [
    ["P1", "96999", "96999"],
    ["P2", "97000", "97000"],
    ["P3", "97001", "97001"],
  ]);
  const after = read(dir).record.state;
  assert.deepEqual(after.initial, before.initial);
  assert.deepEqual(after.pairs, before.pairs);
  assert.equal(after.step, 4);
  assert.equal(
    capture(
      poll,
      () => at(5),
      () => encoded(0, 100000),
    ).changed,
    false,
  );
});

test("A failed check never falls back to the first fee or consumes the slot", (t) => {
  const { dir, capture, poll } = fixture(t);
  capture(poll, () => at(1));
  const old = read(dir);
  const changed = snapshot();
  changed.products[0].sku = "OTHER";
  for (const args of [
    [
      () => {
        throw Error("offline");
      },
    ],
    [() => ""],
    [() => encoded(1e12, 1)],
    [() => encoded(999999999999, 0)],
    [() => encoded(0, 0), changed],
    [() => encoded(0, 0), { ...snapshot(), fee: -1 }],
    [() => encoded(0, 0), { ...snapshot(), products: snapshot().products.slice(1) }],
  ]) {
    assert.throws(() => capture(poll, () => at(2), ...args));
    assert.deepEqual(read(dir), old);
  }
  assert.equal(capture(poll, () => at(2)).step, 2);
});

test("A slow or reversed second read cannot move the original deadline or advance SQLite", (t) => {
  const { dir, capture, poll } = fixture(t);
  const old = read(dir);
  for (const end of [at(1) - 1, at(2), at(3)]) {
    let now = at(1);
    assert.throws(() =>
      capture(
        poll,
        () => now,
        () => {
          now = end;
          return encoded(0, 0);
        },
      ),
    );
    assert.equal(now, end);
    assert.deepEqual(read(dir), old);
  }
  let now = at(1);
  const result = capture(
    poll,
    () => now,
    () => {
      now = at(2) - 1;
      return encoded(0, 0);
    },
  );
  assert.deepEqual(JSON.parse(result.file).slice(4, 6), [at(1), at(2)]);
});

test("A fee refresh expiring during commit cannot publish or replay, and the next slot recovers", (t) => {
  const { dir, capture, poll } = fixture(t);
  const duringCommit = () => at(read(dir).record.state.step === 0 ? 1 : 2);
  assert.throws(() => capture(poll, duringCommit));
  const { record } = read(dir);
  assert.equal(record.state.step, 1);
  assert.deepEqual(record.state.last, { fee: 3000, threshold: 97000 });
  assert.throws(() => capture(["current", dir], () => at(2)));
  const recovered = capture(poll, () => at(2));
  assert.equal(recovered.step, 2);
  assert.deepEqual(JSON.parse(recovered.file)[7], record.view.rows);
});

test("Only poll can request an extra read and a stopped or premature poll never contacts the store", (t) => {
  const { dir, root, calls, capture, start, poll } = fixture(t);
  const invalidStart = [...start];
  invalidStart[1] = path.join(root, "other");
  invalidStart[8] = "--check-shipping";
  assert.throws(() => capture(invalidStart, () => at(0)));
  assert(!fs.existsSync(invalidStart[1]));
  for (const command of ["status", "stop", "current"])
    assert.throws(() => capture([command, dir, poll[2]], () => at(1)));
  for (const extra of [
    ["--check-shipping", "--check-shipping"],
    ["--check-shipping=1"],
    ["--check-shipping", "other"],
  ])
    assert.throws(() => capture(["poll", dir, ...extra], () => at(1)));
  assert.throws(() => capture(poll, () => at(1) - 1));
  capture(["stop", dir], () => at(1));
  assert.throws(() => capture(poll, () => at(1)));
  assert.deepEqual(calls, []);
});

test("A simultaneous stop or a competing commit during the shipping read wins", (t) => {
  for (const command of ["stop", "poll"]) {
    const { dir, capture, poll } = fixture(t);
    let winner;
    assert.throws(() =>
      capture(
        poll,
        () => at(1),
        () => {
          capture([command, dir], () => at(1));
          winner = read(dir);
          return encoded(0, 0);
        },
      ),
    );
    assert.deepEqual(read(dir), winner);
    assert.equal(winner.record.stopped, command === "stop");
  }
});
