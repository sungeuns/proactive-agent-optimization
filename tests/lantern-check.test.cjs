"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { begin } = require("../tools/lantern_check.cjs");
const { sample } = require("../examples/lantern/refresh.cjs");

const marker = "f".repeat(32);
const url =
  "https://offerwatch.invalid/wp-json/offerwatch-lantern/v1/current?offerwatch_check=" +
  marker;

function header(env, change) {
  env.header = JSON.stringify({ ...JSON.parse(env.header), ...change });
}

function observation(env, change) {
  Object.assign(env.response.body, change);
  header(env, change);
}

// The three readings are request start, response receipt and end of validation.
// Their two time sources can move independently, without a sleep or a live shop.
function setup(options = {}) {
  const row = sample({ after: true, ...options });
  const { grant, permission, now } = row;
  const approval = { watch: grant.watch, maxAgeMs: 250, approved: true };
  const fresh = structuredClone(row.last);
  fresh.response.url = url;
  fresh.response.check = marker;
  observation(fresh, { check: marker });
  const current = { grant, permission };
  const stamps = [0, 20, 27].map((ms) => ({
    wall: now * 1000 + ms,
    mono: 5000000 + ms * 1000,
  }));
  const clock = () => stamps.shift();
  const open = () => begin(row, approval, marker, clock);
  const run = () => open().finish(fresh, current);
  return { row, approval, fresh, current, stamps, clock, open, run };
}

test("one bounded read keeps the checked cart and exposes only the seller URL", () => {
  const { row, fresh, current, open } = setup();
  const pending = open();
  assert.ok(Object.isFrozen(pending));
  assert.deepEqual(Object.keys(pending).sort(), ["finish", "url"]);
  assert.equal(pending.url, url);
  assert.deepEqual(pending.finish(fresh, structuredClone(current)), {
    state: "matched",
    id: 25,
    sku: "L-BULK006",
    total: 94200,
    checked: row.receipt.checked,
    until: row.receipt.checked + 5,
    elapsedUs: 27000,
    submitBeforeMs: row.now * 1000 + 250,
    submitBeforeUs: 5250000,
  });
  assert.deepEqual(pending.finish(fresh, current), { state: "hold" });
});

test("only a separate, exact approval for this watch grants a new read", () => {
  const { row, approval, clock } = setup();
  for (const change of [
    { approved: false },
    { approved: 1 },
    { watch: marker },
    { personal: true },
    ...[undefined, null, "1", true, 0, -1, 1.5, NaN, Infinity, 1001].map(
      (maxAgeMs) => ({ maxAgeMs }),
    ),
  ])
    assert.equal(begin(row, { ...approval, ...change }, marker, clock), null);
  for (const absent of [undefined, null, {}, false])
    assert.equal(begin(row, absent, marker, clock), null);
  for (const maxAgeMs of [1, 1000]) {
    const v = setup();
    v.approval.maxAgeMs = maxAgeMs;
    assert.equal(v.open().url, url);
  }
});

test("the new marker cannot be a watch, either earlier public read or a malformed token", () => {
  const { row } = setup();
  for (const next of [
    row.grant.watch,
    row.first.response.check,
    row.last.response.check,
    "",
    marker.slice(1),
    marker.toUpperCase(),
    marker + "&item=25",
    undefined,
    1,
  ]) {
    const v = setup();
    assert.equal(begin(v.row, v.approval, next, v.clock), null);
  }
});

test("the previous decision must still permit this early display before I/O", () => {
  for (const options of [
    { due: true },
    { before: false },
    { after: false },
    { after: null },
  ])
    assert.equal(setup(options).open(), null);
  for (const edit of [
    (r) => (r.permission.earlyGlobal = false),
    (r) => (r.permission.delivered = true),
    (r) => (r.permission.at = r.now),
    (r) => (r.grant.authorized = false),
    (r) => (r.grant.budget = 94199),
    (r) => (r.grant.end = r.now),
    (r) => (r.grant.items[0].origin = "https://other.invalid"),
    (r) => (r.receipt.check = r.last.response.check),
    (r) => (r.receipt.watch = marker),
    (r) => r.receipt.cart.total++,
    (r) => (r.last = r.first),
    (r) => (r.last.header = r.first.header),
    (r) => header(r.first, { until: r.now }),
    (r) => header(r.last, { until: r.now }),
  ]) {
    const v = setup();
    edit(v.row);
    assert.equal(v.open(), null, String(edit));
  }
  const v = setup();
  v.stamps[0].wall = (v.row.receipt.checked + 5) * 1000;
  assert.equal(v.open(), null);
});

test("revocation, a previous delivery or a changed grant while waiting consumes the attempt", () => {
  for (const edit of [
    (x) => (x.grant.authorized = false),
    (x) => (x.permission.delivered = true),
    (x) => (x.permission.earlyGlobal = false),
    (x) => x.permission.at++,
    (x) => x.grant.budget++,
    (x) => x.grant.end++,
    (x) => (x.grant.customer = true),
    (x) => (x.grant.items[0].sku = "L-BULK012"),
    (x) => (x.grant.watch = x.permission.watch = "e".repeat(32)),
    (x) => delete x.permission,
    (x) => (x.other = true),
  ]) {
    const { fresh, current, open } = setup();
    const original = structuredClone(current);
    const pending = open();
    // The caller still owns the very same nested objects passed to begin().
    edit(current);
    assert.equal(pending.finish(fresh, current).state, "hold", String(edit));
    assert.equal(pending.finish(fresh, original).state, "hold");
  }
});

test("a malformed reply burns the only read even if the clock still permits another", () => {
  const { fresh, current, open, stamps } = setup();
  const pending = open();
  assert.equal(pending.finish(null, current).state, "hold");
  const left = stamps.length;
  assert.equal(pending.finish(fresh, current).state, "hold");
  assert.equal(stamps.length, left);
});

test("a released or undisclosed limit returns to schedule without an early quote", () => {
  for (const last of [false, null]) {
    const { open, fresh, current } = setup();
    header(fresh, { last });
    const pending = open();
    assert.deepEqual(pending.finish(fresh, current), {
      state: "later",
      elapsedUs: 27000,
    });
    header(fresh, { last: true });
    assert.equal(pending.finish(fresh, current).state, "hold");
  }
});

test("a fresh response must match this request, product, campaign and role", () => {
  for (const edit of [
    (e, r) => (e.response.url = r.last.response.url),
    (e) => (e.response.url = url.replace("offerwatch.", "other.")),
    (e, r) => (e.response.check = r.grant.watch),
    (e, r) => (e.response.body.check = r.first.response.check),
    (e, r) => (e.header = r.last.header),
    (e) => (e.header = e.header.replace('{"label"', '{"last":true,"label"')),
    (e) => header(e, { last: "true" }),
    (e) => header(e, { label: "OTHER" }),
    (e) => header(e, { expires: e.response.body.until - 1 }),
    (e) => (e.reason = "extra"),
    (e) => delete e.header,
    (e) => (e.response.status = 404),
    (e) => (e.response.body = null),
    (e) => (e.response.body.review = "customer"),
    (e) => (e.response.body.targets = [31]),
    (e) => e.response.body.rows[5][3]++,
    (e) => e.response.body.rows[5][4]++,
    (e) => e.response.body.amount--,
    (e, r) => observation(e, { read: r.now + 1 }),
    (e, r) => observation(e, { until: r.now }),
  ]) {
    const v = setup();
    edit(v.fresh, v.row);
    assert.equal(v.run().state, "hold", String(edit));
  }
});

test("a correctly marked, unexpired cached observation predating request start is too old", () => {
  const v = setup();
  for (const stamp of v.stamps) stamp.wall += 1000;
  assert.equal(v.run().state, "hold");
  const fresh = setup();
  for (const stamp of fresh.stamps) stamp.wall += 1000;
  observation(fresh.fresh, { read: fresh.row.now + 1 });
  assert.equal(fresh.run().state, "matched");
});

test("use the longer elapsed interval through validation with an exclusive limit", () => {
  for (const [ms, us, expected] of [
    [249, 249999, "matched"],
    [249, 250000, "hold"],
    [250, 249999, "hold"],
    [1001, 250001, "hold"],
    [245, 22000, "matched"],
  ]) {
    const v = setup();
    v.stamps[2].wall = v.stamps[0].wall + ms;
    v.stamps[2].mono = v.stamps[0].mono + us;
    const answer = v.run();
    assert.equal(answer.state, expected);
    assert.equal(answer.elapsedUs, Math.max(ms * 1000, us));
  }
  // A late reply cannot authorize anything, even a return to the schedule.
  const v = setup();
  header(v.fresh, { last: false });
  v.stamps[1].mono = v.stamps[2].mono = v.stamps[0].mono + 250000;
  assert.equal(v.run().state, "hold");
});

test("a bad clock at any step or either clock moving backwards closes the decision", () => {
  for (const change of [
    { wall: 1e12 - 1 },
    { wall: 1e13 },
    { wall: 1800000001000.5 },
    { mono: -1 },
    { mono: Number.MAX_SAFE_INTEGER + 1 },
    { mono: 0.5 },
    { mono: NaN },
  ]) {
    for (const index of [0, 1, 2]) {
      const v = setup();
      Object.assign(v.stamps[index], change);
      if (index === 0) assert.equal(v.open(), null);
      else assert.equal(v.run().state, "hold");
    }
  }
  for (const key of ["wall", "mono"]) {
    for (const index of [1, 2]) {
      const v = setup();
      v.stamps[index][key] = v.stamps[index - 1][key] - 1;
      assert.equal(v.run().state, "hold");
    }
  }
  const v = setup();
  for (const stamp of v.stamps) stamp.mono = Number.MAX_SAFE_INTEGER - 1000;
  assert.equal(v.run().state, "hold");
});

test("the earliest schedule, cart, old read or new read expiry caps submission", () => {
  for (const limit of [
    (v, until) => (v.row.permission.at = until),
    (v, until) => header(v.row.first, { until }),
    (v, until) => header(v.row.last, { until }),
    (v, until) => header(v.fresh, { until }),
    (v, until) => observation(v.row.first, { until }),
    (v, until) => observation(v.row.last, { until }),
    (v, until) => observation(v.fresh, { until }),
    null, // the original five-second cart deadline
  ]) {
    for (const delay of [99, 100]) {
      const v = setup();
      const until = limit ? v.row.now + 1 : v.row.receipt.checked + 5;
      if (limit) limit(v, until);
      else observation(v.fresh, { read: until - 1 });
      v.stamps[0].wall = until * 1000 - 100;
      v.stamps[1].wall = until * 1000 - 80;
      v.stamps[2].wall = until * 1000 - 100 + delay;
      v.stamps[2].mono = v.stamps[0].mono + delay * 1000;
      const result = v.run();
      if (delay === 100) assert.equal(result.state, "hold", String(limit));
      else {
        assert.equal(result.state, "matched", String(limit));
        assert.equal(result.until, until);
        assert.equal(result.submitBeforeMs, until * 1000);
        assert.equal(result.submitBeforeUs, 5100000);
      }
    }
  }
});

test("a stalled wall clock cannot extend the remaining ten milliseconds", () => {
  for (const limit of [
    (v, until) => (v.row.permission.at = until),
    (v, until) => header(v.row.last, { until }),
    (v, until) => header(v.fresh, { until }),
  ]) {
    for (const us of [9999, 10000, 20000]) {
      const v = setup();
      const until = v.row.now + 1;
      limit(v, until);
      v.approval.maxAgeMs = 500;
      for (const stamp of v.stamps) stamp.wall = until * 1000 - 10;
      v.stamps[1].mono = v.stamps[2].mono = v.stamps[0].mono + us;
      const result = v.run();
      if (us >= 10000) assert.equal(result.state, "hold", String(limit));
      else {
        assert.equal(result.state, "matched");
        assert.equal(result.submitBeforeUs, 5010000);
      }
    }
  }
});

test("an expired prior observation cannot be renewed by a newer response", () => {
  const v = setup();
  const until = v.row.now + 1;
  header(v.row.last, { until });
  observation(v.fresh, { read: until });
  v.stamps[0].wall = until * 1000 - 20;
  v.stamps[1].wall = until * 1000;
  v.stamps[2].wall = until * 1000 + 7;
  assert.equal(v.run().state, "hold");
});

test("only an observed quiet interval can retain a previously authorized decision", () => {
  const { quietOnly } = require("../tools/lantern_check.cjs");
  const quote = setup().run();
  assert.equal(quote.state, "matched");
  assert.equal(quietOnly(quote, []), quote);
  for (const signals of [
    null,
    undefined,
    false,
    0,
    "",
    {},
    ["meta"],
    ["update"],
    ["up", "down"],
    [null],
  ]) {
    assert.deepEqual(quietOnly(quote, signals), { state: "hold" });
  }
  for (const result of [{ state: "later" }, { state: "hold" }]) {
    assert.equal(quietOnly(result, []), result);
    assert.equal(quietOnly(result, ["up"]).state, "hold");
  }
});

test("the offline demo shows both a useful veto and a lost opportunity", () => {
  const { demo } = require("../examples/lantern/check.cjs");
  const rows = demo();
  assert.equal(rows.unchanged.withSignals, "matched");
  assert.equal(rows.releasedBefore.withSignals, "later");
  for (const key of ["releasedAfter", "harmlessSave"]) {
    assert.equal(rows[key].clock, "matched");
    assert.equal(rows[key].withSignals, "hold");
  }
  for (const key of ["deadline", "revoked"])
    assert.equal(rows[key].clock, "hold");
  for (const v of Object.values(rows)) assert.equal(v.replay, "hold");
});
