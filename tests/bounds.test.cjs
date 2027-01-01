"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const B = require("../tools/bounds.js");
const F = require("../tools/frontier.js");
const { watch } = require("../tools/frontier_agent.cjs");

const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const frame = (step, rows) => ({
  step,
  observedAt: 1000 + 100 * step,
  validUntil: 1050 + 100 * step,
  rows,
});
const row = (id, p, L = p, U = L) =>
  p === null ? [id, null, null, null] : [id, String(p), String(L), String(U)];
const item = (step, ...values) => frame(step, [row("X", ...values)]);
const issue = (history, depth = 1, extra = {}) =>
  B.issue({ scope, history, depth, approved: true, ...extra });
const exact = (history, depth, slot = 2) =>
  F.issue({
    scope,
    depth,
    approved: true,
    history: history.map((s) => ({ ...s, rows: s.rows.map((r) => [r[0], r[1], r[slot]]) })),
  });
function delivered(history, depth) {
  const packet = issue(history, depth);
  const { step, observedAt, validUntil } = history.at(-1);
  assert.equal(packet.refresh, false);
  if (packet.text === null) {
    assert.deepEqual(packet.rows, []);
    assert.equal(packet.file, null);
    return false;
  }
  const expected = {
    approved: true,
    scope,
    step,
    observedAt,
    validUntil,
    registeredStep: history[0].step,
    depth,
  };
  const opened = B.open(packet.file, expected);
  assert.equal(opened.text, packet.text);
  assert.equal(opened.view, null);
  assert.deepEqual(JSON.parse(packet.file)[7], history.at(-1).rows);
  const { rows } = F.read(opened.text, expected);
  assert.deepEqual(rows, packet.rows);
  assert.deepEqual(rows, [history.at(-1).rows[0].slice(0, 3)]);
  return true;
}

test("Every row is necessary for some independent fee realization, including a missed first match", () => {
  // Four post-registration observations. For each choice of four bands, enumerate
  // every integer receipt in every band, then try all six delivered caps and three
  // merchandise caps. The oracle does not use an endpoint dominance comparison.
  const choices = [null, [2, 2, 2], [2, 2, 4], [2, 3, 4], [3, 3, 5], [3, 4, 4], [3, 5, 5], [4, 4, 4]];
  let histories = 0,
    worlds = 0,
    rules = 0,
    outages = 0;
  const tape = [item(7, 4, 4, 6)],
    ranges = [];
  const first = (mask) => mask & -mask;
  function checkTapes(one, two) {
    histories++;
    let requiredOne = 0,
      requiredTwo = 0;
    const prices = [],
      receipts = [];
    function sample(k) {
      if (k < ranges.length) {
        const range = ranges[k];
        if (!range) {
          prices[k] = receipts[k] = Infinity;
          sample(k + 1);
          return;
        }
        prices[k] = range[0];
        for (let t = range[1]; t <= range[2]; t++) {
          receipts[k] = t;
          sample(k + 1);
        }
        return;
      }
      worlds++;
      for (let p = 1; p <= 3; p++)
        for (let t = 1; t <= 6; t++) {
          rules++;
          let matches = 0;
          for (let i = 0; i < 4; i++) if (prices[i] <= p && receipts[i] <= t) matches |= 1 << i;
          const earliest = first(matches);
          requiredOne |= earliest;
          requiredTwo |= earliest;
          assert.equal(first(matches & one), earliest);
          for (let gone = 0; gone < 4; gone++) {
            outages++;
            const reachable = matches & ~(1 << gone);
            requiredTwo |= first(reachable);
            assert.equal(first(reachable & two), first(reachable));
          }
        }
    }
    sample(0);
    // An emitted row with no witness would pass a recall-only check above.
    assert.deepEqual([one, two], [requiredOne, requiredTwo], JSON.stringify(ranges));
  }
  function extend(one, two) {
    if (ranges.length === 4) return checkTapes(one, two);
    for (const range of choices) {
      const i = ranges.length;
      ranges.push(range);
      tape.push(item(8 + i, ...(range ?? [null])));
      extend(one | (Number(delivered(tape, 1)) << i), two | (Number(delivered(tape, 2)) << i));
      tape.pop();
      ranges.pop();
    }
  }
  extend(0, 0);
  assert.deepEqual(
    { histories, worlds, rules, outages },
    { histories: 4096, worlds: 28561, rules: 514098, outages: 2056392 },
  );
});

test("Fixed totals give exactly the original messages at every prefix, across stockouts and late starts", () => {
  const h = [
    frame(17, [row("X", 110), row("Y", 108, 110)]),
    frame(18, [row("Y", null), row("X", 95, 106)]),
    frame(19, [row("X", 98, 99), row("Y", 104, 108)]),
    frame(20, [row("Y", 102, 108), row("X", 97, 100)]),
    frame(21, [row("X", 97, 100), row("Y", 103, 109)]),
    frame(22, [row("Y", 103, 109), row("X", 99, 103)]),
  ];
  const before = JSON.stringify(h);
  for (const start of [0, 2, 3])
    for (let end = start + 2; end <= h.length; end++)
      for (const depth of [1, 2]) {
        const history = h.slice(start, end);
        const { file, ...local } = issue(history, depth);
        assert.deepEqual(local, exact(history, depth));
        if (local.text) {
          const opened = B.open(file, { ...local, approved: true });
          assert.equal(opened.text, local.text);
          assert.deepEqual(
            JSON.parse(file)[7],
            local.rows.map((r) => [...r, r[2]]),
          );
        } else assert.equal(file, null);
      }
  assert.equal(JSON.stringify(h), before);
});
test("Guessing either endpoint as a price loses a fee-only opportunity, even if every day has the same bounds", () => {
  const h = [item(0, 110000), item(1, 97000, 97000, 103000), item(2, 97000, 97000, 103000)];
  assert.equal(exact(h, 1, 2).text, null);
  assert.equal(exact(h, 1, 3).text, null);
  assert(delivered(h, 1));
  const grant = {
    scope,
    registeredStep: 0,
    registeredAt: 1000,
    approved: true,
    item: "X",
    localId: "shopper",
    price: "110000",
    unitLimit: "97000",
    ceiling: "100000",
    depth: 1,
    until: 1400,
    reserve: 5,
    maxAge: 40,
  };
  let agent = watch(grant);
  for (const [step, extra] of [
    [1, 6000],
    [2, 3000],
  ]) {
    const packet = issue(h.slice(0, step + 1));
    assert.equal(packet.rows[0][2], "97000");
    const at = packet.observedAt;
    const { task, state } = agent.observe(packet.text, packet, at + 1);
    assert.equal(state, "check");
    const cart = {
      ...scope,
      forTask: task,
      step,
      item: "X",
      quantity: 1,
      available: true,
      price: "97000",
      extra: String(extra),
      total: String(97000 + extra),
      observedAt: at + 2,
    };
    assert.equal(agent.accepts(task, cart, at + 3), step === 2);
    agent = watch(grant, agent.checkpoint());
  }
  assert.equal(agent.observe(null, null, 1300).state, "closed");
});
test("Equality is inclusive, a one-won gap can require a new row and an unchanged upper bound does not imply a common fee", () => {
  const first = item(0, 110);
  const today = item(3, 97, 100, 105);
  const h = [first, item(1, 95, 98, 100), item(2, null), today];
  assert(!delivered(h, 1));
  assert(delivered(h, 2));
  assert(delivered([first, item(1, 95, 98, 101), item(2, null), today], 1));
  assert(delivered([first, item(1, 98, 98, 100), item(2, null), today], 1));
  assert(!delivered([first, item(1, 95, 97, 99), item(2, 97, 100, 100), today], 2));
  // Unit-price crossing a free-shipping threshold can reverse the delivered order.
  assert(delivered([first, item(1, 95, 101, 101), item(2, 100, 100, 100)], 1));
});
test("Stockouts, late joiners, and reordered rows keep distinct per-SKU evidence", () => {
  const h = [
    frame(2, [row("X", 108), row("Y", 105)]),
    frame(3, [row("Y", 93, 93, 110), row("X", 93, 93, 98)]),
    frame(4, [row("X", 106), row("Y", 103)]),
    frame(5, [row("X", 95, 98, 101), row("Y", 95, 98, 101)]),
  ];
  assert.deepEqual(issue(h).rows, [["Y", "95", "98"]]);
  const late = issue(h.slice(2));
  assert.equal(late.registeredStep, 4);
  assert.deepEqual(late.rows, [
    ["X", "95", "98"],
    ["Y", "95", "98"],
  ]);
  assert.deepEqual(issue(h, 2).rows, late.rows);
});
test("Malformed ranges are rejected even in historical rows that could never be sent", () => {
  const start = item(0, 110),
    sale = item(1, 90, 95, 100),
    last = item(2, 110);
  const bad = [
    ["X", "90", "95"],
    ["X", "90", "95", "100", "100"],
    ["X", "90", "89", "95"],
    ["X", "90", "97", "96"],
    ["X", null, null, "100"],
    ["X", "90", null, null],
    ["X", null, "95", null],
    ["X", "90", "95", null],
    ["X", "90", null, "95"],
  ];
  for (const amount of [
    null,
    90,
    true,
    ["90"],
    "-1",
    "0",
    "00",
    "095",
    "95 ",
    "1e2",
    "1.0",
    "+95",
    "",
    "1000000000000",
  ]) {
    for (const i of [1, 2, 3]) {
      const r = row("X", 90, 95, 100);
      r[i] = amount;
      bad.push(r);
    }
  }
  for (const r of bad) {
    for (const history of [
      [frame(0, [r]), sale],
      [start, frame(1, [r])],
      [start, frame(1, [r]), last],
    ])
      assert.throws(() => issue(history), JSON.stringify(history));
  }
  const large = [item(0, 999999999999), item(1, 999999999998, 999999999998, 999999999999)];
  assert(delivered(large, 1));
});
test("Both time and cohort identity must be confirmed before a suppressed or oversized publication", () => {
  const start = item(0, 110),
    sale = item(1, 90, 95, 100),
    unchanged = item(1, 110);
  for (const extra of [
    { scope: null },
    { scope: { ...scope, currency: "USD" } },
    { scope: { ...scope, extra: "x" } },
    { depth: 0 },
    { depth: 3 },
    { depth: "2" },
    { approved: false },
    { approved: 1 },
  ]) {
    for (const end of [sale, unchanged]) assert.throws(() => issue([start, end], 1, extra));
  }
  for (const h of [
    [],
    [start],
    [start, start],
    [item(0, null), sale],
    [start, item(2, 90)],
    [start, { ...sale, observedAt: 1049 }],
    [start, { ...sale, validUntil: 1100 }],
    [start, frame(1, [])],
    [start, frame(1, [row("x", 90)])],
    [start, frame(1, [row("X", 90), row("Y", 90)])],
    [frame(0, [row("X", 110), row("x", 110)]), frame(1, [row("X", 95), row("x", 90)])],
  ])
    assert.throws(() => issue(h));
  const full = Array.from({ length: 65 }, (_, i) => item(50 + i, 110 - i, 111 - i, 115 - i));
  assert(delivered(full.slice(0, 64), 1));
  assert.throws(() => issue(full));
  const cohort = (n) =>
    [0, 1].map((step) =>
      frame(
        step,
        Array.from({ length: n }, (_, i) => (step ? row("P" + i, 91, 93, 99) : row("P" + i, 100))),
      ),
    );
  const h = cohort(500),
    packet = issue(h);
  assert.equal(packet.refresh, true);
  assert.equal(packet.rows.length, 500);
  assert.equal(F.read(packet.text, { ...packet, approved: true }).rows, null);
  const { file, ...local } = packet;
  assert.deepEqual(local, exact(h, 1));
  const opened = B.open(file, { ...packet, approved: true });
  assert.equal(opened.text, packet.text);
  assert.deepEqual(opened.view.rows, packet.rows);
  assert.deepEqual(JSON.parse(file)[7], h[1].rows);
  assert.throws(() => issue(cohort(501)));
});

test("One cart lookup cannot cover two indistinguishable histories with opposite shipping waivers", () => {
  const tape = [item(0, 110), item(1, 97, 97, 103), item(2, 97, 97, 103)];
  const checks = [1, 2].filter((i) => delivered(tape.slice(0, i + 1), 1));
  assert.deepEqual(checks, [1, 2]);
  // Both receipt sequences produce the same public evidence. A preselected
  // lookup day succeeds for only one sequence, though both contain a match.
  const worlds = [
    [103, 100],
    [100, 103],
  ];
  const successes = (days) =>
    worlds.filter((actual) => days.some((i) => actual[i - 1] <= 100)).length;
  for (const day of checks) assert.equal(successes([day]), 1);
  assert.equal(successes(checks), 2);
});

test("Understating the earlier maximum by one won can suppress the only affordable day", () => {
  const enrolled = item(0, 110),
    today = item(2, 97, 100, 103);
  // True receipts were 101 and 100. Yesterday's upper bound must cover 101.
  assert(delivered([enrolled, item(1, 96, 96, 101), today], 1));
  assert(!delivered([enrolled, item(1, 96, 96, 100), today], 1));
});
