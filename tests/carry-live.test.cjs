"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const { palette, label } = require("../optional/pricewindow_live.cjs");
const reports = {};
const manifests = new Set();
for (const name of ["live", "extra", "fees"]) {
  const code = require("../optional/carry_" + name + ".cjs");
  const report = (reports[name] = require("../results/carry-" + name + ".json"));
  test(name + " decisions, quote lifetimes, costs and repeat captures agree", () => {
    assert.deepEqual(code.report(), report);
    for (const pin of report.pins) {
      assert.ok(!manifests.has(pin));
      manifests.add(pin);
    }
    for (const r of [report, report.repeat]) {
      assert.equal(r.timings.length, 24);
      assert.ok(r.timings.every((t) => t.gap >= 500 && t.remaining > 0));
      assert.ok(r.diagnostics.largest <= 20);
      for (const schedule of Object.values(r.schedules))
        for (const [mode, log] of Object.entries(schedule)) {
          assert.ok(log.sent.length <= 10 && new Set(log.used).size === log.used.length);
          if (!mode.startsWith("daily") && !mode.startsWith("pingAll"))
            assert.ok(log.reads.length <= 2);
        }
    }
  });
  test(
    name +
      " independent dark-ink decoding of all 17,280 cells matches the item, price and clearing time",
    () => {
      const shape = (rgb) => {
        const ink = Buffer.alloc(rgb.length / 3);
        for (let i = 0, j = 0; i < rgb.length; i += 3, j++)
          ink[j] = Number(rgb[i] + rgb[i + 1] + rgb[i + 2] < 384);
        return ink.toString("base64");
      };
      const rules = Object.keys(report.summary);
      let total = 0;
      for (const d of [code.load(0), code.load(1)]) {
        const chart = cellBytes(d.screen.calibration).slice(0, palette.length).map(shape);
        assert.equal(new Set(chart).size, palette.length);
        for (const [scene, rows] of Object.entries(d.scenes))
          for (const row of rows) {
            for (const [name, frame] of Object.entries(row.screen)) {
              for (const [i, rgb] of cellBytes(frame.image).entries()) {
                const index = chart.indexOf(shape(rgb)),
                  id = scene + (i % 5),
                  key = rules[Math.floor(i / 5)];
                assert.ok(index >= 0);
                const shown =
                  name !== "cleared" && report.histories[id + "-" + key].seen.includes(row.step);
                assert.equal(palette[index], shown ? label(id, row.carts[id].total) : "");
                total++;
              }
            }
          }
      }
      assert.equal(total, 17280);
    },
  );
}
test("Matched information, delivery loss, separate query cost and delayed recovery", () => {
  const { summary: s, histories: h } = reports.live;
  for (const x of ["Now", "Loss", "Delay"]) {
    for (const method of ["daily", "group"]) {
      assert.deepEqual(s[method + "Html" + x], s[method + "Json" + x]);
      for (const scene of ["A", "B"])
        for (let i = 0; i < 5; i++) {
          const id = scene + i + "-" + method;
          assert.deepEqual(h[id + "Html" + x], h[id + "Json" + x]);
        }
    }
  }
  assert.equal(s.ping2Now.shown, 4);
  assert.equal(s.pingAllNow.shown, 9);
  assert.equal(s.dropsNow.shown, 8);
  assert.equal(s.groupJsonNow.first, 9);
  assert.equal(s.groupJsonLoss.shown, 9);
  assert.equal(s.groupJsonDelay.shown, 8);
  assert.deepEqual(h["B1-dropsNow"].seen, []);
  assert.deepEqual(h["B1-groupJsonNow"].seen, [3]);
});
test("Changing the common shipping terms triggers a fresh observation of held prices", () => {
  const { summary: s, histories: h, comparison } = reports.fees;
  for (const k of ["dailyJsonNow", "belowNow", "belowDelay", "belowLoss"])
    assert.deepEqual(s[k], reports.extra.summary[k]);
  assert.equal(s.belowNow.shown, 8);
  assert.equal(s.feesBelowNow.shown, 9);
  assert.deepEqual(s.feesBelowNow, s.feesGroupNow);
  assert.equal(s.feesBelowNow.first, 9);
  assert.equal(s.feesBelowDelay.shown, 5);
  assert.equal(s.feesBelowLoss.shown, 9);
  assert.deepEqual(h["B1-belowNow"].seen, []);
  assert.deepEqual(h["B1-feesBelowNow"].seen, [5]);
  assert.equal(comparison.common.choices, 210);
  assert.deepEqual(comparison.common.first.bestSlots, [3, 5, 8, 9]);
  assert.equal(comparison.common.first.best, 9);
});

function windows(report) {
  return Object.fromEntries(
    Object.entries(report.histories)
      .filter(([k]) => k.endsWith("-dailyJsonNow"))
      .map(([k, v]) => [k.slice(0, 2), v.eligible]),
  );
}
test("Transfer every first-opportunity maximizing common schedule to the other campaign", () => {
  const choices = [];
  for (let mask = 0; mask < 1024; mask++) {
    const times = Array.from({ length: 10 }, (_, i) => i + 1).filter((t) => mask & (1 << (t - 1)));
    if (times.length === 4) choices.push(times);
  }
  assert.equal(choices.length, 210);
  function transfer(train, target) {
    const first = (table, slots) => Object.values(table).filter((x) => slots.includes(x[0])).length;
    const best = Math.max(...choices.map((s) => first(train, s)));
    return choices
      .filter((s) => first(train, s) === best)
      .map((s) => first(target, s))
      .sort((a, b) => a - b);
  }
  const a = windows(reports.live),
    b = windows(reports.fees);
  assert.deepEqual(transfer(b, a), [4]);
  assert.deepEqual(transfer(a, b), [4, 4, 4, 6, 6, 6, 6, 6, 6, 8]);
});

// Replay all loss patterns per store. Delivery is otherwise immediate. The
// two stores use independent subscriptions and never share budgets or tasks.
test("Every subset of issued packets matches the observed cart opportunities", () => {
  const A = require("../tools/aisle.js"),
    C = require("../tools/carry.js"),
    { subscribe } = require("../tools/carry_agent.cjs"),
    { scope, settle } = require("../optional/since_live.cjs");
  const output = [];
  for (const [panel, mode, kind, echo] of [
    ["live", "groupJson", "group", false],
    ["live", "repeat", "group", true],
    ["fees", "feesBelow", "below", false],
    ["fees", "feesEcho", "below", true],
  ]) {
    const source = require("../optional/carry_" + panel + ".cjs").load(0);
    const truth = windows(reports[panel]);
    let mean = 0,
      first = 0,
      all = 1,
      packets = 0;
    for (const [store, series] of Object.entries(source.scenes)) {
      const files = [],
        deliver = [];
      for (const r of series.slice(0, 11)) {
        const { step, observedAt, deadline: validUntil } = r;
        files.push(
          A.create({
            scope,
            step,
            observedAt,
            validUntil,
            parts: 1,
            prices: r.rows.filter((x) => x.stock).map((x) => [x.id, x.price]),
            approved: true,
          }),
        );
        if (!step) continue;
        const { packets } = C.issue(files, {
          approved: true,
          kind,
          repeat: echo,
          termsChanged: panel === "fees" && r.terms.fee !== series[step - 1].terms.fee,
        });
        if (packets.length) deliver.push({ r, text: packets[0].text });
      }
      assert.deepEqual(
        deliver.map((d) => d.r.step),
        reports[panel].schedules[store][mode + "Now"].sent,
      );
      packets += deliver.length;
      const grant = {
        scope,
        parts: 1,
        index: 0,
        approved: true,
        registeredStep: 0,
        registeredAt: series[0].observedAt,
        until: series[0].observedAt + 60000,
        localId: mode,
        reserve: 1000,
        maxAge: 3000,
        maxMessages: 10,
        maxReads: 0,
        items: series[0].rows.map(({ id, price }) => ({
          item: id,
          price,
          ceiling: "100000",
          approved: true,
        })),
      };
      let sum = 0,
        complete = 0;
      for (let mask = 0; mask < 1 << deliver.length; mask++) {
        let agent = subscribe(grant),
          weight = 1;
        const got = new Map(),
          received = [];
        for (const [i, { r, text }] of deliver.entries()) {
          if (!(mask & (1 << i))) {
            weight *= 0.2;
            continue;
          }
          weight *= 0.8;
          received.push(r.step);
          const { tasks = [] } = agent.receive(text, r.now);
          for (const task of tasks) {
            const entry = { task, item: task.item, watch: agent };
            const [value] = settle(
              { entries: [entry], step: r.step },
              { rows: r.carts, at: r.cartMs },
            );
            if (value) {
              assert.ok(!got.has(task.item));
              got.set(task.item, r.step);
            }
          }
          agent = subscribe(grant, JSON.parse(JSON.stringify(agent.checkpoint())));
        }
        let perfect = true;
        for (const { item } of grant.items) {
          const days = truth[item];
          assert.equal(
            got.get(item),
            days.find((t) => received.includes(t)),
          );
          if (days.length && !got.has(item)) perfect = false;
          if (days.length && days[0] === got.get(item)) first += weight;
        }
        if (perfect) complete += weight;
        mean += weight * got.size;
        sum += weight;
      }
      assert.ok(Math.abs(sum - 1) < 1e-10);
      all *= complete;
    }
    output.push([packets, ...[first, mean, all].map((x) => +x.toFixed(4))]);
  }
  assert.deepEqual(output, [
    [8, 7.2, 8.16, 0.4751],
    [13, 7.2, 8.8128, 0.8427],
    [8, 7.2, 8.032, 0.3932],
    [13, 7.2, 8.4557, 0.5662],
  ]);
});
test("One price below a public baseline can still be above a private cap", () => {
  assert.equal(reports.extra.summary.onceNow.shown, 4);
  assert.deepEqual(reports.extra.histories["A0-onceNow"].seen, []);
  assert.deepEqual(reports.extra.histories["A0-belowNow"].seen, [3]);
});
