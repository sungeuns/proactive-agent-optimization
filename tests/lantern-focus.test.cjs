"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { sample, finish } = require("../examples/lantern/refresh.cjs");
const { focused } = require("../tools/lantern_focus.cjs");
function setup() {
  const x = sample({ after: true });
  const scope = {
    id: 25,
    label: x.grant.label,
    watch: x.grant.watch,
    independent: true,
  };
  const row = x.last.response.body.rows[4];
  row[3] += 10000;
  row[4] = 0;
  return { x, scope, result: () => focused(x, scope, x.now) };
}
test("an unrelated price and fee change no longer suppress the matching item", () => {
  const { x, result } = setup();
  assert.equal(finish(x).state, "hold");
  assert.equal(result().total, 94200);
  assert.equal(result().id, 25);
});
test("a scoped check requires the exact independent watch and a single target", () => {
  for (const patch of [
    { id: 24 },
    { independent: false },
    { independent: 1 },
    { watch: "d".repeat(32) },
    { label: "OTHER" },
    { extra: true },
  ]) {
    const { x, scope } = setup();
    assert.equal(focused(x, { ...scope, ...patch }, x.now).state, "hold");
  }
  for (const edit of [
    (x) => x.grant.items.push(x.grant.items[0]),
    (x) => (x.grant.customer = true),
    (x) => x.first.response.body.targets.push(24),
    (x) => (x.last.response.body.targets = []),
    (x) => (x.permission.delivered = true),
    (x) => (x.grant.authorized = false),
    (x) => (x.permission.earlyGlobal = false),
  ]) {
    const { x, result } = setup();
    edit(x);
    assert.equal(result().state, "hold");
  }
});
test("the whole listing still has to be well-formed and have the same identities", () => {
  for (const edit of [
    (b) => b.rows.pop(),
    (b) => b.rows.reverse(),
    (b) => (b.rows[4][0] = 26),
    (b) => (b.rows[4][1] = "NEW"),
    (b) => (b.rows[4][2] = "/changed/"),
    (b) => (b.rows[4][3] = null),
    (b) => (b.rows[4][4] = -1),
    (b) => b.rows[4].push(0),
    (b) => b.targets.push(9999),
    (b) => (b.review = "customer"),
  ]) {
    for (const k of ["first", "last"]) {
      const { x, result } = setup();
      edit(x[k].response.body);
      assert.equal(result().state, "hold", String(edit));
    }
  }
});
test("the watched price, delivery, validity, receipt and quota still bind", () => {
  for (const edit of [
    (x) => x.last.response.body.rows[5][3]++,
    (x) => x.last.response.body.rows[5][4]++,
    (x) => (x.last.response.body.until = x.now),
    (x) => (x.last.response.status = 404),
    (x) => x.receipt.cart.total--,
    (x) => (x.last.header = x.first.header),
  ]) {
    const { x, result } = setup();
    edit(x);
    assert.equal(result().state, "hold");
  }
  const { x, result } = setup();
  x.last.header = JSON.stringify({ ...JSON.parse(x.last.header), last: false });
  assert.equal(result().state, "later");
});
