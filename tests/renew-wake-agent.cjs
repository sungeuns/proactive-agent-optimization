"use strict";
const assert = require("node:assert/strict");
const agent = require("../tools/offerwatch_renew_wake.js");
const test = require("../examples/renew-relay/wake.cjs");

for (const n of [1, 2, 3, 4, 5]) {
  const d = test(n);
  assert.deepEqual(d.checked, ["BAG", "BOX", "PEN"].slice(0, n));
  assert.deepEqual(d.held, []);
  assert.equal(d.preview.title, "배송 포함 단품 " + Math.min(n, 3) + "개");
  assert.equal(
    d.preview.body,
    ["BAG 98300원", "BOX 98500원", "PEN 99000원"].slice(0, n).join(" · "),
  );
  assert.equal(test(n, "late").preview, null);
  assert.deepEqual(test(n, "denied"), {
    preview: null,
    checked: [],
    held: [],
    sent: 0,
    orders: 0,
  });
  for (const name of ["changed", "mismatch"]) {
    const result = test(n, name);
    assert.deepEqual(result.held, ["BAG"]);
    assert(!result.preview?.body.includes("BAG"));
    assert(!result.orders && !result.sent);
  }
}
const fixed = [["BAG", 95, 500, 120, 115]];
const watches = new Map([["BAG", [100, 99]]]);
const choose = (rows = fixed) => agent.choose(rows, watches, 130, 3, true);
const [item] = choose();
assert.deepEqual(item, { name: "BAG", unit: 95, cap: 99, end: 500 });
assert.throws(() => choose([...fixed, ...fixed]));
assert.throws(() => agent.choose(fixed, watches, 130, 3, false));
assert.throws(() => agent.choose(fixed, watches, 130, 0, true));
for (const args of [
  [95, 500, 99, 101],
  [95, 500, 130, 90],
  [95, 500, 131, 120],
  [95, 120, 120, 120],
  [100, 500, 120, 150],
  [95, 500, 0, 0],
]) {
  assert.deepEqual(choose([["BAG", ...args]]), []);
}
const token = "f".repeat(24),
  request = agent.request(item, token, 130);
assert.deepEqual(request, ["q1", "BAG", "KR", "63122", 1, token, 500]);
const reply = ["q1", "BAG", "KRW", 95, 4, 99, true, 137, token];
const row = agent.verify(item, request, reply, 130, 150);
assert.deepEqual(row, ["BAG", 99, 500]);
assert.equal(agent.message([row], 500, true), null);
assert.throws(() => agent.message([row, row], 160, true));
assert.throws(() => agent.message([row], 160, false));
for (const [index, change] of [
  [0, "q2"],
  [1, "BOX"],
  [2, "USD"],
  [3, "95"],
  [4, true],
  [4, -1],
  [5, 88],
  [6, 1],
  [6, false],
  [7, 129],
  [7, 151],
  [8, "e".repeat(24)],
]) {
  const r = reply.slice();
  r[index] = change;
  assert.throws(() => agent.verify(item, request, r, 130, 150));
}
for (let j = 0; j < request.length; j++) {
  const r = request.slice();
  r[j] = null;
  assert.throws(() => agent.verify(item, r, reply, 130, 150));
}
assert.throws(() => agent.verify(item, request, reply, 130, 500));
assert.throws(() =>
  agent.verify(
    item,
    request,
    ["q1", "BAG", "KRW", 95, 5, 100, true, 137, token],
    130,
    150,
  ),
);
assert.throws(() =>
  agent.verify(
    item,
    request,
    ["q1", "BAG", "KRW", 94, 4, 98, true, 137, token],
    130,
    150,
  ),
);
console.log(
  "PASS checked single-item totals, consent, request binding, expiration, 25 private options",
);
