"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const Split = require("../tools/splitfare.js"),
  Agent = require("../tools/splitfare_agent.cjs");
const scope = { store: "test", product: "lamp", country: "KR", currency: "KRW", reserve: 2 };
const info = {
  ...scope,
  revision: 4,
  observedAt: 0,
  price: "110000",
  threshold: "100000",
  fee: "6000",
  basis: "after",
};
const rows = [18000, 17000, 16000, 10000, 9000, 8000].map((n, i) => ({
  id: "ABCDEF"[i],
  amount: String(n),
  start: 0,
  end: 30,
}));
const digest = (s) => createHash("sha256").update(s).digest("hex");
const sale = Agent.build(info, rows, true);
const request = {
  scope,
  approved: true,
  fixedTerms: true,
  localId: "test",
  revision: 4,
  ready: 0,
  until: 30,
  maxAge: 45,
  ceiling: "102000",
  fee: "12000",
  basis: "after",
  threshold: "100000",
  exclude: [],
  pin: digest(sale.reduced),
};
const open = (change = {}, opts, now = 0) =>
  Agent.open(sale.reduced, { ...request, ...change }, now, opts);

test("different actual fees and exclusions change the exact winner without disclosing conditions", () => {
  assert.deepEqual(Split.demo().publicIds, ["A", "B", "D", "E"]);
  assert.equal(Split.demo().initial, null);
  assert.equal(Split.demo().selected.id, "D");
  assert.equal(Split.demo({ fee: "6000" }).selected.id, "A");
  assert.equal(Split.demo({ exclude: ["D"] }).selected.id, "E");
  assert.equal(Split.demo({ exclude: ["D", "E"] }).selected, null);
  assert.equal(Split.demo({ exclude: ["D", "E"], allow: true }).selected, null);
  assert.equal(Split.demo({ exclude: ["D", "E"], allow: true, ceiling: "102000" }).selected.id, "F");
  assert.deepEqual(
    Agent.demo().choices.map((x) => x.pick.id),
    ["D", "E", "F"],
  );
  assert.equal(sale.text, sale.full);
  assert.deepEqual(Object.keys(JSON.parse(sale.reduced)), [
    "version",
    "info",
    "count",
    "source",
    "bands",
  ]);
  assert.ok(!sale.reduced.includes("12000"));
  assert.equal(open({ exclude: ["d", "a"] }).watch.plan(0).id, "E");
  assert.equal(open({ fee: "0" }).watch.plan(0).id, "A");
  assert.equal(open({ basis: "before", threshold: "80000" }).watch.plan(0).id, "A");
});
test("exact approved original required for a gap or a new threshold", () => {
  const q = { exclude: ["D", "e"] };
  assert.equal(open(q, { full: sale.full }).watch, null);
  assert.equal(open({ ...q, allowFull: true }).watch, null);
  assert.equal(open({ ...q, allowFull: true }, { full: sale.full }).watch.plan(0).id, "F");
  assert.equal(open({ threshold: "94000" }).watch, null);
  assert.equal(
    open({ threshold: "94000", allowFull: true }, { full: sale.full }).watch.plan(0).id,
    "C",
  );
  assert.throws(() =>
    open({ ...q, allowFull: true }, { full: sale.full.replace('8000"],[', '7000"],[') }),
  );
  const full = Agent.open(sale.full, { ...request, ...q, pin: digest(sale.full) }, 0);
  assert.equal(full.needFull, false);
  assert.equal(full.watch.plan(0).id, "F");
});
test("overlap matters, including half-open endpoints and confirmation reserve", () => {
  const stagger = rows.map((r) => ({ ...r, start: r.id === "D" ? 12 : 0 }));
  const pack = Agent.build(info, stagger, true);
  const inspect = (ready, until) =>
    Agent.open(
      pack.reduced,
      { ...request, ready, until, pin: digest(pack.reduced), exclude: ["D", "E"] },
      0,
    );
  assert.equal(inspect(0, 14).needFull, false);
  assert.equal(inspect(0, 15).needFull, true);
  assert.equal(inspect(28, 30).needFull, false);
  assert.deepEqual(
    Split.retain(info, stagger).map((r) => r.id),
    ["A", "B", "D", "E", "F"],
  );
  const none = Agent.build(info, [], true);
  assert.equal(Agent.open(none.text, { ...request, pin: none.pin }, 0).watch.plan(0), null);
});
test("canonical public file only, authorized scope and trusted version", () => {
  for (const change of [
    { approved: false },
    { fixedTerms: false },
    { pin: "x" },
    { revision: 2 },
    { exclude: ["A", "a"] },
    { fee: 12000 },
    { basis: "maybe" },
    { scope: { ...scope, reserve: 0 } },
    { scope: { ...scope, country: "US" } },
    { scope: { ...scope, product: "y" } },
  ])
    assert.throws(() => open(change));
  assert.throws(() => Agent.build(info, rows, false));
  assert.throws(() => Agent.build({ ...info, budget: "1" }, rows, true));
  assert.throws(() => Agent.build(info, [...rows, { ...rows[0], id: "f" }], true));
  assert.throws(() => Agent.build(info, [{ ...rows[0], code: "coupon" }], true));
  for (const wire of [
    sale.reduced + " ",
    sale.reduced.replace('"count":6', '"count":3'),
    sale.reduced.replace('"count":6', '"count":9,"count":6'),
    sale.reduced.replace('"count":6', '"extra":"q","count":6'),
  ])
    assert.throws(() => Agent.open(wire, { ...request, pin: digest(wire) }, 0));
  assert.throws(() => Agent.open(sale.full, request, 0));
  for (const encoding of ["identity", "gzip"]) {
    const wire = Agent.build(info, rows, true, encoding);
    const bytes = (x) =>
      encoding === "gzip" ? gzipSync(x, { level: 6 }).length : Buffer.byteLength(x);
    assert.equal(bytes(wire.text), Math.min(bytes(wire.full), bytes(wire.reduced)));
  }
});
test("local-only restart must match edition and query, reject stale or withdrawn tasks", () => {
  const w = open().watch;
  const task = w.issue(0);
  const pair = {
    ...scope,
    forTask: task,
    id: "D",
    revision: 4,
    quantity: 1,
    observedAt: 1,
    applied: true,
    available: true,
    price: "110000",
    discount: "10000",
    plainTotal: "110000",
    plainExtra: "0",
    total: "100000",
    extra: "0",
  };
  for (const change of [
    { applied: false },
    { available: false },
    { total: "100001" },
    { plainTotal: "111000" },
    { quantity: 2 },
    { revision: 2 },
    { forTask: { ...task } },
  ])
    assert.equal(w.accepts(task, { ...pair, ...change }, 1), false);
  const saved = JSON.parse(JSON.stringify(w.checkpoint()));
  assert.throws(() => open({ exclude: ["A"] }, { saved }, 1));
  assert.throws(() => open({ fee: "6000" }, { saved }, 1));
  const restart = open({}, { saved }, 1).watch;
  assert.equal(restart.accepts(task, pair, 1), false);
  assert.equal(restart.issue(1).id, "D");
  restart.stop();
  assert.equal(open({}, { saved: restart.checkpoint() }, 2).watch.plan(2), null);
  assert.equal(w.accepts(task, pair, 1), true);
  assert.equal(w.accepts(task, pair, 1), false);
  assert.equal(open({ maxAge: 1 }).watch.issue(2), null);
  assert.equal(open().watch.issue(28), null);
  assert.equal(open().watch.accepts(task, pair, 30), false);
});
// Independent enumeration of each integer tick, including zero-benefit days.
function direct(base, offers, q) {
  const price = Number(base.price),
    threshold = Number(q.threshold),
    fee = Number(q.fee);
  const total = (d) => price - d + ((q.basis === "after" ? price - d : price) < threshold ? fee : 0);
  for (let at = q.ready; at + base.reserve < q.until; at++) {
    const valid = offers.filter(
      (r) =>
        at >= r.start &&
        at + base.reserve < r.end &&
        !q.exclude.includes(r.id) &&
        total(+r.amount) < total(0) &&
        total(+r.amount) <= +q.ceiling,
    );
    valid.sort(
      (a, b) => total(+a.amount) - total(+b.amount) || b.end - a.end || (a.id < b.id ? -1 : 1),
    );
    if (valid.length) {
      const { id, amount, end } = valid[0];
      return { at, id, amount, expires: end, total: String(total(+amount)) };
    }
  }
  return null;
}
test("all 64 exclusion masks at each rate, basis and minimum, plus 2400 varied timelines", () => {
  let seed = 3261,
    restored = 0,
    compact = 0;
  const draw = (n) => (seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) % n;
  function compare(base, offers, q) {
    const p = Agent.build(base, offers, true);
    const local = {
      ...request,
      ...q,
      scope: { ...scope, reserve: base.reserve },
      pin: digest(p.reduced),
    };
    const first = Agent.open(p.reduced, local, 0);
    if (first.needFull) restored++;
    else compact++;
    const watch =
      first.watch ?? Agent.open(p.reduced, { ...local, allowFull: true }, 0, { full: p.full }).watch;
    assert.deepEqual(watch.plan(0), direct(base, offers, local));
  }
  for (const fee of ["0", "6000", "12000", "18000"])
    for (const basis of ["before", "after"])
      for (const threshold of ["94000", "100000", "120000"])
        for (let mask = 0; mask < 64; mask++)
          compare(info, rows, {
            fee,
            basis,
            threshold,
            exclude: rows.filter((_, i) => mask & (1 << i)).map((r) => r.id),
          });
  for (let i = 0; i < 2400; i++) {
    const offers = Array.from({ length: draw(30) }, (_, k) => {
      const start = draw(20);
      return { start, end: start + 1 + draw(18), id: "p" + k, amount: String((1 + draw(22)) * 1000) };
    });
    compare({ ...info, reserve: draw(5) }, offers, {
      ready: draw(15),
      until: 16 + draw(22),
      fee: String(draw(24) * 1000),
      ceiling: String((90 + draw(22)) * 1000),
      exclude: offers.filter(() => draw(5) < 2).map((r) => r.id),
    });
  }
  assert.ok(restored > 100 && compact > 100);
});
test("fractional minor units survive exact comparisons across currencies", () => {
  for (const currency of ["USD", "EUR", "MYR", "JPY", "KRW"]) {
    const unit = ["JPY", "KRW"].includes(currency) ? String : (n) => (n / 100).toFixed(2);
    const src = { ...info, currency, price: unit(11001), threshold: unit(10001), fee: unit(600) };
    const pack = Agent.build(
      src,
      rows.map((r) => ({ ...r, amount: unit(Number(r.amount) / 10) })),
      true,
    );
    const q = {
      ...request,
      scope: { ...scope, currency },
      threshold: unit(10001),
      fee: unit(1200),
      ceiling: unit(10001),
      pin: digest(pack.reduced),
    };
    assert.equal(Agent.open(pack.reduced, q, 0).watch.plan(0).total, unit(10001));
  }
});
test("public batches reject private fields, mixed markets and duplicate products", () => {
  const alt = Agent.build({ ...info, product: "pot" }, rows, true);
  const batch = Agent.bundle([sale, alt], true);
  const file = Agent.extract(batch.text, batch.pin, scope, 4);
  assert.equal(file.text, sale.text);
  assert.equal(Agent.open(file.text, { ...request, pin: file.pin }, 0).watch.plan(0).id, "D");
  assert.throws(() => Agent.bundle([sale, alt], false));
  assert.throws(() => Agent.bundle([sale, sale], true));
  assert.throws(() => Agent.bundle([sale, { ...alt, text: "private" }], true));
  assert.throws(() =>
    Agent.bundle([sale, Agent.build({ ...info, country: "DE", product: "pot" }, rows, true)], true),
  );
  assert.throws(() => Agent.extract(batch.text, batch.pin, scope, 5));
  assert.throws(() => Agent.extract(batch.text, batch.pin, { ...scope, product: "pan" }, 4));
  assert.throws(() => Agent.extract(batch.text + "\n", batch.pin, scope, 4));
});
