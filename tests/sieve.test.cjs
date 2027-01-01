"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { open, audit } = require("../tools/sieve.cjs");

const scope = "shop.63122";
const caps = [
  ["X00", 10000],
  ["X01", 10000],
];
const now = 12345;
const packet = (items, rev = 1) => ({ scope, rev, until: now + 50, items });
const answer = (rows, rev = 1) => ({ scope, rev, rows });
const both = [
  ["X00", 9700, 240, 310, "base"],
  ["X01", 9690, 240, 310, "base"],
];

test("one paid answer serves two SKUs but publication uses each SKU's cap and history", () => {
  const state = open({ scope, caps });
  assert.deepEqual(state.prepare(packet(both), now), { want: ["X00"] });
  assert.deepEqual(state.finish(answer([["X00", 9700, 301, 10001]]), now), [["X01", 9991]]);
  const cheaper = [["X00", 9699, 240, 310, "base"], both[1]];
  for (const [rev, posts] of [
    [
      2,
      [
        ["X00", 10000],
        ["X01", 9991],
      ],
    ],
    [3, [["X00", 10000]]],
    [4, []],
  ]) {
    assert.deepEqual(state.prepare(packet(cheaper, rev), now), { want: [] });
    assert.deepEqual(state.finish(answer([], rev), now), posts);
  }
  assert.deepEqual(state.prepare(packet([["X00", 9000, 0, 5, "v2"], both[1]], 5), now), {
    want: ["X00"],
  });
  assert.deepEqual(state.finish(answer([["X00", 9000, 5, 9005]], 5), now), [["X00", 9005]]);
  assert.deepEqual(state.prepare(packet([["X00", 8000, 0, 500, "base"], both[1]], 6), now), {
    want: [],
  });
  assert.deepEqual(state.finish(answer([], 6), now), [["X00", 8301]]);
});

test("intersect skipped and same-tick disclosures before choosing the first affected SKU", () => {
  const state = open({ scope, caps });
  assert.deepEqual(
    state.prepare(
      packet([
        ["X00", 10001, 0, 1, "old"],
        ["X01", 10001, 0, 1, "new"],
      ]),
      now,
    ),
    { want: [] },
  );
  assert.deepEqual(state.finish(answer([]), now), []);
  assert.deepEqual(
    state.prepare(
      packet(
        [
          ["X00", 1, 0, 5, "old"],
          ["X01", 10001, 1, 3, "old"],
        ],
        2,
      ),
      now,
    ),
    { want: [] },
  );
  assert.deepEqual(state.finish(answer([], 2), now), [["X00", 2]]);
  assert.deepEqual(
    state.prepare(
      packet(
        [
          ["X00", 10001, 0, 2, "new"],
          ["X01", 9999, 0, 3, "new"],
        ],
        3,
      ),
      now,
    ),
    { want: ["X01"] },
  );
  assert.throws(() => state.finish(answer([["X01", 9999, 2, 10001]], 3), now));
  assert.deepEqual(state.finish(answer([["X01", 9999, 1, 10000]], 3), now), [["X01", 10000]]);
});

test("unknown tokens never imply common fees, including across repeated ticks", () => {
  const state = open({ scope, caps });
  const items = both.map((row) => [...row.slice(0, 4), null]);
  for (const rev of [1, 2]) {
    assert.deepEqual(state.prepare(packet(items, rev), now), { want: ["X00", "X01"] });
    assert.deepEqual(
      state.finish(
        answer(
          [
            ["X00", 9700, 301, 10001],
            ["X01", 9690, 250, 9940],
          ],
          rev,
        ),
        now,
      ),
      [["X01", 9940]],
    );
  }
});

test("failed requests do not advance the revision or retain tentative facts", () => {
  const state = open({ scope, caps });
  const input = packet([both[0], [...both[1].slice(0, 4), "other"]]);
  const rows = [
    ["X00", 9700, 300, 10000],
    ["X01", 9690, 250, 9940],
  ];
  assert.throws(() => state.finish(answer([]), now));
  assert.throws(() => state.prepare(packet(both, 2), now));
  assert.deepEqual(state.prepare(input, now), { want: ["X00", "X01"] });
  for (const invalid of [
    { ...answer(rows), scope: "shop.1" },
    answer(rows, 2),
    answer(rows.slice(1)),
    answer([...rows].reverse()),
    answer([rows[0], rows[0]]),
    answer([rows[0], ["X01", 9690, 250, 9941]]),
    answer([rows[0], ["X01", 9691, 250, 9941]]),
    answer([rows[0], ["X01", 9690, 320, 10010]]),
    answer([rows[0], [...rows[1], "private"]]),
    { ...answer(rows), recipient: "private" },
  ])
    assert.throws(() => state.finish(invalid, now));
  const replacement = [["X00", 9700, 301, 10001], rows[1]];
  assert.deepEqual(state.finish(answer(replacement), now), [["X01", 9940]]);
  assert.throws(() => state.finish(answer(replacement), now));
  assert.throws(() => state.prepare(input, now));
  assert.throws(() => state.prepare(packet(both, 4), now));
  assert.throws(() => state.prepare(packet([["X00", 9700, 240, 300, "base"], both[1]], 2), now));
  assert.deepEqual(state.prepare(packet(both, 2), now), { want: [] });
  assert.deepEqual(state.finish(answer([], 2), now), [["X01", 9991]]);
});

test("expiry at either boundary and same-revision replacement", () => {
  const state = open({ scope, caps });
  const initial = packet([
    ["X00", 9900, 0, 0, "base"],
    ["X01", 9990, 0, 1, "trial"],
  ]);
  assert.throws(() => state.prepare(initial, initial.until));
  assert.deepEqual(state.prepare(initial, now), { want: ["X01"] });
  assert.throws(() => state.finish(answer([["X01", 9990, 0, 9990]]), initial.until));
  const next = { ...packet(both), until: initial.until + 100 };
  assert.deepEqual(state.prepare(next, initial.until), { want: ["X00"], attempt: 2 });
  assert.throws(() =>
    state.finish({ ...answer([["X01", 9990, 0, 9990]]), attempt: 2 }, initial.until),
  );
  assert.deepEqual(
    state.finish({ ...answer([["X00", 9700, 301, 10001]]), attempt: 2 }, initial.until),
    [["X01", 9991]],
  );
});

test("stale receipts cannot cross retries with identical SKU, unit and bounds but changed fees", () => {
  const state = open({ scope, caps });
  const version = (token) => packet(both.map((row) => [...row.slice(0, 4), token]));
  const previous = answer([["X00", 9700, 250, 9950]]);
  assert.deepEqual(state.prepare(version("v1"), now), { want: ["X00"] });
  assert.throws(() => state.prepare(version("invalid token"), now));
  assert.deepEqual(state.prepare(version("v2"), now), { want: ["X00"], attempt: 2 });
  assert.throws(() => state.finish(previous, now));
  assert.deepEqual(state.prepare(version("v3"), now), { want: ["X00"], attempt: 3 });
  for (const attempt of [1, 2, "3", 4]) {
    assert.throws(() => state.finish({ ...previous, attempt }, now));
  }
  assert.deepEqual(state.finish({ ...answer([["X00", 9700, 301, 10001]]), attempt: 3 }, now), [
    ["X01", 9991],
  ]);
  assert.deepEqual(state.prepare({ ...version("v1"), rev: 2 }, now), { want: ["X00"] });
  assert.deepEqual(state.finish({ ...previous, rev: 2 }, now), [
    ["X00", 9950],
    ["X01", 9940],
  ]);
});

test("closed messages, identifiers, row layout, integer range, and scope isolation", () => {
  const invalidIds = ["", " shop", "shop\n", "_x", "a".repeat(65), true, 1];
  const invalidMoney = [-1, 0.1, "5", Infinity, NaN, 1e12 + 1, true, null];
  for (const bad of invalidIds) {
    assert.throws(() => open({ scope: bad, caps }));
    assert.throws(() => open({ scope, caps: [[bad, 1000]] }));
  }
  for (const bad of invalidMoney) assert.throws(() => open({ scope, caps: [["X00", bad]] }));
  assert.throws(() => open({ scope, caps: [caps[0], caps[0]] }));
  assert.throws(() => open({ scope, caps, personalBudget: 10000 }));
  const state = open({ scope, caps });
  for (const bad of [
    { ...packet(both), scope: "shop.1" },
    { ...packet(both), private: 1 },
    packet([...both].reverse()),
    packet([both[0], both[0]]),
    packet([both[0]]),
    packet([[...both[0], 250], both[1]]),
    packet([["X00", 0, 2, 1, null], both[1]]),
    packet([["X00", 0, 0, 1, "base"], both[1]]),
    ...invalidIds.map((id) => packet([["X00", 0, 0, 1, id], both[1]])),
    ...invalidMoney.flatMap((n) =>
      [1, 2, 3].map((i) => {
        const row = [...both[0]];
        row[i] = n;
        return packet([row, both[1]]);
      }),
    ),
  ])
    assert.throws(() => state.prepare(bad, now));
  assert.deepEqual(state.prepare(packet(both), now), { want: ["X00"] });
  state.finish(answer([["X00", 9700, 301, 10001]]), now);
  const second = open({ scope: "shop.1", caps });
  assert.deepEqual(second.prepare({ ...packet(both), scope: "shop.1" }, now), { want: ["X00"] });
});

test("held-out audit rejects out-of-bounds or stale fees even on never-issued rows", () => {
  const tooHigh = [
    ["X00", 10001, 0, 3, "base", 1],
    ["X01", 10001, 0, 3, "base", 1],
  ];
  const valid = { scope, caps, ticks: [tooHigh, tooHigh] };
  const expected = audit(valid);
  assert.deepEqual(expected.shared, { carts: 0, posts: [] });
  for (const fee of [2, 4, 0.5, true]) {
    const changed = structuredClone(tooHigh);
    changed[1][5] = fee;
    assert.throws(() => audit({ scope, caps, ticks: [tooHigh, changed] }));
  }
  const revised = tooHigh.map((row) => [...row.slice(0, 5), 2]);
  assert.throws(() => audit({ scope, caps, ticks: [tooHigh, revised] }));
  assert.throws(() => audit({ ...valid, private: 1 }));
});

test("parse and audit require literal, unambiguous integer fields", () => {
  const { parse } = require("../tools/sieve.cjs");
  const valid = { scope, caps: [["X", 0]], ticks: [[["X", 0, 0, 0, null, 0]]] };
  const text = JSON.stringify(valid);
  assert.deepEqual(audit(parse(text)).shared, { carts: 0, posts: [[1, "X", 0]] });
  for (const altered of [
    text.replace('{"scope"', '{"scope":"wrong","scope"'),
    text.replace('"scope"', '"sc\\u006fpe"'),
    ...["0.0", "0E0", "-0", "0e+00", "0.0000000000000000001"].map((n) =>
      text.replace(",0]", "," + n + "]"),
    ),
  ])
    assert.throws(() => audit(parse(altered)));
});

test("sum limits, backwards time, and value snapshots apply across prepare/finish", () => {
  const config = { scope, caps: [["X", 1e12]] };
  const state = open(config);
  config.caps[0][1] = 0;
  assert.throws(() => state.prepare(packet([["X", 1e12, 0, 1, null]]), now));
  const p = packet([["X", 1e12 - 1, 0, 1, "base"]]);
  const demand = state.prepare(p, now);
  p.items[0][1] = 0;
  demand.want.length = 0;
  const ok = answer([["X", 1e12 - 1, 1, 1e12]]);
  assert.throws(() => state.finish(ok, now - 1));
  assert.deepEqual(state.finish(ok, now + 1), [["X", 1e12]]);
  assert.throws(() => state.prepare(packet(p.items, 2), now));
});

// Reference model for small prices. Substitute all possible current fees into
// every occurrence of this key and directly enumerate the buyer budgets.
// It stores neither the two cheapest amounts nor a second-lowest threshold.
function reference(input, mode) {
  const { caps, ticks } = input;
  const key = (t, i) => {
    const [sku, , , , token] = ticks[t][i];
    if (mode === "none" || token === null) return [t, i].join("/");
    return mode === "shared" ? token : [sku, token].join("/");
  };
  function opportunity(t, i, fee) {
    const k = key(t, i),
      value = ticks[t][i][1] + fee;
    for (let budget = 0; budget <= caps[i][1]; budget++) {
      if (value > budget) continue;
      let remaining = 2;
      for (let j = 0; j < t; j++) {
        const row = ticks[j][i];
        const cost = row[1] + (key(j, i) === k ? fee : row[5]);
        if (cost <= budget) remaining--;
      }
      if (remaining > 0) return value;
    }
    return null;
  }
  const choices = new Map(),
    posts = [],
    wants = [];
  let carts = 0;
  for (let t = 0; t < ticks.length; t++) {
    const rows = ticks[t],
      want = [];
    for (const [i, [, , lo, hi]] of rows.entries()) {
      const k = key(t, i);
      const options = choices.get(k) || [0, 1, 2, 3];
      choices.set(
        k,
        options.filter((fee) => lo <= fee && fee <= hi),
      );
    }
    for (const [i, row] of rows.entries()) {
      const k = key(t, i),
        options = choices.get(k),
        fee = row[5];
      const outputs = new Set(options.map((v) => opportunity(t, i, v)));
      if (outputs.size > 1) {
        choices.set(k, [fee]);
        carts++;
        want.push(row[0]);
      }
      const value = opportunity(t, i, fee);
      if (value !== null) posts.push([t + 1, row[0], value]);
    }
    wants.push(want);
  }
  return { wants, posts, carts };
}

test("seeded independent budget enumeration and fee substitutions across all caching policies", () => {
  let seed = 20261227;
  function sample(n) {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return Math.floor((seed / 2 ** 32) * n);
  }
  for (let run = 0; run < 200; run++) {
    const fees = [sample(4), sample(4), sample(4)];
    const caps = Array.from({ length: 4 }, (_, i) => ["X" + i, sample(9)]);
    const ticks = Array.from({ length: 10 }, () =>
      caps.map(([sku]) => {
        const v = sample(4),
          fee = v === 3 ? sample(4) : fees[v];
        return [
          sku,
          sample(7),
          sample(fee + 1),
          fee + sample(4 - fee),
          v === 3 ? null : "v" + v,
          fee,
        ];
      }),
    );
    const input = { scope, caps, ticks },
      report = audit(input);
    for (const mode of ["none", "sku", "shared"]) {
      const { wants, posts, carts } = reference(input, mode);
      assert.deepEqual(report[mode], { carts, posts });
      assert.deepEqual(report.full, { carts: 40, posts });
      const state = open({ scope, caps }, mode);
      for (const [t, rows] of ticks.entries()) {
        const rev = t + 1,
          p = packet(
            rows.map((row) => row.slice(0, 5)),
            rev,
          );
        const { want } = state.prepare(p, now);
        assert.deepEqual(want, wants[t]);
        const replies = rows
          .filter((r) => want.includes(r[0]))
          .map(([sku, unit, , , , fee]) => [sku, unit, fee, unit + fee]);
        const issued = state.finish(answer(replies, rev), now);
        assert.deepEqual(
          issued,
          posts.filter(([j]) => j === rev).map((row) => row.slice(1)),
        );
      }
    }
  }
});

test("a shared immutable fee can remove 1023 of 1024 cart calls, while fresh independent fees can require every one", () => {
  const caps = Array.from({ length: 32 }, (_, i) => ["X" + i, 100]);
  for (const token of ["fixed", null]) {
    const ticks = Array.from({ length: 32 }, (_, t) =>
      caps.map(([sku]) => [sku, 50 - t, 0, 4, token, 2]),
    );
    const result = audit({ scope, caps, ticks });
    assert.equal(result.full.posts.length, 1024);
    assert.equal(result.none.carts, 1024);
    assert.equal(result.sku.carts, token === null ? 1024 : 32);
    assert.equal(result.shared.carts, token === null ? 1024 : 1);
    assert.deepEqual(result.shared.posts, result.full.posts);
  }
});
