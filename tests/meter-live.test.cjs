"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const code = require("../optional/meter_live.cjs"),
  report = require("../results/meter-live.json");
const modes = ["htmlPrice", "bounds", "fixed", "late", "htmlNow", "htmlSame", "first", "retry"],
  profiles = ["one", "all", "loss"],
  stores = ["A", "B"];
const items = (s) => Array.from({ length: 5 }, (_, i) => s + i);
const label = (sku, total) => sku + " " + total.toLocaleString("en-US");
const palette = [
  "",
  ...stores
    .flatMap(items)
    .flatMap((id) => [95000, 96000, 97000, 98000, 99000, 100000].map((n) => label(id, n))),
];
test("Two captures give the same results and each observation closes in 2400ms", () => {
  assert.deepEqual(code.report(), report);
  assert.notEqual(...report.pins);
  for (const r of [report, report.repeat]) {
    assert.equal(r.timings.length, 20);
    assert(r.timings.every((t) => t.slack > 0 && t.gap >= 500));
  }
});
// Use the preregistered fee schedule and guest receipts only. Deliberately
// avoid reading the publisher, WooCommerce helper or agent's internal state.
function verifySeries(d) {
  const cells = {},
    histories = {},
    summary = {};
  let available = 0;
  for (const store of stores) {
    const rows = d.scenes[store];
    const cost = (p, i) => {
      const threshold =
        store === "A" ? [100, 100, 100, 97, 97, 100, 96, 96, 95, 100][i] * 1000 : 100000;
      const fee = store === "B" ? [6, 6, 6, 4, 4, 6, 3, 3, 5, 6][i] * 1000 : 6000;
      return p + (p < threshold ? fee : 0);
    };
    cells[store] = [];
    const totals = {};
    for (const id of items(store)) {
      const list = (totals[id] = []);
      for (const [step, r] of rows.entries()) {
        assert.equal(step, r.step);
        const c = r.carts[id],
          price = step && step < 9 ? [97000, 96000, 95000, 97000, 98000][+id[1]] : 110000;
        if (id[1] === "3" && (store === "A" ? [4, 5] : [6]).includes(step)) {
          assert.equal(c.status, "unavailable");
          continue;
        }
        available++;
        assert.deepEqual(
          [
            c.status,
            c.sku,
            c.currency,
            c.count,
            c.tax,
            c.discount,
            c.coupon_applied,
            c.total - c.shipping,
            c.total,
          ],
          ["ready", id, "KRW", 1, 0, 0, false, price, cost(price, step)],
        );
        if (price < 110000) list.push({ step, price, total: c.total });
      }
    }
    for (const mode of modes)
      for (const profile of profiles)
        for (const id of items(store)) {
          const key = mode + "-" + profile;
          const tally = (summary[key] ??= {
            eligible: 0,
            available: 0,
            first: 0,
            shown: 0,
            checks: 0,
          });
          const list = totals[id],
            eligible = list.filter((x) => x.price <= 97000 && x.total <= 100000).map((x) => x.step);
          let seen;
          const checked = [];
          for (const x of list) {
            const { price: p, total: t, step: i } = x;
            if (p > 97000 || (profile === "loss" && i === eligible[0])) continue;
            const prior = list.filter((y) => y.step < i && y.price <= p && y.total <= t);
            if (
              ["first", "htmlSame", "retry"].includes(mode) &&
              prior.length >= (mode === "retry" ? 2 : 1)
            )
              continue;
            const predicted =
              mode === "fixed"
                ? cost(p, 0)
                : mode === "late"
                  ? cost(p, i - 1)
                  : ["htmlPrice", "bounds"].includes(mode)
                    ? p
                    : t;
            if (predicted > 100000) continue;
            checked.push(i);
            if (t <= 100000) seen = x;
            if (seen || profile === "one") break;
          }
          const shown = seen ? [seen.step] : [];
          histories[id + "-" + key] = { eligible, checked, shown };
          cells[store].push({ id, seen });
          tally.eligible += Number(eligible.length > 0);
          tally.available += Number(eligible.length > (profile === "loss" ? 1 : 0));
          tally.shown += shown.length;
          tally.first += Number(!!seen && seen.step === eligible[0]);
          tally.checks += checked.length;
        }
    for (const r of rows) {
      assert.deepEqual(
        r.decision,
        Object.entries(histories)
          .filter(([k]) => k[0] === store)
          .map(([k, h]) =>
            h.checked.includes(r.step)
              ? String(r.carts[k.slice(0, 2)].total - r.carts[k.slice(0, 2)].shipping)
              : null,
          ),
      );
    }
  }
  assert.equal(available, 97);
  assert.deepEqual(histories, report.histories);
  assert.deepEqual(summary, report.summary);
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

test("Guest receipts and ink identify the first reachable display in every one of 14,400 cells", () => {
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
        assert.equal(row.deadline - row.begin, 2400);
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
  assert.deepEqual([screens, cells, lit], [120, 14400, 512]);
});

test("Separate equal-information controls, missed opportunities and payload counts", () => {
  const grid = {};
  for (const m of modes) {
    const traffic = stores.map((s) => report.traffic[s][m]);
    const v = (p) => report.summary[m + "-" + p];
    grid[m] = [
      traffic[0].rows + traffic[1].rows,
      v("one").first,
      v("one").shown,
      v("all").checks,
      v("loss").shown,
    ];
  }
  assert.deepEqual(grid, {
    htmlPrice: [77, 0, 0, 38, 6],
    bounds: [77, 0, 0, 38, 6],
    fixed: [77, 0, 0, 0, 0],
    late: [77, 1, 7, 7, 6],
    htmlNow: [77, 8, 8, 8, 6],
    htmlSame: [25, 8, 8, 8, 2],
    first: [25, 8, 8, 8, 2],
    retry: [48, 8, 8, 8, 6],
  });
  for (const id of stores.flatMap(items))
    for (const p of profiles) {
      const h = (m) => report.histories[id + "-" + m + "-" + p];
      assert.deepEqual(h("first"), h("htmlSame"));
      assert.deepEqual(h("retry"), h("htmlNow"));
    }
});
test("Standalone fixture is an exact projection of the first cart and merchant capture", () => {
  const d = code.load(0);
  const small = require("../examples/meter/carts.json");
  for (const k of stores)
    assert.deepEqual(
      small[k],
      d.scenes[k].map(({ begin, deadline, now, step, cartMs, meter, carts }) => ({
        begin,
        deadline,
        now,
        step,
        cartMs,
        meter,
        carts,
      })),
    );
});
