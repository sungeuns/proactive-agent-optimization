"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const { enroll, publish, restore, local } = require("../tools/catch-share.js");

const scope = "storeA:KR-11:1:KRW";
const formats = ["board", "patch", "journal"];
const ceiling = 1e12;
const wire = (value) => JSON.parse(JSON.stringify(value));
const verify = (base, packet, now) =>
  restore(wire(base), wire(packet), scope, now);
const returnMinute = 360;

test("one public reply is independent of local limits, withdrawal and watch order", () => {
  const items = [
    ["A", 99000],
    ["B", 75000],
    ["C", 4000],
  ];
  const base = enroll(scope, 0, items);
  items[0][1] = 0;
  assert.equal(base[3][0][1], 99000);
  const changes = [
    [181, 0, 102000],
    [181, 2, 0],
    [190, 0, 99000],
    [200, 1, 50000],
  ];
  for (const format of formats) {
    const rows = wire(changes);
    const packet = publish(base, returnMinute, rows, format);
    const saved = JSON.stringify(packet);
    rows[0][2] = 0;
    assert.equal(JSON.stringify(packet), saved);
    const choices = [
      ["C", 0, 180, true],
      ["B", 62000, 0, false],
      ["A", 100000, 0, true],
    ];
    const review = (watches) =>
      local(wire(base), packet, scope, returnMinute, watches);
    assert.deepEqual(review(choices), [
      { id: "C", action: "review", total: 0 },
      { id: "A", action: "review", total: 99000 },
    ]);
    choices[0][2] = 181;
    choices[1][3] = true;
    choices[2][1] = 102000;
    assert.deepEqual(review(choices), [
      { id: "C", action: "history" },
      { id: "B", action: "review", total: 50000 },
    ]);
    assert.deepEqual(review([["A", 99000, 180, true]]), [
      { id: "A", action: "review", total: 99000 },
    ]);
    assert.deepEqual(review([["A", 98999, 0, true]]), []);
    assert.deepEqual(review([["A", 99000, returnMinute, true]]), [
      { id: "A", action: "history" },
    ]);
    assert.deepEqual(review([["A", 99000, returnMinute, false]]), []);
    assert.deepEqual(review([]), []);
    assert.equal(JSON.stringify(packet), saved);
    const pairs = restore(base, packet, scope, returnMinute);
    pairs[0][0] = 7;
    assert.deepEqual(verify(base, packet, returnMinute), [
      [99000, 102000],
      [50000, 75000],
      [0, 4000],
    ]);
  }
});

test("compact form covers unchanged total with a hidden peak, expired peaks, and a single change", () => {
  const base = enroll(scope, 0, [
    ["A", 12],
    ["B", 10],
    ["C", 1],
    ["D", 1],
    ["E", 2],
  ]);
  const edits = [
    [1, 0, 30],
    [180, 0, 12],
    [181, 1, 25],
    [181, 2, 9],
    [181, 4, 1],
    [360, 1, 10],
  ];
  const packet = publish(base, returnMinute, edits);
  assert.equal(packet[3], "patch");
  assert.deepEqual(packet[4], [
    [1, 10, 25],
    [2, 9],
    [4, 1, 2],
  ]);
  for (const format of formats) {
    const pairs = (t) => verify(base, publish(base, t, edits, format), t);
    assert.deepEqual(pairs(360), [
      [12, 12],
      [10, 25],
      [9, 9],
      [1, 1],
      [1, 2],
    ]);
    assert.deepEqual(pairs(361), [
      [12, 12],
      [10, 25],
      [9, 9],
      [1, 1],
      [1, 1],
    ]);
    assert.deepEqual(pairs(539), [
      [12, 12],
      [10, 25],
      [9, 9],
      [1, 1],
      [1, 1],
    ]);
    assert.deepEqual(pairs(540), [
      [12, 12],
      [10, 10],
      [9, 9],
      [1, 1],
      [1, 1],
    ]);
  }
  assert.deepEqual(publish(base, 540, edits)[4], [
    [2, 9],
    [4, 1],
  ]);
  assert.deepEqual(publish(base, 180, [])[4], []);
});

test("all seven-price paths match independent forward crossings and minute prices", () => {
  // Include the left boundary and a change in the very last minute. Group
  // 243 independent items on a board instead of assuming one product per reply.
  const at = [100, 121, 279, 280, 281, 421, 460],
    now = 460;
  const caps = [0, 1, 2, 3, 4];
  let paths = 0;
  for (let group = 0; group < 9; group++) {
    const items = [],
      edits = [],
      expected = [];
    const chosen = caps.map(() => []);
    for (let j = 0; j < 243; j++) {
      const id = "sku" + String(j).padStart(3, "0"),
        n = group * 243 + j;
      const seq = at.map((_, i) => [0, 2, 4][Math.floor(n / 3 ** i) % 3]);
      const prices = [];
      items.push([id, seq[0]]);
      let k = 0;
      for (let minute = 100; minute <= now; minute++) {
        if (at[k + 1] === minute) {
          k++;
          if (seq[k] !== seq[k - 1]) edits.push([minute, j, seq[k]]);
        }
        prices.push(seq[k]);
      }
      const total = prices.at(-1);
      expected.push([total, Math.max(...prices.slice(-181))]);
      for (const cap of caps) {
        let activeSince = null;
        for (let i = 1; i < prices.length; i++) {
          if (prices[i] > cap) activeSince = null;
          else if (prices[i - 1] > cap) activeSince = 100 + i;
        }
        if (activeSince !== null && now - activeSince < 180)
          chosen[cap].push({ id, action: "review", total });
      }
      paths++;
    }
    edits.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const base = enroll(scope, 100, items);
    for (const format of formats) {
      const packet = wire(publish(base, now, edits, format));
      assert.deepEqual(verify(base, packet, now), expected);
      for (const cap of caps) {
        const watches = items.map(([id]) => [id, cap, 100, true]);
        assert.deepEqual(local(base, packet, scope, now, watches), chosen[cap]);
      }
    }
  }
  assert.equal(paths, 2187);
});

test("a genuine second crossing and no second crossing can have identical current and 3-hour high", () => {
  const start = 177240,
    now = 178740;
  const base = enroll(scope, start, [["61477083", 1599]]);
  const before = [[178575, 0, 1559]];
  const repeated = [...before, [178690, 0, 1599], [178710, 0, 1559]];
  for (const format of ["patch", "board"]) {
    const a = publish(base, now, before, format);
    const b = publish(base, now, repeated, format);
    assert.deepEqual(a, b);
    assert.deepEqual(
      local(base, b, scope, now, [["61477083", 1579, start, true]]),
      [{ id: "61477083", action: "review", total: 1559 }],
    );
  }
  assert.notDeepEqual(
    publish(base, now, before, "journal"),
    publish(base, now, repeated, "journal"),
  );
});

test("input board checks sorted unique product keys and nonnegative integer totals", () => {
  const minimal = [["A", 0]];
  for (const k of ["", "x".repeat(97), "shop/sku", "<sku>", "A\n", null, 1])
    assert.throws(() => enroll(k, 0, minimal));
  for (const n of [-1, 0.5, Infinity, NaN, ceiling + 1, "1", true, null]) {
    assert.throws(() => enroll(scope, n, minimal));
    assert.throws(() => enroll(scope, 0, [["A", n]]));
  }
  for (const items of [
    null,
    [],
    [null],
    [["A"]],
    [["A", 1, 2]],
    [["", 2]],
    [
      ["A", 1],
      ["A", 2],
    ],
    [
      ["B", 1],
      ["A", 2],
    ],
    new Array(20001),
  ])
    assert.throws(() => enroll(scope, 0, items));
  const id = "x".repeat(96);
  const base = enroll(scope, ceiling - 180, [[id, ceiling]]);
  const p = publish(base, ceiling, [[ceiling, 0, 0]]);
  assert.deepEqual(verify(base, p, ceiling), [[0, ceiling]]);
  assert.throws(() => publish(base, ceiling + 1, []));
});

test("all encoders and the journal decoder reject bad times, repeated amounts and ambiguous edits", () => {
  const base = enroll(scope, 10, [
    ["A", 100],
    ["B", 200],
  ]);
  const j = publish(base, 190, [], "journal");
  for (const commands of [
    null,
    {},
    [null],
    [[20, 0]],
    [[20, 0, 1, 4]],
    [[10, 0, 2]],
    [[191, 0, 90]],
    [[11, 0, 100]],
    [
      [11, 0, 0],
      [12, 0, 0],
    ],
    [
      [12, 0, 1],
      [11, 1, 2],
    ],
    [
      [20, 0, 2],
      [20, 0, 3],
    ],
    [
      [20, 1, 2],
      [20, 0, 3],
    ],
    [[20, 0, -1]],
    [[20, 0, 2.5]],
    [[20, 1, ceiling + 1]],
    [[20, 2, 0]],
    [[20, -1, 0]],
    [[20, 0.5, 0]],
    new Array(500001),
  ]) {
    for (const f of formats)
      assert.throws(() => publish(base, 190, commands, f));
    assert.throws(() =>
      restore(base, [...j.slice(0, 4), commands], scope, 190),
    );
  }
  assert.throws(() => publish(base, 189, []));
  assert.throws(() => publish(base, 190, [], "unknown"));
  assert.throws(() => publish(["wrong", ...base.slice(1)], 190, []));
});

test("binding to the enrolled board, exact clock and offer scope is mandatory", () => {
  const base = enroll(scope, 1, [
    ["A", 100],
    ["B", 200],
  ]);
  for (const f of formats) {
    const p = publish(base, 200, [[25, 1, 180]], f);
    for (const stale of [199, 201, "200"])
      assert.throws(() => restore(base, p, scope, stale));
    assert.throws(() => restore(base, p, "other", 200));
    for (const changed of [
      enroll(scope, 1, [
        ["A", 100],
        ["B", 201],
      ]),
      enroll(scope, 2, base[3]),
      enroll(scope, 1, [
        ["A", 100],
        ["C", 200],
      ]),
      enroll("elsewhere", 1, base[3]),
    ])
      assert.throws(() => restore(changed, p, changed[1], 200));
    for (const [i, v] of [
      [0, "v"],
      [1, "bad"],
      [2, 199],
      [3, "x"],
      [4, {}],
    ]) {
      const q = wire(p);
      q[i] = v;
      assert.throws(() => restore(base, q, scope, 200));
    }
    assert.throws(() => restore(base, p.slice(0, 4), scope, 200));
    assert.throws(() => restore(base, [...p, 1], scope, 200));
  }
});

test("only canonical patch rows and complete ordered board amounts are allowed", () => {
  const base = enroll(scope, 0, [
    ["A", 100],
    ["B", 200],
  ]);
  const withData = (format, rows) => [
    ...publish(base, 180, [], format).slice(0, 4),
    rows,
  ];
  for (const rows of [
    [[0, 100]],
    [[0, 99, 99]],
    [[0, 99, 98]],
    [[0, 99, 100, 0]],
    [[0]],
    [[2, 80]],
    [
      [1, 99],
      [0, 50],
    ],
    [
      [0, 99],
      [0, 80],
    ],
    [[0.5, 0]],
    [[1, 0, ceiling + 1]],
    [[0, -1]],
    [[0, 100, null]],
    [[0, "99"]],
  ])
    assert.throws(() => restore(base, withData("patch", rows), scope, 180));
  for (const rows of [
    [],
    [[0, 10]],
    [
      [1, 1],
      [2, 2],
      [3, 3],
    ],
    [
      [10, 9],
      [20, 20],
    ],
    [
      [0, 0],
      ["1", 2],
    ],
    [
      [0, 0],
      [2, 2, 3],
    ],
  ])
    assert.throws(() => restore(base, withData("board", rows), scope, 180));
});

test("watch declarations are local, unique, explicitly active and in time range", () => {
  const base = enroll(scope, 10, [
    ["A", 100],
    ["B", 200],
  ]);
  const p = publish(base, 190, [[190, 0, 50]]);
  const watch = ["A", 50, 10, true];
  for (const watches of [
    null,
    [watch, watch],
    [watch, ["B", 5, 10, false], watch],
    [["A", 50, 10]],
    [["X", 50, 10, true]],
    [["B", -1, 10, true]],
    [["A", 50.5, 10, true]],
    [["A", 50, 9, true]],
    [["A", 50, 191, false]],
    [["A", 50, 10, 1]],
    [["A", 50, 10, "true"]],
  ])
    assert.throws(() => local(base, p, scope, 190, watches));
  assert.deepEqual(local(base, p, scope, 190, [watch]), [
    { id: "A", action: "review", total: 50 },
  ]);
  assert.deepEqual(local(base, p, scope, 190, [["A", 50, 11, true]]), [
    { id: "A", action: "history" },
  ]);
  assert.deepEqual(local(base, p, scope, 190, [["A", 50, 11, false]]), []);
});
