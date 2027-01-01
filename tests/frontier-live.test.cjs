"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const code = require("../optional/frontier_live.cjs"),
  report = require("../results/frontier-live.json");
const modes = ["dailyHtml", "matchedHtml", "over", "unit", "total", "either", "first", "second"];
const profiles = ["all", "dual", "loss"],
  stores = ["A", "B"];
const items = (s) => Array.from({ length: 5 }, (_, i) => s + i);
const label = (sku, total) => sku + " " + total.toLocaleString("en-US");
const palette = [
  "",
  ...stores.flatMap(items).flatMap((id) => [97000, 98000, 99000, 100000].map((n) => label(id, n))),
];

test("Two distinct sealed cart and screen runs reproduce the published evidence", () => {
  assert.deepEqual(code.report(), report);
  assert.notEqual(report.pins[0], report.pins[1]);
  assert.deepEqual(
    Object.keys(report.summary),
    modes.flatMap((m) => profiles.map((p) => m + "-" + p)),
  );
  for (const record of [report, report.repeat]) {
    assert.equal(record.timings.length, 24);
    assert(record.timings.every((t) => t.gap >= 500 && t.slack > 0));
    assert(record.diagnostics.largest <= 20);
  }
});

// Obtain the publication set by testing all possible first-hit thresholds on
// actual guest receipts. Each observed amount is a breakpoint for a <= rule.
function observations(rows, sku) {
  const all = [];
  for (const [index, row] of rows.entries()) {
    assert.equal(row.step, index);
    const c = row.carts[sku],
      p = row.rows.find((x) => x.id === sku);
    if (!p.stock) {
      assert.equal(c.status, "unavailable");
      assert.equal(c.count, 0);
      assert.equal(c.total, null);
      continue;
    }
    assert.deepEqual(
      [c.status, c.sku, c.currency, c.count, c.tax, c.discount, c.coupon_applied],
      ["ready", sku, "KRW", 1, 0, 0, false],
    );
    assert(Number.isSafeInteger(c.shipping) && Number.isSafeInteger(c.total));
    assert.equal(c.total - c.shipping, Number(p.price));
    assert.equal(c.shipping, +p.price < row.terms.minimum ? row.terms.fee : 0);
    if (index > 0 && index < 11)
      all.push({ step: index, price: c.total - c.shipping, total: c.total });
  }
  const base = rows[0].carts[sku];
  const sale = all.filter((r) => r.price < base.total - base.shipping);
  const unit = new Set(),
    total = new Set(),
    first = new Set(),
    second = new Set();
  for (const a of sale) {
    unit.add(sale.find((r) => r.price <= a.price).step);
    total.add(sale.find((r) => r.total <= a.total).step);
    for (const b of sale) {
      const eligible = sale.filter((r) => r.price <= a.price && r.total <= b.total);
      if (eligible.length) first.add(eligible[0].step);
      for (const x of eligible.slice(0, 2)) second.add(x.step);
    }
  }
  const daily = new Set(all.map((x) => x.step));
  return {
    all,
    sent: {
      dailyHtml: daily,
      matchedHtml: first,
      over: daily,
      unit,
      total,
      either: new Set([...unit, ...total]),
      first,
      second,
    },
  };
}

function verifySeries(run) {
  const summary = {},
    histories = {},
    traffic = {},
    cells = {};
  for (const store of stores) {
    const rows = run.scenes[store],
      ids = items(store);
    const products = ids.map((id) => observations(rows, id));
    cells[store] = [];
    traffic[store] = {};
    for (const m of modes) {
      const dates = products.flatMap((x) => [...x.sent[m]]);
      const steps = [...new Set(dates)].sort((a, b) => a - b);
      traffic[store][m] = { sent: steps.length, rows: dates.length, steps };
      for (const profile of profiles) {
        const key = m + "-" + profile;
        const tally = (summary[key] ??= { eligible: 0, available: 0, first: 0, shown: 0, checks: 0 });
        for (const [index, id] of ids.entries()) {
          const { all, sent } = products[index];
          const eligible = all.filter(
            (x) => x.total <= 100000 && x.price <= (profile === "all" ? 100000 : 97000),
          );
          const reachable = eligible.slice(profile === "loss" ? 1 : 0);
          const seen = reachable.find(
            (x) => sent[m].has(x.step) && x.total + (m === "over" ? 1000 : 0) <= 100000,
          );
          const shown = seen ? [seen.step] : [];
          histories[id + "-" + key] = {
            eligible: eligible.map((x) => x.step),
            checked: shown,
            shown,
          };
          tally.eligible += Number(eligible.length > 0);
          tally.available += Number(reachable.length > 0);
          tally.shown += shown.length;
          tally.checks += shown.length;
          tally.first += Number(!!seen && seen.step === eligible[0].step);
          cells[store].push({ id, seen });
        }
      }
    }
    for (const r of rows) {
      const decisions = cells[store].map(({ seen }) =>
        seen?.step === r.step ? String(seen.price) : null,
      );
      assert.deepEqual(r.decision, decisions);
    }
  }
  assert.deepEqual(traffic, report.traffic);
  assert.deepEqual(summary, report.summary);
  assert.deepEqual(histories, report.histories);
  return cells;
}

// Threshold a monochrome mask of the independently painted calibration grid.
// Neither the live reader's RGB lookup nor its error tolerance is used.
function ink(rgb) {
  const mask = Buffer.alloc(rgb.length / 3);
  for (let i = 0; i < rgb.length; i += 3)
    mask[i / 3] = Number(rgb[i] + rgb[i + 1] + rgb[i + 2] < 384);
  return mask.toString("base64");
}

test("Guest receipts and ink identify the first reachable display in every one of 17,280 cells", () => {
  let screens = 0,
    cells = 0,
    lit = 0;
  for (const i of [0, 1]) {
    const d = code.load(i),
      truth = verifySeries(d);
    assert.deepEqual([d.network, d.orders], [0, 0]);
    const chart = new Map();
    for (const [k, rgb] of cellBytes(d.screen.calibration).entries()) {
      const mask = ink(rgb),
        name = palette[k % palette.length];
      if (chart.has(mask)) assert.equal(chart.get(mask), name);
      chart.set(mask, name);
    }
    assert.equal(chart.size, palette.length);
    for (const store of stores) {
      let past = 0;
      for (const row of d.scenes[store]) {
        assert(row.begin >= past);
        assert.equal(row.deadline - row.begin, 3000);
        past = row.deadline;
        assert.deepEqual(Object.keys(row.screen), ["first", "second", "cleared"]);
        assert(row.screen.second.start >= row.screen.first.finish + 500);
        assert(row.cleared < row.deadline);
        for (const [kind, frame] of Object.entries(row.screen)) {
          screens++;
          const pixels = cellBytes(frame.image);
          assert.equal(pixels.length, 120);
          for (const [k, rgb] of pixels.entries()) {
            const { id, seen } = truth[store][k];
            const wanted = kind !== "cleared" && seen?.step === row.step ? label(id, seen.total) : "";
            const got = chart.get(ink(rgb));
            assert.equal(got, wanted, [i, store, row.step, kind, k].join("/"));
            cells++;
            lit += Number(got !== "");
          }
        }
      }
    }
  }
  assert.deepEqual([screens, cells, lit], [144, 17280, 588]);
});

test("One lost first opportunity still leaves seven reachable, including restock and an unchanged price", () => {
  const h = report.histories,
    s = report.summary;
  assert.deepEqual(s["second-loss"], { eligible: 8, available: 7, first: 0, shown: 7, checks: 7 });
  assert.deepEqual(s["first-loss"], { eligible: 8, available: 7, first: 0, shown: 1, checks: 1 });
  for (const id of stores.flatMap(items)) {
    const daily = h[id + "-dailyHtml-dual"],
      lost = h[id + "-second-loss"];
    assert.deepEqual(lost.eligible, daily.eligible);
    assert.deepEqual(lost.shown, daily.eligible.slice(1, 2));
    assert.deepEqual(h[id + "-dailyHtml-loss"], lost);
    for (const p of profiles) assert.deepEqual(h[id + "-first-" + p], h[id + "-matchedHtml-" + p]);
  }
  assert.deepEqual(h["A3-second-loss"], { eligible: [9], checked: [], shown: [] });
  assert.deepEqual(h["A2-second-loss"], { eligible: [7, 8], checked: [8], shown: [8] });
  assert.deepEqual(h["B3-second-loss"], { eligible: [7, 9], checked: [9], shown: [9] });
  for (const [id, step] of [
    ["A0", 3],
    ["B0", 5],
  ]) {
    assert.deepEqual(h[id + "-first-dual"].shown, [step]);
    assert.deepEqual(h[id + "-either-dual"].shown, []);
    assert.deepEqual(h[id + "-second-loss"].shown, [step + 1]);
  }
});

test("Measure the additional transmissions and rows beside each gain or miss", () => {
  const outcomes = {};
  for (const mode of modes) {
    const t = stores.map((store) => report.traffic[store][mode]);
    const { first, shown } = report.summary[mode + "-dual"];
    outcomes[mode] = [
      t[0].sent + t[1].sent,
      t[0].rows + t[1].rows,
      first,
      shown,
      report.summary[mode + "-loss"].shown,
    ];
  }
  // Messages, rows, dual first, dual eventual, dual after losing the first opportunity.
  assert.deepEqual(outcomes, {
    dailyHtml: [20, 98, 8, 8, 7],
    matchedHtml: [11, 17, 8, 8, 1],
    over: [20, 98, 4, 5, 5],
    unit: [9, 13, 5, 5, 0],
    total: [7, 11, 5, 6, 1],
    either: [9, 14, 5, 6, 1],
    first: [11, 17, 8, 8, 1],
    second: [18, 28, 8, 8, 7],
  });
});
