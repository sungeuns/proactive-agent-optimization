"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { cellBytes } = require("../optional/windowcap_check.cjs");
const { palette, label } = require("../optional/pricewindow_live.cjs");
const reports = {};
const manifests = new Set();
for (const [panel, name] of ["live", "shift"].entries()) {
  const code = require("../optional/meet_live.cjs");
  const report = (reports[name] = require("../results/meet-" + name + ".json"));
  test(name + " decisions, quote lifetimes, costs and repeat captures agree", () => {
    assert.deepEqual(code.report(panel), report);
    for (const pin of report.pins) {
      assert.ok(!manifests.has(pin));
      manifests.add(pin);
    }
    for (const r of [report, report.repeat]) {
      assert.equal(r.timings.length, 24);
      assert.ok(r.timings.every((t) => t.gap >= 500 && t.remaining > 0));
      assert.ok(r.diagnostics.largest <= 20);
    }
    for (const schedule of Object.values(report.schedules))
      for (const [mode, log] of Object.entries(schedule)) {
        assert.ok(log.sent.length <= 10 && new Set(log.used).size === log.used.length);
        if (!mode.startsWith("daily")) assert.ok(log.reads.length <= 2);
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
      for (const d of [code.load(panel, 0), code.load(panel, 1)]) {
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
test("Two independently budgeted reads with and without the shipping schedule", () => {
  for (const [name, base, sale, both, first, upper] of [
    ["live", 5, 3, 8, 7, 8],
    ["shift", 2, 4, 4, 2, 5],
  ]) {
    const r = reports[name],
      s = r.summary;
    assert.equal(s.staleDelay.shown, base);
    assert.equal(s.saleDelay.shown, sale);
    assert.equal(s.bothDelay.shown, both);
    assert.equal(s.bothDelay.first, first);
    assert.deepEqual(s.onlyDelay, s.bothDelay);
    assert.equal(s.staleDelay.checks, s.bothDelay.checks);
    assert.equal(s.bothNow.shown, s.bothNow.eligible);
    assert.equal(s.bothLoss.shown, s.bothNow.eligible);
    assert.equal(r.best.A.hit.best + r.best.B.hit.best, upper);
    for (const times of Object.values(r.schedules)) {
      for (const k of ["staleDelay", "saleDelay", "bothDelay", "onlyDelay"])
        assert.equal(times[k].reads.length, 2);
      assert.deepEqual(times.bothDelay.sent, times.staleDelay.sent);
      assert.deepEqual(times.bothDelay.reads, times.onlyNow.reads);
      assert.equal(times.onlyNow.sent.length, 0);
      assert.equal(times.bothDelay.bytes, times.staleDelay.bytes);
      assert.equal(times.bothDelay.readBytes, times.staleDelay.readBytes);
      assert.ok(times.bothDelay.calendar > times.saleDelay.calendar);
    }
  }
});
test("A sleeping device cannot use a later appointment as retrospective credit", () => {
  const totals = [];
  for (const r of Object.values(reports)) {
    const states = [];
    for (const sleep of [0, 1, 2, 3]) {
      let timely = 0,
        first = 0;
      for (const store of ["A", "B"]) {
        const reads = r.schedules[store].onlyNow.reads.filter((t, i) => !(sleep & (1 << i)));
        for (let i = 0; i < 5; i++) {
          const valid = r.histories[store + i + "-dailyNow"].eligible;
          first += Number(reads.includes(valid[0]));
          timely += Number(valid.some((t) => reads.includes(t)));
        }
      }
      states.push([first, timely]);
    }
    totals.push(states);
  }
  assert.deepEqual(totals, [
    [
      [7, 8],
      [2, 4],
      [5, 6],
      [0, 0],
    ],
    [
      [2, 4],
      [1, 2],
      [1, 2],
      [0, 0],
    ],
  ]);
});
