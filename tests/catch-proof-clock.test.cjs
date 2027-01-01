"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { publish, read, modes } = require("../tools/catch-proof-clock.js");

test("same snapshots, opposite review decisions at the strict three-hour boundary", () => {
  const old = publish(
    [
      [540, 120000],
      [840, 99000],
    ],
    [540, 780, 1020],
  );
  const fresh = publish(
    [
      [540, 120000],
      [841, 99000],
    ],
    [540, 780, 1020],
  );
  assert.deepEqual(old.file, fresh.file);
  assert.equal(read("file", old.file, 100000, 180).recent, true);
  for (const key of modes.slice(1)) {
    assert.deepEqual(read(key, old[key], 100000, 180), {
      crossed: 840,
      recent: false,
    });
    assert.deepEqual(read(key, fresh[key], 100000, 180), {
      crossed: 841,
      recent: true,
    });
  }
});
test("the same current price and timestamp can conceal a prior spike", () => {
  const hidden = publish(
    [
      [540, 99000],
      [820, 120000],
      [930, 99000],
    ],
    [540, 780, 1020],
  );
  const flat = publish(
    [
      [540, 99000],
      [820, 95000],
      [930, 99000],
    ],
    [540, 780, 1020],
  );
  assert.deepEqual(hidden.changed, flat.changed);
  for (const mode of modes) {
    const recover = mode === "delta" || mode === "previous";
    assert.equal(read(mode, hidden[mode], 100000, 180).recent, recover);
    assert.equal(read(mode, flat[mode], 100000, 180).recent, false);
  }
});
test("the previous price is insufficient after two further decreases inside the limit", () => {
  const p = publish(
    [
      [540, 120000],
      [810, 99000],
      [900, 97000],
      [990, 95000],
    ],
    [540, 780, 1020],
  );
  assert.deepEqual(
    modes.map((mode) => read(mode, p[mode], 100000, 180).crossed),
    [1020, 990, 900, 810],
  );
  assert.equal(read("delta", p.delta, 96000, 180).crossed, 990);
});
test("a seller emits exactly the observations available so far, without a cap", () => {
  const p = publish(
    [
      [20, 100],
      [41, 120],
      [42, 90],
      [43, 95],
      [51, 97],
    ],
    [30, 40, 50],
  );
  assert.deepEqual(p, {
    file: [
      [30, 100],
      [40, 100],
      [50, 95],
    ],
    changed: [
      [30, 100, 20],
      [40, 100, 20],
      [50, 95, 43],
    ],
    previous: [
      [30, 100, 20],
      [40, 100, 20],
      [50, 95, 43, 90, 42],
    ],
    delta: [
      [30, [[100, 20]]],
      [40, []],
      [
        50,
        [
          [120, 41],
          [90, 42],
          [95, 43],
        ],
      ],
    ],
  });
});
test("whole delta transcript matches all original price runs and private limits after a restart", () => {
  let checks = 0;
  for (let n = 0; n < 3 ** 7; n++) {
    const series = Array.from(
      { length: 7 },
      (_, i) => 1 + (Math.floor(n / 3 ** i) % 3),
    );
    const changes = series
      .map((v, i) => [i, v])
      .filter(([i, v]) => v !== series[i - 1]);
    for (const step of [1, 2, 3, 6]) {
      const visits = series.map((_, i) => i).filter((i) => i % step === 0);
      const wire = JSON.parse(JSON.stringify(publish(changes, visits)));
      for (const cap of [1, 2, 3]) {
        const before = series.findLastIndex((v) => v > cap);
        const crossed = before === -1 || before === 6 ? null : before + 1;
        const expected = {
          crossed,
          recent: crossed !== null && 6 - crossed < 3,
        };
        assert.deepEqual(read("delta", wire.delta, cap, 3), expected);
        if (step === 1)
          for (const mode of modes.slice(0, 3))
            assert.deepEqual(read(mode, wire[mode], cap, 3), expected);
        checks++;
      }
    }
  }
  assert.equal(checks, 26244);
});
test("reject invalid clocks, duplicate prices, zero amounts and inconsistent overlap", () => {
  for (const rows of [
    [],
    [[0, 0]],
    [
      [1, 2],
      [0, 1],
    ],
    [
      [0, 3],
      [1, 3],
    ],
    [
      [0, 1],
      [2, 2],
      [2, 3],
    ],
    [[1, 2.5]],
  ])
    assert.throws(() => publish(rows, [0, 1, 2]));
  for (const times of [[0], [1, 1], [2, 3], [0, 1, -1]])
    assert.throws(() =>
      publish(
        [
          [0, 5],
          [2, 3],
        ],
        times,
      ),
    );
  assert.throws(() =>
    read(
      "changed",
      [
        [2, 1, 0],
        [3, 2, 0],
      ],
      2,
      3,
    ),
  );
  assert.throws(() =>
    read(
      "file",
      [
        [1, 1],
        [1, 2],
      ],
      2,
      3,
    ),
  );
  assert.throws(() =>
    read(
      "delta",
      [
        [1, [[3, 0]]],
        [2, [[1, 3]]],
      ],
      2,
      3,
    ),
  );
});
