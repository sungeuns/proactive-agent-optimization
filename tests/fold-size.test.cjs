"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { check, totals } = require("../optional/fold_size.cjs");
const data = require("../results/measured/fold-size.json");
test("all 96 reports agree with the predeclared order, individual prices and save boundary", () => {
  check(data);
  for (const run of data.runs) {
    const sizes = [0, 1, 2, 3, 5, 10, 15, 25];
    const counts = (mode) =>
      sizes.map((k) => totals(run.find((x) => x.slow && x.mode === mode && x.size === k)).timely);
    assert.deepEqual(counts("all"), [8, 8, 16, 24, 25, 25, 25, 25]);
    assert.deepEqual(counts("drop"), [7, 7, 14, 21, 20, 15, 10, 0]);
    assert.deepEqual(
      counts("stop"),
      sizes.map(() => 0),
    );
    for (const x of run.filter((x) => x.mode === "stop")) {
      assert.equal(x.saves.length, 2);
      assert.equal(x.saves[1][1], x.size || 1);
      assert.equal(x.restoredDone, true);
    }
  }
});
test("exclude exactly 260ms left from the strict time margin", () => {
  assert.deepEqual(
    totals({
      received: [
        [939, ["x"]],
        [940, ["y"]],
      ],
      saves: [0, 1],
      calls: [0],
    }),
    { timely: 1, all: 2, missed: 23, saves: 2, calls: 1 },
  );
});
for (const [title, fn] of Object.entries({
  "late receipt": (r) => {
    r.received[0][0] = 1200;
  },
  "switched price": (r) => {
    r.received[0][1][0][1] = "92000";
  },
  "skipped save": (r) => {
    r.saves.shift();
  },
  "unauthorized cart": (r) => {
    r.checks[0].items[0] = "A0";
  },
  "second cart": (r) => {
    r.wire.push({ count: 1 });
  },
})) {
  test("reject " + title, () => {
    const copy = structuredClone(data);
    fn(copy.runs[0][0]);
    assert.throws(() => check(copy));
  });
}
