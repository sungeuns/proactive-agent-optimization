"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { choose } = require("../tools/lantern_refresh.cjs");
const offers = require("../tools/lantern.cjs");
const { sample, finish, demo } = require("../examples/lantern/refresh.cjs");

const pick = (v) => choose(v.grant, v.permission, v.first, v.now);
const ready = () => sample({ after: true });
function update(env, patch) {
  env.header = JSON.stringify({ ...JSON.parse(env.header), ...patch });
}

test("the offline exercise distinguishes a released hold and an unchanged quota", () => {
  assert.deepEqual(demo(), {
    initial: "verify",
    firstSecondsLeft: 9,
    released: "later",
    stillOne: "matched",
    onTime: { state: "matched", sku: "L-BULK006", total: 94200 },
    repeat: "hold",
  });
});

test("the same quote can still be correct after the reason to notify disappears", () => {
  for (const after of [true, false, null]) {
    const v = sample({ after });
    assert.equal(pick(v).state, "verify");
    const quote = offers.confirm(
      v.grant,
      v.first.response,
      v.receipt,
      v.last.response,
      v.now,
    );
    assert.equal(quote.total, 94200);
    assert.equal(finish(v).state, after === true ? "matched" : "later");
  }
});

test("only an explicit last-use signal plus early consent opens an early cart", () => {
  for (const before of [null, false]) {
    const v = sample({ before, after: true });
    assert.equal(pick(v).state, "later");
    assert.equal(finish(v).state, "hold");
  }
  const v = ready();
  v.permission.earlyGlobal = false;
  assert.equal(pick(v).state, "later");
  assert.equal(finish(v).state, "hold");
});

test("the host must take another reading at or after the requested time", () => {
  const v = ready();
  v.permission.at = v.now;
  assert.equal(pick(v).state, "hold");
  assert.equal(finish(v).state, "hold");
  const due = sample({ due: true, before: null, after: false });
  due.permission.earlyGlobal = false;
  // Scheduled checks require a fresh product and cart, not a scarcity claim.
  delete due.first.header;
  delete due.last.header;
  assert.equal(pick(due).state, "verify");
  assert.equal(finish(due).state, "matched");
  due.last.response.status = 404;
  assert.equal(finish(due).state, "hold");
});

test("earliest valid boundary limits an early display", () => {
  const v = ready();
  assert.equal(finish(v).until, v.receipt.checked + 5);
  v.permission.at = v.now + 3;
  assert.equal(finish(v).until, v.permission.at);
  update(v.last, { until: v.now + 2 });
  assert.equal(finish(v).until, v.now + 2);
  update(v.first, { until: v.now + 1 });
  assert.equal(finish(v).until, v.now + 1);
  v.now++;
  assert.equal(finish(v).state, "hold");
});

test("neither early observation can outlive its declared coupon expiry", () => {
  for (const key of ["first", "last"]) {
    const v = ready();
    const until = v[key].response.body.until;
    for (const expires of [null, until, until + 1]) {
      update(v[key], { expires });
      assert.equal(finish(v).state, "matched");
    }
    // Still in the future, but the metadata claims one extra second of use.
    update(v[key], { expires: until - 1 });
    if (key === "first") assert.equal(pick(v).state, "hold");
    assert.equal(finish(v).state, "hold");
  }
});

test("stale or nonmatching timing metadata is rejected on both reads", () => {
  const edits = [
    (e) => (e.header = "{"),
    (e) => (e.header = e.header.replace('{"label"', '{"last":false,"label"')),
    (e) => update(e, { label: "OTHER" }),
    (e) => update(e, { check: "f".repeat(32) }),
    (e) => update(e, { last: 1 }),
    (e) => update(e, { note: "unrequested" }),
    (e) => update(e, { until: e.response.body.until + 1 }),
    (e) =>
      update(e, {
        read: e.response.body.read - 1,
        until: e.response.body.until - 1,
      }),
    (e) => update(e, { expires: e.response.body.read }),
    (e) => e.response.body.until--,
    (e) => (e.response.body = null),
    (e) => (e.response.status = 404),
  ];
  for (const key of ["first", "last"]) {
    for (const edit of edits) {
      const v = ready();
      edit(v[key]);
      if (key === "first") assert.equal(pick(v).state, "hold");
      assert.equal(finish(v).state, "hold", key + " " + edit);
    }
  }
  const v = ready();
  v.last.header = v.first.header;
  assert.equal(finish(v).state, "hold");
});

test("withdrawal or previous delivery blocks both early and scheduled decisions", () => {
  for (const due of [false, true]) {
    for (const edit of [
      (v) => (v.grant.authorized = false),
      (v) => (v.permission.delivered = true),
      (v) => (v.permission.delivered = 0),
      (v) => (v.permission.watch = "f".repeat(32)),
      (v) => (v.permission.extra = true),
      (v) => (v.permission.start = v.now + 1),
      (v) => (v.permission.at = v.grant.end),
      (v) => (v.grant.end = v.now),
      (v) => (v.permission.earlyGlobal = "true"),
      (v) => (v.grant.end = v.permission.start + 86401),
    ]) {
      const v = sample({ due, after: true });
      assert.equal(pick(v).state, "verify");
      edit(v);
      assert.equal(pick(v).state, "hold");
      assert.equal(finish(v).state, "hold");
    }
  }
});

test("neither policy accepts a different product, amount, customer receipt or reused response", () => {
  for (const due of [false, true]) {
    for (const edit of [
      (v) => (v.last.response.body.rows[5][1] = "L-BULK999"),
      (v) => v.last.response.body.rows[5][3]++,
      (v) => v.last.response.body.amount--,
      (v) => (v.last.response.body.targets = []),
      (v) => (v.last = v.first),
      (v) => (v.receipt.cart.sku = "L-BULK999"),
      (v) => v.receipt.cart.total++,
      (v) => v.receipt.cart.discount--,
      (v) => (v.receipt.watch = "f".repeat(32)),
      (v) => (v.receipt.checked -= 6),
      (v) => (v.receipt.checked = v.now + 1),
    ]) {
      const v = sample({ due, after: true });
      assert.equal(finish(v).state, "matched");
      edit(v);
      assert.equal(finish(v).state, "hold", String(edit));
    }
  }
});
