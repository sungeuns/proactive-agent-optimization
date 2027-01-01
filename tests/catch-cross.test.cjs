"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test");
const { publish, read, csv, html } = require("../tools/catch-cross.js");
const scope = "42:AU:UNIT";
test("Only the consumer knows the threshold, with a strict left boundary", () => {
  const a = publish(
    scope,
    [
      [0, 190],
      [20, 150],
      [50, 140],
      [200, 130],
    ],
    200,
  );
  assert.equal(a.high, 150);
  assert.equal(read(a, scope, 20, 130, 200), "review");
  assert.equal(read(a, scope, 20, 150, 200), "quiet");
  assert.equal(read(a, scope, 0, 129, 200), "quiet");
  assert.equal(read(a, scope, 0, 130, 201), "refresh");
  assert.equal(read(a, scope, 21, 130, 200), "history");
  assert.deepEqual(Object.keys(a).sort(), [
    "high",
    "minutes",
    "scope",
    "through",
    "total",
    "v",
  ]);
});
test("All 3^7 paths including negative prices, repeat saves and exact expiry", () => {
  let n = 0;
  for (let code = 0; code < 2187; code++) {
    const seq = [0, 20, 21, 40, 100, 201, 202].map((at, i) => [
      at,
      (Math.floor(code / 3 ** i) % 3) - 1,
    ]);
    for (const at of [200, 201, 202, 220, 381, 382]) {
      const path = seq.filter(([t]) => t <= at);
      const packet = JSON.parse(JSON.stringify(publish(scope, path, at)));
      for (const cap of [-2, -1, 0, 1, 2]) {
        let entered;
        for (let j = 1; j < path.length; j++) {
          const [t, p] = path[j];
          if (p > cap) entered = null;
          else if (path[j - 1][1] > cap) entered = t;
        }
        const correct = entered != null && at - entered < 180;
        assert.equal(
          read(packet, scope, 0, cap, at),
          correct ? "review" : "quiet",
        );
        n++;
      }
    }
  }
  assert.equal(n, 65610);
});
test("A recent maximum cannot answer an exact start time", () => {
  const a = publish(
    scope,
    [
      [0, 150],
      [110, 180],
      [115, 100],
    ],
    200,
  );
  const b = publish(
    scope,
    [
      [0, 150],
      [110, 180],
      [199, 100],
    ],
    200,
  );
  assert.deepEqual(a, b);
  for (const p of [a, b]) assert.equal(read(p, scope, 0, 110, 295), "refresh");
});
test("Validate inputs, clocks and scope before generating an HTML fragment", () => {
  const packet = publish(
    scope,
    [
      [0, 150],
      [200, 100],
    ],
    200,
  );
  const bad = [
    { v: 2 },
    { total: "100" },
    { high: 99 },
    { total: null },
    { high: Infinity },
    { scope: "<tag>" },
    { through: 201 },
    { minutes: 179 },
    { extra: 0 },
  ];
  for (const patch of bad)
    assert.throws(() => read({ ...packet, ...patch }, scope, 0, 120, 200));
  assert.throws(() => html({ ...packet, scope: 'A" >' }));
  assert.throws(() => publish(scope, [[21, 1]], 200));
  assert.throws(() =>
    publish(
      scope,
      [
        [0, 1],
        [201, 2],
      ],
      200,
    ),
  );
  assert.throws(() => read(packet, scope, 0, Number.NaN, 200));
  assert.throws(() => read(packet, scope, -1, 100, 200));
  for (const n of [0, -1, 1.5, 525601])
    assert.throws(() => publish(scope, [[0, 1]], 200, n));
});
test("CSV format has a registered value, strict time order and exact integers", () => {
  assert.deepEqual(csv("\uFEFFminute,total\r\n0,0\r\n3,-100\r\n", 3), [
    [0, 0],
    [3, -100],
  ]);
  for (const text of [
    "",
    "1,3",
    "0,4\n0,3",
    "0,5\n3,3\n1,1",
    "0,2\n4,3",
    "0,3.1",
    "0,3,0",
    "0,=1",
    "0,+1",
    "0,1e9",
    "0,9007199254740993",
    "0,3\n\n1,4",
    "0, 3",
    "0,05",
    "0,1\n\n",
  ]) {
    assert.throws(() => csv("minute,total\n" + text, 3));
  }
  assert.throws(() => csv("time,total\n0,15", 4));
  assert.throws(() => csv("0".repeat(1000001), 0));
});
