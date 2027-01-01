"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const S = require("../tools/stamp.js");
const R = require("../tools/rung.js");
const U = require("../tools/rung_study.js");
const { policy } = require("../tools/stamp_run.cjs");
const { watch } = require("../tools/stamp_agent.cjs");
const config = (mode = "totalSafe", g = 500) => ({
  ...policy(R.method(mode, g), "A", 1000, 25000),
  checks: 1,
});
const market = config().market;
function publish(frame, old = null) {
  return S.next(old, {
    approved: true,
    market,
    at: (old?.[4] ?? 999) + 1,
    until: 25000,
    rows: frame.map(([u, f], i) => [String.fromCharCode(65 + i), u, f]),
  });
}
test("Canonical one-shot format rejects malformed fees, clocks, extra material, codes, shapes and mismatched steps", () => {
  const state = publish([
    [9700, 301],
    [null, null],
    [9500, 0],
    [9700, 299],
  ]);
  for (const mode of R.modes) {
    const spec = R.spec(mode, 500),
      method = R.method(mode, 500);
    assert.deepEqual(R.parse(method), spec);
    const doc = R.pack(state, spec);
    assert.equal(R.decode(doc, spec)[6][1][1], null);
    assert.throws(() => R.decode(doc + " ", spec));
  }
  const json = R.spec("totalJSON", 500);
  const raw = R.pack(state, json);
  const doc = JSON.parse(raw);
  assert.deepEqual(doc, [
    "rung-1",
    "T",
    market,
    1,
    1000,
    25000,
    [
      ["A", 9700, 10500],
      ["B", null, null],
      ["C", 9500, 9500],
      ["D", 9700, 10000],
    ],
    500,
  ]);
  for (const change of [
    (v) => v[6].push(["a", 1, 500]),
    (v) => (v[6][0][2] = 10001),
    (v) => (v[6][1][2] = 0),
    (v) => (v[6][2][2] = 9000),
    (v) => v[6][3].push(299),
    (v) => (v[6][0][1] = 0),
    (v) => (v[7] = 100),
    (v) => (v[5] = 1000),
    (v) => (v[1] = "F"),
    (v) => (v[2][1] = "</pre>"),
    (v) => (v[6] = []),
    (v) => v.push(1),
  ]) {
    const next = structuredClone(doc);
    change(next);
    assert.throws(() => R.decode(JSON.stringify(next), json));
  }
  const html = R.spec("totalSafe", 500),
    text = R.pack(state, html);
  assert.equal(
    text,
    "<pre>rung-1 T shop day KRW special 1 1000 25000 500<br>Item Price DeliveredUpper<br>A 9700 10500<br>B - -<br>C 9500 9500<br>D 9700 10000</pre>",
  );
  for (const value of [
    text.replace("10500", "10501"),
    text.replace("D ", "A "),
    text.replace("10500", "1.05e4"),
    text.replace("A ", "A<br> "),
    text.replace(" - -", " 0 0"),
    text.replace("DeliveredUpper", "ShippingUpper"),
    text.replace("9500 9500", "9500 9000"),
    " " + text,
    text + "<script>",
    raw,
    "x".repeat(400001),
  ])
    assert.throws(() => R.decode(value, html));
  for (const name of [
    "",
    null,
    "rung-1/no/1",
    "rung-1/free/0",
    "rung-1/price/050",
    "rung-1/free/1.2",
    "rung-1/totalJSON/1000001",
  ])
    assert.throws(() => R.parse(name));
  for (const g of [0, -1, 1.5, "3", 1e6 + 1]) assert.throws(() => R.spec("price", g));
});
test("For all small integer fees, both endpoints are sharp and the same public rows yield identical decisions", () => {
  for (const g of [1, 2, 3, 5, 10, 13]) {
    for (let p = 1; p <= 20; p++)
      for (let f = 0; f <= 21; f++) {
        const state = publish([[p, f]]);
        for (const mode of ["feeSafe", "feePossible", "totalSafe", "totalPossible", "totalJSON"]) {
          const opt = R.spec(mode, g),
            row = R.decode(R.pack(state, opt), opt)[6][0];
          const fee = mode.startsWith("fee");
          const allowed = Array.from({ length: 40 }, (_, j) => j)
            .filter((j) => Math.ceil((fee ? j : p + j) / g) * g === row[2])
            .map((j) => p + j);
          const range = R.interval(opt.kind, g, p, row[2]);
          assert.deepEqual(range, [allowed[0], allowed.at(-1)]);
          for (const b of [g, 2 * g, 3 * g, 4 * g, p + f, p + f - 1]) {
            if (b < 1) continue;
            const ok = R.decide(opt, row, 1, null, b).check;
            assert.equal(ok, opt.safe ? allowed.every((x) => x <= b) : allowed.some((x) => x <= b));
            if (!fee && b % g === 0) assert.equal(ok, p + f <= b);
          }
          assert(R.matches(opt, row, p + f));
          assert(!R.matches(opt, row, range[0] - 1));
          assert(!R.matches(opt, row, range[1] + 1));
        }
      }
  }
});
test("One-off signals remain bounded at the largest accepted amount", () => {
  const p = 999999999999,
    state = publish([
      [p, 0],
      [1, p - 1],
    ]);
  for (const m of R.modes) {
    const opt = R.spec(m, 1000),
      rows = R.decode(R.pack(state, opt), opt)[6];
    for (const row of rows) assert(R.matches(opt, row, p));
  }
});
test("Rounding a total is not equivalent to rounding shipping; hidden fees can be inferred from two observations", () => {
  const frames = [
    [[9700, 301], [9700, 301], null, "?"],
    [
      [9699, 301],
      [9700, 299],
      [9500, 0],
      [1, null],
    ],
  ];
  const b = U.build(frames, 500);
  const a = U.compare(b, [0, 1], 10000).totals;
  assert.equal(a.known, 3);
  assert.equal(a.reachable, 3);
  assert.deepEqual(a.disclosure, { offers: 5, single: 1, withHistory: 2 });
  assert.equal(a.policies.feeSafe.found, 1);
  assert.equal(a.policies.totalPossible.found, 3);
  assert.equal(a.policies.feePossible.spentEarly, 2);
  const c = U.compare(b, [0, 1], 9999).totals;
  assert.equal(c.policies.totalSafe.found, 1);
  assert.equal(c.policies.totalPossible.found, 2);
  assert.equal(c.policies.totalPossible.over, 1);
  assert.equal(U.compare(b, [], 10000).totals.reachable, 0);
  for (const v of [[-1], [1, 0], [0.5], [1, 1], [2]]) assert.throws(() => U.compare(b, v, 1));
  assert.throws(() => U.compare(b, [1], 0));
  assert.throws(() => U.visible(2, "other"));
});
test("The single reservation survives restart and changed, stale or inconsistent carts never reach the host", async () => {
  const prior = publish([[9700, 301]]),
    next = publish([[9700, 299]], prior);
  for (const mode of ["totalSafe", "totalJSON", "totalPossible"]) {
    const v = config(mode),
      spec = R.parse(v.method);
    assert.throws(() => watch({ ...v, checks: 2 }));
    for (const [answer, status] of [
      [[9700, 9999, 299], "reported"],
      [[9700, 10001, 301], "changed"],
      [[9699, 9998, 299], "changed"],
      [[null, null, null], "unavailable"],
    ]) {
      const calls = [];
      let saved;
      const options = {
        signal: new AbortController().signal,
        clock: () => 1500,
        save: (s) => {
          saved = structuredClone(s);
        },
        quote: (r) => {
          assert.equal(saved.state.spent, 1);
          calls.push("quote");
          return { forRequest: r, observedAt: 1500, row: ["A", ...answer] };
        },
        report: (n) => {
          assert(saved.state.done);
          assert.equal(n.total, 9999);
          calls.push("report");
        },
      };
      const text = R.pack(next, spec);
      assert.equal(await watch(v).accept({ ...options, text: R.pack(prior, spec) }), "held");
      assert.throws(() => watch(config(mode, 100), saved));
      assert.equal(await watch(v, saved).accept({ ...options, text }), status);
      assert.equal(await watch(v, saved).accept({ ...options, text }), "closed");
      assert.deepEqual(calls, status === "reported" ? ["quote", "report"] : ["quote"]);
    }
  }
});
test("A contradiction below the seller's interval cannot pass even if it appears affordable", async () => {
  const c = config(),
    opt = R.parse(c.method);
  const text = R.pack(publish([[8000, 1950]]), opt);
  let notified = false;
  const r = await watch(c).accept({
    text,
    save: () => {},
    signal: new AbortController().signal,
    clock: () => 1400,
    quote: (request) => ({ forRequest: request, observedAt: 1400, row: ["A", 8000, 9500, 1500] }),
    report: () => {
      notified = true;
    },
  });
  assert.equal(r, "changed");
  assert.equal(notified, false);
});

test("Shifted and mixed intervals include every amount advertised in them, and only those amounts", () => {
  for (const mode of ["below", "paired", "belowJSON", "pairedJSON"]) {
    assert.throws(() => R.spec(mode, 1));
    for (const g of [2, 3, 5, 7, 10, 25]) {
      const spec = R.spec(mode, g);
      for (const p of [1, 7, 19, 25]) {
        const records = Array.from({ length: 42 }, (_, i) => [p, i]);
        const state = S.next(null, {
          approved: true,
          market,
          at: 1000,
          until: 25000,
          rows: records.map(([p, f]) => ["id" + f, p, f]),
        });
        const rows = R.decode(R.pack(state, spec), spec)[6];
        const grid = Array.from({ length: 130 }, (_, i) => i + 1).filter(
          (x) => (x + 1) % g === 0 || (mode.startsWith("paired") && x % g === 0),
        );
        for (const [, unit, u] of rows) {
          const first = grid.findIndex((x) => x === u);
          assert(first >= 0);
          const range = R.interval(spec.kind, g, unit, u);
          assert.deepEqual(range, [Math.max(unit, (grid[first - 1] ?? 0) + 1), u]);
        }
        for (const [i, row] of rows.entries())
          assert.equal(
            row[2],
            grid.find((x) => x >= p + i),
          );
      }
    }
  }
});
test("The live demo uses a single fresh check, persists the budget and suppresses retries", async () => {
  const rows = await require("../tools/rung_demo.cjs").demo();
  assert.deepEqual(
    rows.map((r) => r.checks),
    [1, 0, 1, 1, 1, 1, 1, 1],
  );
  assert.deepEqual(
    rows.map((r) => r.notice),
    [null, null, 9999, 9999, null, 9999, 9999, 9999],
  );
});
