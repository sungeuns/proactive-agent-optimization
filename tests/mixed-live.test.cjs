"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const { palette, label } = require("../optional/pricewindow_live.cjs");
const code = require("../optional/mixed_live.cjs");
const report = require("../results/mixed-live.json");
const stores = ["A", "B"],
  budgets = [1, 2, 4];
const modes = [
  "currentHtml",
  "strict",
  "noticeHtml",
  "node",
  "python",
  "partial",
  "partialPython",
  "earliest",
];
const keys = modes.flatMap((mode) => budgets.map((b) => mode + b));
const items = (store) => [0, 1, 2, 3, 4].map((i) => store + i);

test("Both pinned captures reproduce the published plans, histories, timings and costs", () => {
  assert.deepEqual(code.report(), report);
  assert.notEqual(report.pins[0], report.pins[1]);
  assert.deepEqual(Object.keys(report.summary), keys);
  for (const r of [report, report.repeat]) {
    assert.equal(r.timings.length, 24);
    assert.ok(r.timings.every((t) => t.gap >= 500 && t.remaining > 0));
    assert.ok(r.diagnostics.largest <= 20);
  }
});

// Derive opportunities directly from all cart receipts, even at unvisited times.
function opportunities(rows, id) {
  return rows
    .filter((row) => {
      const cart = row.carts[id];
      return (
        cart.status === "ready" &&
        cart.sku === id &&
        cart.count === 1 &&
        cart.currency === "KRW" &&
        Number.isInteger(cart.total) &&
        cart.total <= 100000
      );
    })
    .map((row) => row.step);
}

// Binary ink masks deliberately ignore the RGB hash and tolerance in the live audit.
function ink(rgb) {
  const mask = Buffer.alloc(rgb.length / 3);
  for (let i = 0, j = 0; i < rgb.length; i += 3, j++)
    mask[j] = Number(rgb[i] + rgb[i + 1] + rgb[i + 2] < 384);
  return mask.toString("base64");
}
test("Independently decode 17,280 cells across 144 screens against the first affordable visit", () => {
  let screens = 0,
    cells = 0,
    nonblank = 0;
  for (const run of [0, 1]) {
    const d = code.load(run);
    const chart = new Map(
      cellBytes(d.screen.calibration)
        .slice(0, palette.length)
        .map((rgb, i) => [ink(rgb), palette[i]]),
    );
    assert.equal(chart.size, palette.length);
    for (const store of stores) {
      const rows = d.scenes[store],
        { timers } = report.schedules[store];
      const expected = keys.flatMap((key) =>
        items(store).map((id) => {
          const eligible = opportunities(rows, id);
          const step = eligible.find((t) => timers[key].includes(t));
          const history = report.histories[id + "-" + key];
          assert.deepEqual(history.eligible, eligible);
          assert.deepEqual(history.seen, step === undefined ? [] : [step]);
          return { id, step };
        }),
      );
      for (const row of rows) {
        assert.deepEqual(Object.keys(row.screen), ["first", "second", "cleared"]);
        for (const [kind, frame] of Object.entries(row.screen)) {
          const pixels = cellBytes(frame.image);
          assert.equal(pixels.length, 120);
          screens++;
          for (const [i, rgb] of pixels.entries()) {
            const { id, step } = expected[i];
            const visible = kind !== "cleared" && step === row.step;
            const actual = chart.get(ink(rgb));
            assert.equal(
              actual,
              visible ? label(id, row.carts[id].total) : "",
              [run, store, row.step, kind, i].join("/"),
            );
            nonblank += Number(actual !== "");
            cells++;
          }
        }
      }
    }
  }
  assert.deepEqual([screens, cells, nonblank], [144, 17280, 364]);
});

test("Equal schedule information matches across HTML, Node and Python, including embargo controls", () => {
  for (const store of stores) {
    const { timers, full, part } = report.schedules[store];
    const embargo = store === "A" ? "A2" : "B1";
    assert.deepEqual(
      part.report.windows,
      full.report.windows.filter(([id]) => id !== embargo),
    );
    assert.deepEqual(
      part.report.held.filter((x) => x.code === "embargo"),
      [{ number: store === "A" ? 3 : 2, code: "embargo" }],
    );
    for (const key of keys) {
      const times = timers[key];
      assert.equal(times.length, Number(key.at(-1)));
      assert.ok(
        times.every((t, i) => Number.isInteger(t) && t >= 1 && t <= 10 && (!i || t > times[i - 1])),
      );
    }
    for (const b of budgets) {
      for (const [left, right] of [
        ["strict", "currentHtml"],
        ["noticeHtml", "node"],
        ["python", "node"],
        ["partialPython", "partial"],
      ]) {
        assert.deepEqual(timers[left + b], timers[right + b]);
        assert.deepEqual(report.summary[left + b], report.summary[right + b]);
        for (const id of items(store))
          assert.deepEqual(
            report.histories[id + "-" + left + b],
            report.histories[id + "-" + right + b],
          );
      }
    }
  }
});

test("The notice loses at one visit, ties at two and wins at four, while first opportunities differ", () => {
  const s = report.summary;
  for (const [mode, expected] of [
    [
      "currentHtml",
      [
        [3, 2, 3],
        [3, 1, 5],
        [6, 2, 8],
      ],
    ],
    [
      "node",
      [
        [2, 2, 4],
        [3, 3, 7],
        [7, 7, 10],
      ],
    ],
    [
      "partial",
      [
        [0, 0, 4],
        [3, 3, 7],
        [7, 7, 10],
      ],
    ],
    [
      "earliest",
      [
        [2, 2, 2],
        [3, 3, 4],
        [6, 6, 9],
      ],
    ],
  ]) {
    assert.deepEqual(
      budgets.map((b) => {
        const { eligible, shown, first, checks } = s[mode + b];
        assert.equal(eligible, 9);
        return [shown, first, checks];
      }),
      expected,
    );
  }
  const rows = code.load(0).scenes.B;
  assert.deepEqual(report.schedules.B.timers.node1, [7]);
  for (const id of ["B3", "B4"]) {
    assert.equal(rows[7].carts[id].total, 101000);
    assert.deepEqual(report.histories[id + "-node1"].seen, []);
  }
  assert.deepEqual(opportunities(rows, "B3"), [9]);
  assert.deepEqual(opportunities(rows, "B4"), [8]);
});

// Enumerate all 10-bit visit masks independently of the recursive fixed() oracle.
function bounds(truth, budget) {
  const choices = [];
  // Assign the highest bit to slot 1 so the earliest tied plan appears first.
  for (let mask = 1023; mask >= 0; mask--) {
    const times = Array.from({ length: 10 }, (_, i) => i + 1).filter((t) => mask & (1 << (10 - t)));
    if (times.length === budget) choices.push(times);
  }
  function score(first) {
    const totals = choices.map(
      (times) =>
        truth.filter((slots) =>
          first ? times.includes(slots[0]) : slots.some((t) => times.includes(t)),
        ).length,
    );
    const best = Math.max(...totals);
    return {
      best,
      bestSlots: choices[totals.indexOf(best)],
      worst: Math.min(...totals),
      sum: totals.reduce((x, y) => x + y, 0),
    };
  }
  return { choices: choices.length, hit: score(false), first: score(true) };
}
test("Exhaustive shared and store-specific schedules bound the same observed cart windows", () => {
  const { scenes } = code.load(0);
  const truth = stores.flatMap((store) => {
    const rows = items(store).map((id) => opportunities(scenes[store], id));
    assert.deepEqual(bounds(rows, 2), report.best[store]);
    return rows;
  });
  for (const b of budgets) assert.deepEqual(bounds(truth, b), report.bounds[b]);
  assert.equal(report.best.A.hit.best + report.best.B.hit.best, 5);
  assert.deepEqual(report.bounds[4].hit.bestSlots, [1, 3, 5, 9]);
});
