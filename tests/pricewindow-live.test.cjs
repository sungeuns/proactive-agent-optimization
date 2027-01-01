"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const live = require("../optional/pricewindow_live.cjs");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const data = live.read();
const result = live.audit(data);
test("first visible quote while the store is open, separate from a sleeping device", () => {
  assert.equal(result.timings.length, 12);
  for (const row of result.timings) assert.ok(row.gap >= 500 && row.remaining > 1000);
  const { page, full, sale, previous, windowHtml, windowJson } = result.summary;
  assert.deepEqual(page, {
    all: 40,
    anyTime: 32,
    eligible: 27,
    first: 27,
    recovered: 0,
    miss: 0,
    invalid: 0,
    late: 0,
    duplicate: 0,
    checks: 42,
  });
  for (const variant of [full, windowHtml, windowJson]) assert.deepEqual(variant, page);
  assert.deepEqual(sale, { ...page, first: 23, miss: 4, checks: 38 });
  assert.deepEqual(previous, { ...page, first: 17, miss: 10, checks: 21 });
  for (const row of Object.values(result.bySchedule)) {
    assert.deepEqual(row.page, row.full);
    assert.deepEqual(row.page, row.windowHtml);
    assert.deepEqual(row.page, row.windowJson);
  }
});
test("price holds and rebounds, stock returns, direct price edits and hidden extra charges", () => {
  for (const [name, step] of [
    ["A0-234", 2],
    ["A1-234", 2],
    ["A4-1234", 2],
    ["B3-13", 3],
  ]) {
    assert.deepEqual(result.marks[name + "-previous"], [step, null]);
    assert.deepEqual(result.marks[name + "-windowJson"], [step, step]);
  }
  assert.deepEqual(result.marks["B2-13-sale"], [1, null]);
  assert.deepEqual(result.marks["B2-13-windowHtml"], [1, 1]);
  assert.deepEqual(result.marks["B1-1234-full"], [null, null]);
  assert.deepEqual(result.marks["A2-234-windowJson"], [null, null]);
  assert.equal(data.scenes.A[1].carts.A4.status, "unavailable");
  assert.equal(data.scenes.B[1].carts.B1.total, 101000);
});
// Second, independent classifier. Ignore all light pixels and use the shape
// of the dark ink alone. Derive labels from the chart, never from receipts.
test("foreground-only labels match every observed cell for both captures", () => {
  const mask = (b) => {
    const ink = Buffer.alloc(b.length / 3);
    for (let i = 0; i < ink.length; i++)
      ink[i] = Number(b[3 * i] + b[3 * i + 1] + b[3 * i + 2] < 384);
    return ink.toString("base64");
  };
  for (const d of [data, live.read(true)]) {
    const chart = cellBytes(d.screen.calibration).slice(0, 41).map(mask);
    assert.equal(new Set(chart).size, 41);
    for (const [k, series] of Object.entries(d.scenes)) {
      for (const r of series) {
        for (const [name, frame] of Object.entries(r.screen)) {
          const keys = cellBytes(frame.image).map((x) => chart.indexOf(mask(x)));
          assert.equal(keys.length, 120);
          for (const [i, index] of keys.entries()) {
            const id = k + (i % 5);
            const policy = ["page", "full", "sale", "previous", "windowHtml", "windowJson"][
              Math.floor(i / 20)
            ];
            const when = ["1234", "234", "2", "13"][Math.floor(i / 5) % 4];
            const shown =
              name !== "cleared" && result.marks[[id, when, policy].join("-")][1] === r.step;
            const total = r.carts[id].total;
            const n = 1 + (k === "B" ? 20 : 0) + 4 * (i % 5) + (total - 97000) / 1000;
            assert.equal(index, shown ? n : 0);
          }
        }
      }
    }
  }
});
test("wrong screen, spacing, cart, plan, HTML or network access cannot count as success", () => {
  for (const change of [
    (r) => (r.screen.first.image = r.screen.cleared.image),
    (r) => (r.screen.second.image = r.screen.cleared.image),
    (r) => (r.screen.cleared.image = r.screen.first.image),
    (r) => (r.screen.second.start = r.screen.first.finish + 499),
    (r) => (r.rows[0].html = r.rows[1].html),
    (r) => (r.carts.A0.sku = "A1"),
    (r) => (r.decision[0] = null),
    (r, d) => (d.network = 1),
    (r, d) => (d.orders = 1),
  ]) {
    const d = structuredClone(data);
    change(d.scenes.A[1], d);
    assert.throws(() => live.audit(d));
  }
});
