"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const clock = require("../tools/catch-clock.js");
const { segments, sum } = require("../optional/catch_clock_retail.cjs");

const date = (n) => "2026-05-" + String(n).padStart(2, "0");
const offer = (sku, amount = 90, start = 2, end = 17, id = "sale") => [
  sku,
  amount,
  id,
  date(start),
  date(end),
];
const register = (...skus) => [
  date(1),
  skus.map((sku) => offer(sku, 100, 1, 17, "base")),
];
const select = (days, limit = 1, flags = {}) =>
  clock.evaluate(days, limit, { ...flags, trace: true });
const picks = (result, mode) =>
  result.visits.slice(1).map((v) => v.selected[mode].map(([sku]) => sku));

// Enumerate actual feasible schedules without augmenting paths or a greedy rule.
function brute(windows, capacity) {
  const free = [capacity, capacity, capacity];
  function next(i) {
    if (i === windows.length) return 0;
    let best = next(i + 1);
    for (const d of windows[i]) {
      if (!free[d]) continue;
      free[d]--;
      best = Math.max(best, 1 + next(i + 1));
      free[d]++;
    }
    return best;
  }
  return next(0);
}

test("Offline ceiling agrees with every four-offer schedule over three days at capacities one and two", () => {
  // Includes non-contiguous eligibility, missing offers and simultaneous expiries.
  for (let mask = 0; mask < 4096; mask++) {
    const windows = Array.from({ length: 4 }, (_, i) =>
      [0, 1, 2].filter((d) => mask & (1 << (3 * i + d))),
    );
    const map = new Map(windows.entries());
    for (const limit of [1, 2]) {
      assert.equal(
        clock.maximum(map, limit),
        brute(windows, limit),
        String([mask, limit]),
      );
    }
  }
});

test("Identical prefixes lead to identical reviews when only future availability changes", () => {
  const a = offer("A"),
    b = offer("B");
  const prefix = [register("A", "B"), [date(2), [b, a]]];
  const first = select(prefix);
  const absent = select([...prefix, [date(3), []]]);
  const retried = select([...prefix, [date(3), [a]]]);
  const kept = select([...prefix, [date(3), [b]]]);
  for (const trial of [absent, retried, kept]) {
    assert.deepEqual(trial.visits.slice(0, 2), first.visits);
  }
  assert.deepEqual([absent.best, retried.best, kept.best], [1, 2, 2]);
  for (const mode of clock.modes) {
    assert.deepEqual(picks(retried, mode), [["A"], []]);
    assert.deepEqual(picks(kept, mode), [["A"], ["B"]]);
  }
});

test("A future deadline can change which initially queued item is chosen after a revision", () => {
  const days = [
    register("A", "B", "C"),
    [
      date(2),
      [offer("A", 90, 2, 3), offer("B", 90, 2, 4), offer("C", 90, 2, 6)],
    ],
    [date(3), [offer("B", 90, 2, 9), offer("C", 90, 2, 6)]],
    [date(4), [offer("B", 90, 2, 9)]],
  ];
  const r = select(days);
  assert.deepEqual(picks(r, "end"), [["A"], ["C"], ["B"]]);
  assert.deepEqual(picks(r, "start"), [["A"], ["B"], []]);
  assert.deepEqual([r.events, r.best, r.gained, r.lost], [3, 3, 1, 0]);
});

test("Reordered reviews can be a swap with no increase in count", () => {
  const r = select([
    register("B", "A"),
    [date(2), [offer("B", 90, 2, 3), offer("A")]],
  ]);
  assert.deepEqual(picks(r, "start"), [["A"]]);
  assert.deepEqual(picks(r, "end"), [["B"]]);
  assert.deepEqual([r.gained, r.lost, r.best], [1, 1, 1]);
});

test("A gap, extension and changed ID preserve a start, while a recycled ID can mark a fresh start", () => {
  const r = select([
    register("A"),
    [date(2), [offer("A", 90, 2, 4)]],
    [date(3), [offer("A", 90, 2, 8)]],
    [date(4), []],
    [date(5), [offer("A", 90, 2, 8, "revision")]],
    [date(6), [offer("A", 85, 2, 8, "revision")]],
    [date(9), [offer("A", 85, 8, 14, "revision")]],
  ]);
  assert.deepEqual([r.events, r.late, r.reused, r.best], [2, 1, 1, 2]);
  assert.deepEqual(r.details.return, {
    hits: 1,
    old: 0,
    duplicates: 2,
    same: 0,
  });
  for (const mode of ["id", "price"]) {
    assert.deepEqual(r.details[mode], {
      hits: 1,
      old: 0,
      duplicates: 1,
      same: 0,
    });
  }
  for (const mode of ["start", "end", "lowerFirst"]) {
    assert.deepEqual(picks(r, mode), [["A"], [], [], [], [], ["A"]]);
    assert.deepEqual(r.details[mode], {
      hits: 2,
      old: 0,
      duplicates: 0,
      same: 0,
    });
  }
});

test("Late eligibility compares the most recent same-ID start, even after a previous change", () => {
  const r = select([
    register("A"),
    [date(2), [offer("A", 120, 2, 15, "base")]],
    [date(3), [offer("A", 100, 2, 15, "base")]],
    [date(4), [offer("A", 100, 4, 15, "base")]],
  ]);
  assert.deepEqual([r.events, r.late, r.same, r.reused], [2, 1, 2, 1]);
  assert.equal(r.details.id.hits, 0);
  assert.equal(r.details.start.hits, 2);
  assert.equal(r.details.return.hits, 1);
});

test("Unwatched rows, prices above the cap and a cheaper pre-registration sale do not create new events", () => {
  const r = select([
    register("A"),
    [date(2), [offer("A", 80, 1), offer("U")]],
    [date(3), [offer("A", 101, 3), offer("U", 85)]],
    [date(5), [offer("A", 100, 3), offer("U", 76)]],
  ]);
  assert.deepEqual([r.registered, r.events, r.late, r.same], [1, 1, 1, 1]);
  assert.equal(r.details.price.old, 1);
  assert.equal(r.details.id.old, 1);
  assert.equal(r.details.return.old, 1);
  for (const mode of ["start", "end", "lowerFirst"]) {
    assert.deepEqual(picks(r, mode), [[], [], ["A"]]);
  }
});

test("Lower-first favors any reduction over an earlier equal-price expiry and breaks discount ties by end", () => {
  const days = [
    register("A", "B", "C"),
    [
      date(2),
      [offer("A", 100, 2, 5), offer("B", 50, 2, 10), offer("C", 99, 2, 7)],
    ],
    [
      date(3),
      [offer("A", 100, 2, 5), offer("B", 50, 2, 10), offer("C", 99, 2, 7)],
    ],
    [date(4), [offer("A", 100, 2, 5)]],
  ];
  const ranked = select(days);
  assert.deepEqual(picks(ranked, "end"), [["A"], ["C"], []]);
  assert.deepEqual(picks(ranked, "lowerFirst"), [["C"], ["B"], ["A"]]);
  assert.equal(ranked.details.lowerFirst.same, 1);
  const strict = select(days, 1, { lower: true });
  assert.deepEqual(picks(strict, "lowerFirst"), [["C"], ["B"], []]);
  assert.equal(strict.events, 2);
  assert.deepEqual(strict.details.lowerFirst, strict.details.end);
});

test("Waiting time precedes code ties and an absence forfeits the old queue position", () => {
  const days = [
    register("A", "AA", "B", "C", "D", "Z"),
    [date(2), [offer("B"), offer("C"), offer("D")]],
    [date(3), [offer("A"), offer("B"), offer("D"), offer("Z")]],
    [date(4), [offer("C"), offer("AA")]],
  ];
  const forward = select(days),
    reverse = select(days, 1, { reverse: true });
  for (const mode of clock.modes) {
    assert.deepEqual(picks(forward, mode), [["B"], ["D"], ["AA"]]);
    assert.deepEqual(picks(reverse, mode), [["D"], ["B"], ["C"]]);
  }
});

test("Each policy reads exactly its projected fields and the generated HTML and JSON agree", () => {
  const row = offer("008-B", 125, 2, 13, "0099");
  const [key, price, id, start, end] = row;
  const expected = {
    price: [key, price],
    return: [key, price],
    id: [key, price, id],
    start: [key, price, start],
    end: [key, price, start, end],
    lowerFirst: [key, price, start, end],
  };
  for (const mode of clock.modes) {
    const projected = clock.project(row, mode);
    assert.deepEqual(projected, expected[mode]);
    const pair = clock.pair([projected]);
    assert.deepEqual(JSON.parse(pair.json), [projected]);
    assert.deepEqual(pair.restored, [projected]);
    assert.equal(
      pair.html,
      "<table><tr>" +
        projected.map((v) => "<td>" + v + "</td>").join("") +
        "</tr></table>",
    );
  }
  const days = [
    register("A", "B"),
    [date(2), [offer("A"), offer("B", 100)]],
    [date(3), []],
  ];
  assert.deepEqual(select(days), select(days, 1, { formats: true }));
});

test("Exclusive expiry is the default and inclusive expiry is explicit", () => {
  const days = [register("X"), [date(3), [offer("X", 75, 2, 3)]]];
  assert.throws(() => select(days), /Invalid dated/);
  assert.equal(select(days, 1, { inclusive: true }).events, 1);
  days[1][0] = date(4);
  assert.throws(() => select(days, 1, { inclusive: true }), /Invalid dated/);
});

test("Invalid dates, duplicate items, unsafe amounts and malformed watch keys fail validation", () => {
  const base = register("A");
  const valid = offer("A");
  for (const rows of [
    [valid, valid],
    [offer("A|x")],
    [offer("abc", 1, 2, 3, "")],
    [offer("<b>")],
    [offer("A", 0)],
    [offer("A", -5)],
    [offer("A", 1.25)],
    [offer("A", 2 ** 53)],
    [offer("A", 100, 3, 4)],
    [offer("A", 100, 2, 2)],
    [[...valid.slice(0, 3), "2026-02-29", date(4)]],
    [valid.slice(0, 4)],
  ])
    assert.throws(() => select([base, [date(2), rows]]), /Invalid dated/);
  for (const days of [
    [],
    [base],
    [base, base],
    [
      [date(1), []],
      [date(2), [valid]],
    ],
    [base, ["2026-05-32", []]],
  ]) {
    assert.throws(() => select(days), /Invalid dated/);
  }
  for (const limit of [0, -1, 0.5, NaN, Infinity])
    assert.throws(() => clock.agent("start", limit), /Invalid dated/);
  assert.throws(() => clock.agent("future", 1), /Invalid dated/);
  assert.throws(() => clock.pair([["<td>", 123]]), /Invalid dated/);
  const visit = clock.agent("price", 1);
  visit(date(1), [["A", 9]]);
  assert.throws(() => visit(date(1), []), /Invalid dated/);
});

test("Repeated branch splits preserve watch ownership, empty visits and the unconstrained event counts", () => {
  const codes = Array.from({ length: 13 }, (_, n) => "X" + n);
  const shop = [
    register(...codes),
    [date(2), codes.slice(4).map((x) => offer(x))],
    [date(3), []],
    [date(4), codes.map((x) => offer(x))],
  ];
  const reordered = shop.map(([day, rows]) => [day, [...rows].reverse()]);
  for (const size of [5, 7]) {
    const split = segments(shop, size);
    assert.deepEqual(split, segments(shop, size));
    const content = (parts) =>
      parts.map((part) =>
        part.map(([d, rows]) => [d, rows.map((r) => r[0]).sort()]),
      );
    assert.deepEqual(content(split), content(segments(reordered, size)));
    assert.deepEqual(
      content(split).map((p) => p.slice(0, 2)),
      content(segments(shop.slice(0, 2), size)),
    );
    assert.equal(split.length, Math.ceil(codes.length / size));
    for (const part of split) {
      const watched = new Set(part[0][1].map((r) => r[0]));
      assert.ok(watched.size <= size);
      assert.equal(part.length, shop.length);
      for (const [, rows] of part)
        for (const [sku] of rows) assert.ok(watched.has(sku));
    }
    for (const [i, [day, rows]] of shop.entries()) {
      assert.ok(split.every((part) => part[i][0] === day));
      assert.deepEqual(
        split.flatMap((part) => part[i][1]).sort(),
        [...rows].sort(),
      );
    }
    const totals = {};
    for (const part of split) sum(totals, clock.evaluate(part, 50));
    assert.deepEqual(totals, clock.evaluate(shop, 50));
  }
});
