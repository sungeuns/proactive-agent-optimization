"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { notices, simulate } = require("../tools/basis_demo.cjs");

test("One representative per revision, public statuses for both products, no buyer fields", () => {
  const docs = notices();
  assert.equal(docs.length, 3);
  const codes = [
    [3, 2],
    [1, 0],
    [2, 1],
  ];
  for (const [i, d] of docs.entries()) {
    assert.equal(d.merchantChecks, 1);
    const at = 100 * (i + 1);
    assert.deepEqual(JSON.parse(d.text), [
      "gauge-krw-1",
      ["demo", "winter", "west"],
      [9999, 10000, 10001],
      i + 1,
      at + 2,
      at + 100,
      [
        ["lead", codes[i][0]],
        ["watch", codes[i][1]],
      ],
    ]);
  }
  docs[0].text = "";
  assert.notEqual(notices()[0].text, "");
});

test("Without loss first opportunity wins; a lost low must not suppress the later eligible rise", () => {
  for (const policy of ["sent", "received"]) {
    const normal = simulate({ policy, loss: false, retry: true });
    assert.deepEqual(normal, {
      merchantChecks: 3,
      attempts: [
        { rev: 1, received: true },
        { rev: 2, received: true },
      ],
      suppressed: [3],
      checks: 1,
      confirmed: { rev: 2, total: 9999 },
    });
  }
  const lost = [
    { rev: 1, received: true },
    { rev: 2, received: false },
  ];
  assert.deepEqual(simulate({ policy: "sent" }), {
    merchantChecks: 3,
    attempts: lost,
    suppressed: [3],
    checks: 0,
    confirmed: null,
  });
  assert.deepEqual(simulate(), {
    merchantChecks: 3,
    attempts: [...lost, { rev: 3, received: true }],
    suppressed: [],
    checks: 1,
    confirmed: { rev: 3, total: 10000 },
  });
  for (const policy of ["sent", "received"]) {
    assert.deepEqual(simulate({ policy, retry: true }), {
      merchantChecks: 3,
      attempts: [...lost, { rev: 2, received: true }],
      suppressed: [3],
      checks: 1,
      confirmed: { rev: 2, total: 9999 },
    });
  }
});

test("Subscriber budget changes neither public attempts nor seller work; later total may exceed budget", () => {
  const all = simulate();
  for (const [budget, confirmed] of [
    [9998, null],
    [9999, null],
    [10000, { rev: 3, total: 10000 }],
    [10001, { rev: 1, total: 10001 }],
  ]) {
    const r = simulate({ budget });
    assert.deepEqual(r.attempts, all.attempts);
    assert.equal(r.merchantChecks, all.merchantChecks);
    assert.deepEqual(r.confirmed, confirmed);
    assert.equal(r.checks, Number(!!confirmed));
  }
  assert.deepEqual(simulate({ budget: 9999, retry: true }).confirmed, { rev: 2, total: 9999 });
  assert.throws(() => simulate({ policy: "bogus" }));
  assert.throws(() => simulate({ budget: -1 }));
});

test("Delivery is acknowledged independently of a private one-shot cart, including a failed check", () => {
  for (const patch of [
    { available: false },
    { item: "lead" },
    { checked: 100 },
    { rev: 2 },
    { scope: ["demo", "winter", "other"] },
    { total: 10001 },
    { total: 9999 },
  ]) {
    const calls = [];
    const result = simulate({
      cart: (query) => {
        calls.push(query);
        return {
          ...query,
          scope: ["demo", "winter", "west"],
          available: true,
          total: 10000,
          ...patch,
        };
      },
    });
    assert.deepEqual(calls, [{ rev: 3, item: "watch", checked: 304 }]);
    assert.equal(result.checks, 1);
    assert.equal(result.confirmed, null);
    assert.deepEqual(result.attempts, simulate().attempts);
  }
  const firstFailed = simulate({ retry: true, cart: () => null });
  assert.equal(firstFailed.checks, 1);
  assert.equal(firstFailed.confirmed, null);
  assert.deepEqual(firstFailed.suppressed, [3]);
});
