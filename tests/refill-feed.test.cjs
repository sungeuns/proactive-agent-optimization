"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict"),
  { createHash } = require("node:crypto");
const R = require("../tools/rejoin.cjs"),
  { pack, unpack, sender } = require("../tools/refill_feed.cjs");
const at = (step) => 1800000000000 + step * 1000;
const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const row = (sku = "A", p = 97000, t = 100000) => [sku, String(p), String(t)];
const frame = (step, rows = [row()], extra = {}) => ({
  scope,
  step,
  observedAt: at(step),
  validUntil: at(step + 1),
  depth: 2,
  rows,
  ...extra,
});
const full = (step, rows, extra) => R.select(null, frame(step, rows, extra));
const replace = (text, i, value) => {
  const d = JSON.parse(text);
  d[i] = value;
  return JSON.stringify(d);
};

test("A compact tie inherits amounts but always carries the new observation and expiry", () => {
  const previous = full(129),
    file = full(130),
    short = pack(previous, file);
  assert.equal(pack(null, previous), previous);
  assert.equal(pack(previous, null), null);
  assert(short.length < file.length);
  assert.deepEqual(JSON.parse(short), [
    "next-1",
    130,
    at(130),
    at(131),
    createHash("sha256").update(previous).digest("base64url"),
    null,
  ]);
  assert.equal(unpack(previous, short), file);
  assert.equal(unpack(null, previous), previous);
  const spaced = full(130, [row()], { observedAt: at(130) + 100 });
  assert.equal(unpack(previous, pack(previous, spaced)), spaced);
});

test("Reordering uses zero-based references, while a changed unit or total is literal", () => {
  const previous = full(1, [row(), row("B"), row("C"), row("D"), row("E")]);
  const price = row("B", 96000, 100000),
    shipping = row("C", 97000, 99000);
  const file = full(2, [row("E"), price, shipping, row(), row("F")]);
  const text = pack(previous, file);
  assert.deepEqual(JSON.parse(text)[5], [4, price, shipping, 0, row("F")]);
  assert.equal(unpack(previous, text), file);
  const changedOnly = full(2, [shipping]);
  assert.equal(pack(previous, changedOnly), changedOnly);
  assert.equal(pack(previous, full(3)), full(3));
});

test("One hundred rows can change order without confusing a wire reference with a decoded file", () => {
  const rows = Array.from({ length: 100 }, (_, i) => row("I" + i, 95000 + i, 100000 + i));
  const first = full(1, rows),
    second = full(2, rows.toReversed()),
    third = full(3, rows);
  const two = pack(first, second),
    three = pack(second, third);
  assert.deepEqual(
    JSON.parse(two)[5],
    rows.map((_, i) => 99 - i),
  );
  assert.equal(unpack(first, two), second);
  assert.equal(unpack(unpack(first, two), three), third);
  assert.throws(() => unpack(two, three));
  assert.throws(() => unpack(first, three));
});

test("An earlier, lost or differently bound observation cannot stand in for the referenced base", () => {
  const base = full(8),
    wire = pack(base, full(9));
  for (const other of [
    null,
    full(7),
    full(8, [row("B")]),
    full(8, [row("A", 97000, 99000)]),
    full(8, undefined, { scope: { ...scope, store: "other" } }),
    full(8, undefined, { scope: { ...scope, edition: "spring" } }),
    full(8, undefined, { depth: 1 }),
  ])
    assert.throws(() => unpack(other, wire));
  assert.throws(() => unpack(base, replace(wire, 4, "wrong")));
  // A current complete snapshot starts decoding again without replaying the loss.
  const current = full(11, [row("B", 93000, 94000)]);
  assert.equal(unpack(base, current), current);
  assert.equal(unpack(null, current), current);
});

test("Reject bad indices, duplicate rows, noncanonical substitutions and malformed wire files", () => {
  const base = full(1, [row(), row("B")]),
    current = full(2, [row(), row("B")]);
  const text = pack(base, current);
  for (const parts of [
    [],
    [-1],
    [2],
    [0.5],
    ["1"],
    [null],
    [false],
    {},
    [0, 0],
    [1, row("b")],
    [0, 1],
    [row(), row("B")],
    [row("C", 101, 100)],
    [["C", null, null]],
    Array(101).fill(1),
  ])
    assert.throws(() => unpack(base, replace(text, 5, parts)));
  for (const bad of [
    null,
    {},
    "bad json",
    "[]",
    "null",
    text + " ",
    current + " ",
    text.replace("next-1", "next-2"),
    current.replace("meter-1", "front-1"),
    JSON.stringify([...JSON.parse(text), 0]),
    " ".repeat(16385),
  ])
    assert.throws(() => unpack(base, bad));
});

test("Even the first publication must be a canonical meter file unless there are no rows", () => {
  const good = full(1);
  assert.equal(pack(null, null), null);
  for (const bad of [
    "",
    false,
    [],
    "bad json",
    good + " ",
    good.replace("meter-1", "front-1"),
    replace(good, 7, []),
    replace(good, 7, [row(), row("a")]),
    replace(good, 5, at(1)),
    pack(good, full(2)),
  ])
    assert.throws(() => pack(null, bad));
});

test("No reference can cross an enrollment, overlap, invalid time or missing step", () => {
  const base = full(5),
    next = full(6),
    text = pack(base, next);
  for (const bad of [
    full(4),
    base,
    full(6, undefined, { depth: 1 }),
    full(6, undefined, { scope: { ...scope, edition: "new" } }),
    full(6, undefined, { scope: { ...scope, store: "other" } }),
    full(6, undefined, { observedAt: at(6) - 1 }),
  ]) {
    assert.throws(() => pack(base, bad));
    assert.throws(() => unpack(base, bad));
  }
  for (const [i, value] of [
    [1, 5],
    [1, 7],
    [1, 6.5],
    [2, at(6) - 1],
    [2, at(7)],
    [3, at(6)],
    [3, Number.MAX_SAFE_INTEGER + 1],
  ])
    assert.throws(() => unpack(base, replace(text, i, value)));
});

test("A sender repeats once per primary opportunity, keeps the current amount, and forgets missing rows", () => {
  const emit = sender();
  let prev = null,
    decoded = null;
  function send(step, rows) {
    const current = frame(step, rows),
      regular = R.select(prev, current);
    const wire = emit(current, regular);
    prev = current;
    if (wire === null) return null;
    decoded = unpack(decoded, wire);
    return decoded;
  }
  assert.equal(send(1, [row()]), full(1));
  const higher = [row("A", 98000, 101000)];
  assert.equal(send(2, higher), full(2, higher));
  assert.equal(send(3, higher), null);
  assert.equal(send(4, [row()]), full(4));
  assert.equal(send(5, []), null);
  assert.equal(send(6, [row()]), full(6));
  assert.equal(send(7, [row()]), full(7));
  for (let i = 8; i <= 150; i++) assert.equal(send(i, [row()]), null);
  const fresh = sender();
  assert.equal(fresh(frame(151), R.select(null, frame(151))), full(151));
});

test("Exhaustive four-step paths with a mirrored second item preserve only candidates and one live repeat", () => {
  // Independent oracle uses complete rows at t, t-1, t-2. A reconnect resets
  // both past observations. It never reads the primary packet or the wire format.
  const choices = [null, [95, 100], [95, 99], [94, 100], [96, 101]];
  const candidate = (x, y) => x && (!y || x[0] < y[0] || x[1] < y[1]);
  let cases = 0;
  for (const a of choices)
    for (const b of choices)
      for (const c of choices)
        for (const d of choices) {
          const path = [
            [a, d],
            [b, c],
            [c, b],
            [d, a],
          ];
          const views = path.map((pair, i) =>
            frame(
              i + 1,
              pair.flatMap((x, k) => (x ? [row(k ? "B" : "A", ...x)] : [])),
            ),
          );
          for (let mask = 0; mask < 16; mask++) {
            let emit = sender(),
              previous = null,
              decoded = null,
              prior = [],
              older = [];
            for (const [i, view] of views.entries()) {
              if (!(mask & (1 << i))) {
                emit = sender();
                previous = decoded = null;
                older = prior = [];
                continue;
              }
              const expected = path[i].flatMap((x, k) =>
                x && (candidate(x, prior[k]) || candidate(prior[k], older[k]))
                  ? [row(k ? "B" : "A", ...x)]
                  : [],
              );
              const message = emit(view, R.select(previous, view));
              const actual = message === null ? null : unpack(decoded, message);
              assert.equal(actual, full(i + 1, expected));
              if (message !== null) decoded = actual;
              previous = view;
              older = prior;
              prior = path[i];
            }
            cases++;
          }
        }
  assert.equal(cases, 10000);
});
