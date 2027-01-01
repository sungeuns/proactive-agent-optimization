"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const surface = require("../docs/catch-surface.js");

const watch = { series: "Coast", sku: "SKU0000", cap: 100000, stop: 130 };
function request(observed = 100) {
  const { series, sku, cap } = watch;
  const t = observed * 1000;
  const sale = t + 12000;
  return {
    series,
    sku,
    cap,
    observed,
    sale,
    firm: t + 5000,
    consent: true,
    ticket: {
      status: "review",
      sent: false,
      scheduled: false,
      may_display: false,
      total: 99000,
      over_at: observed - 1,
      observed,
    },
    quote: {
      sku,
      stock: true,
      quantity: 1,
      currency: "KRW",
      unit: 95000,
      fee: 4000,
      total: 99000,
      at: t + 10,
      end: t + 20,
      until: sale,
    },
  };
}
function setup() {
  const values = new Map();
  const store = {
    getItem: (k) => values.get(k) ?? null,
    setItem: (k, v) => values.set(k, v),
  };
  const frames = [],
    timers = [];
  const ui = {
    now: 100300,
    values,
    store,
    frames,
    timers,
    open(options = {}) {
      return surface.create({
        store,
        clock: () => ui.now,
        paint: (card) => frames.push(card),
        schedule: (fn, ms) => timers.push({ fn, ms }),
        ...options,
      });
    },
  };
  assert.equal(surface.bind(store, watch), "bound");
  return ui;
}

test("browser and CommonJS expose the same synthetic checkout gate", () => {
  const browser = {};
  vm.runInNewContext(
    readFileSync(join(__dirname, "../docs/catch-surface.js"), "utf8"),
    browser,
  );
  for (const api of [browser.OfferSurface, surface]) {
    const r = request();
    const evaluate = (changes = {}, now = 100300, w = watch) =>
      api.check({ ...r, ...changes }, w, now);
    assert.equal(evaluate(), "ready");
    assert.equal(evaluate({ ticket: null }), "empty");
    assert.equal(evaluate({ consent: false }), "withdrawn");
    assert.equal(evaluate({ series: "Other" }), "changed");
    assert.equal(evaluate({ sku: "Another" }), "changed");
    assert.equal(evaluate({ cap: 99999 }), "changed");
    assert.equal(evaluate({}, 130000), "expired");
    assert.equal(evaluate({}, 100370, { ...watch, stop: 104 }), "late");
    assert.equal(evaluate({}, 101369), "ready");
    assert.equal(evaluate({}, 101370), "late");
    assert.equal(evaluate({ firm: 106000 }, 101609), "ready");
    assert.equal(evaluate({ firm: 106000 }, 101610), "stale");
    for (const invalid of [
      { consent: 1 },
      { firm: true },
      { sale: 1.1 },
      { extra: 0 },
      { observed: 101 },
    ])
      assert.equal(evaluate(invalid), "invalid");
    for (const patch of [
      { status: "ready" },
      { scheduled: 0 },
      { sent: true },
      { may_display: true },
      { total: 100001 },
      { over_at: 100 },
      { extra: null },
      { observed: 90 },
    ])
      assert.equal(evaluate({ ticket: { ...r.ticket, ...patch } }), "invalid");
    for (const patch of [
      { currency: "USD" },
      { sku: "Other" },
      { quantity: true },
      { quantity: 2 },
      { unit: 0 },
      { fee: -1 },
      { fee: 6000, total: 101000 },
      { stock: 1 },
      { stock: false },
      { at: 99999 },
      { end: 100301 },
      { until: r.sale + 5 },
      { extra: 0 },
    ])
      assert.equal(evaluate({ quote: { ...r.quote, ...patch } }), "cart");
  }
});

test("a duplicate leaves the original absolute removal deadline intact", () => {
  const ui = setup(),
    h = ui.open();
  assert.equal(h.present(request()), "shown");
  assert.deepEqual(ui.frames, [{ sku: "SKU0000", total: 99000 }]);
  assert.equal(ui.timers[0].ms, 3500);
  ui.now += 400;
  assert.equal(h.present(request()), "duplicate");
  assert.equal(ui.timers.length, 1);
  ui.now = 103799;
  ui.timers[0].fn();
  assert.equal(ui.timers[1].ms, 1);
  ui.now++;
  ui.timers[1].fn();
  assert.deepEqual(ui.frames, [{ sku: "SKU0000", total: 99000 }, null]);
});

test("dismissal, restart and lost replies retain the consumption record", () => {
  const ui = setup(),
    h = ui.open();
  assert.equal(h.present(request()), "shown");
  assert.equal(h.dismiss(), "dismissed");
  assert.equal(h.present(request()), "duplicate");
  assert.equal(h.close(), "closed");
  assert.equal(h.present(request()), "closed");
  assert.equal(surface.bind(ui.store, watch), "hold");
  const reopened = ui.open();
  assert.equal(reopened.present(request()), "duplicate");
  ui.now = 101300;
  assert.equal(reopened.present(request(101)), "shown");
  assert.equal(reopened.present(request()), "duplicate");
  ui.now = 103800;
  ui.timers[0].fn();
  assert.equal(ui.frames.at(-1).total, 99000);
  ui.now = 104800;
  ui.timers[1].fn();
  assert.equal(ui.frames.at(-1), null);
  assert.equal(ui.frames.length, 4);
});

test("withdrawal scrubs the binding, survives reload and cancels a visible card", () => {
  for (const explicit of [true, false]) {
    const ui = setup(),
      h = ui.open();
    h.present(request());
    assert.equal(
      explicit ? h.withdraw() : h.present({ ...request(), consent: false }),
      "withdrawn",
    );
    assert.equal(ui.frames.at(-1), null);
    assert.doesNotMatch(
      [...ui.values.values()].join(""),
      /Coast|SKU0000|100000/,
    );
    assert.equal(ui.open().present(request()), "withdrawn");
    assert.equal(surface.bind(ui.store, watch), "hold");
  }
});

test("a failed paint or timer installation cannot issue a second card", () => {
  const fail = () => {
    throw Error("simulated failure");
  };
  for (const options of [{ paint: fail }, { schedule: fail }]) {
    const ui = setup();
    assert.equal(ui.open(options).present(request()), "hold");
    assert.equal(ui.open().present(request()), "duplicate");
    assert.ok(!ui.frames.some(Boolean));
  }
});

test("a missing or corrupt record, a failed commit or a clock rollback stops display", () => {
  for (const value of [
    null,
    "",
    "{}",
    "null",
    '{"watch":0}',
    "x".repeat(513),
  ]) {
    const ui = setup();
    if (value === null) ui.values.clear();
    else ui.values.set([...ui.values.keys()][0], value);
    assert.equal(ui.open().present(request()), "hold");
    assert.equal(ui.frames.length, 0);
  }
  for (const setItem of [
    () => {},
    () => {
      throw Error("storage unavailable");
    },
  ]) {
    const ui = setup();
    ui.store.setItem = setItem;
    assert.equal(ui.open().present(request()), "hold");
    assert.equal(ui.frames.length, 0);
  }
  const ui = setup();
  assert.equal(ui.open().present({ ...request(), ticket: null }), "empty");
  ui.now--;
  assert.equal(ui.open().present(request()), "hold");
});

test("a cart held before commit can retry, a later clock cannot bypass the deadline", () => {
  const ui = setup(),
    h = ui.open(),
    r = request();
  assert.equal(
    h.present({ ...r, quote: { ...r.quote, stock: false } }),
    "cart",
  );
  assert.equal(h.present(r), "shown");
  assert.equal(h.present({ ...r, quote: { ...r.quote, fee: 5000 } }), "cart");
  assert.equal(ui.frames.at(-1), null);
  const lag = setup();
  const times = [100300, 101370];
  assert.equal(
    lag.open({ clock: () => times.shift() }).present(request()),
    "late",
  );
  assert.equal(lag.frames.length, 0);
  lag.now = 101370;
  assert.equal(lag.open().present({ ...request(), firm: 106000 }), "duplicate");
});

test("a newer empty observation blocks a delayed earlier ticket", () => {
  const ui = setup();
  ui.now = 101300;
  assert.equal(ui.open().present({ ...request(101), ticket: null }), "empty");
  assert.equal(ui.open().present(request()), "duplicate");
  assert.equal(ui.frames.length, 0);
});
