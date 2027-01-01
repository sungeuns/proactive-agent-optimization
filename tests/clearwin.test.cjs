"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs"),
  path = require("node:path");
const Clear = require("../tools/clearwin.js"),
  Split = require("../tools/splitfare.js");
const Agent = require("../tools/splitfare_agent.cjs"),
  Seller = require("../tools/clearwin_agent.cjs");
const scope = { store: "test", country: "KR", currency: "KRW", product: "LAMP", reserve: 5 };
const info = {
  ...scope,
  price: "110000",
  threshold: "100000",
  fee: "6000",
  basis: "after",
  observedAt: 0,
  revision: 7,
};
const rows = [18000, 17000, 16000, 10000, 9000, 8000].map((d, i) => ({
  id: "ABCDEF"[i],
  amount: String(d),
  start: 0,
  end: 60,
}));
const pack = Agent.build(info, rows, true),
  pin = createHash("sha256").update(pack.reduced).digest("hex");
const q = {
  scope,
  approved: true,
  allowFull: true,
  fixedTerms: true,
  ready: 0,
  until: 60,
  ceiling: "101000",
  maxAge: 60,
  revision: 7,
  pin,
  localId: "desk",
  fee: "12000",
  threshold: "100000",
  basis: "after",
  exclude: ["A", "B"],
};
const follow = (change = {}, t = 0, state = {}) =>
  Agent.follow(pack.reduced, { ...q, ...change }, t, state);
const pair = (task, t) => ({
  ...scope,
  forTask: task,
  id: task.id,
  revision: 7,
  available: true,
  applied: true,
  quantity: 1,
  observedAt: t,
  price: "110000",
  plainExtra: "0",
  plainTotal: "110000",
  discount: task.amount,
  extra: String(Number(task.amount) + Number(task.total) - 110000),
  total: task.total,
});
test("all 7442 wake and delivery combinations, including the exact reserve boundary", () => {
  let gained = 0;
  for (const fee of ["12000", "3000"])
    for (let wake = 0; wake <= 60; wake++)
      for (let arrival = 0; arrival <= 60; arrival++) {
        const res = Clear.demo({ wake, arrival, fee });
        const pick = (at) =>
          at >= 55
            ? null
            : fee === "12000"
              ? { id: "D", total: "100000", at }
              : { id: "C", total: "97000", at };
        assert.deepEqual(res.before, pick(Math.max(wake, arrival)));
        assert.deepEqual(res.after, pick(fee === "12000" ? wake : Math.max(wake, arrival)));
        if (res.after && !res.before) gained++;
      }
  assert.equal(gained, 330);
});
test("the local winner survives a concurrent arrival and closes once", () => {
  const w = follow();
  assert.equal(w.inspect(52).bound, "105000");
  const task = w.issue(52);
  assert.equal(task.id, "D");
  assert.ok(w.arrive(pack.full, 53));
  assert.equal(w.arrive(pack.full, 53), false);
  assert.equal(w.accepts(task, { ...pair(task, 53), extra: "12000" }, 53), false);
  assert.equal(w.accepts(task, pair(task, 53), 53), true);
  assert.equal(w.accepts(task, pair(task, 53), 53), false);
  assert.equal(w.issue(54), null);
  const saved = w.checkpoint();
  assert.equal(follow({}, 54, { saved }).plan(54), null);
});
test("late data cannot reopen a cancelled, expired, or unauthorized request", () => {
  const low = { fee: "3000" };
  const w = follow(low);
  assert.equal(w.inspect(52).state, "unknown");
  assert.equal(w.issue(52), null);
  assert.equal(w.arrive(pack.full, 55), true);
  assert.equal(w.issue(55), null);
  w.stop();
  assert.equal(w.arrive(pack.full, 56), false);
  const waiting = follow({ ...low, allowFull: false });
  assert.equal(waiting.arrive(pack.full, 52), false);
  assert.equal(waiting.issue(53), null);
  const stale = follow({ ...low, maxAge: 51 });
  assert.equal(stale.arrive(pack.full, 52), false);
  assert.equal(stale.issue(52), null);
  const ended = follow();
  const task = ended.issue(54);
  assert.equal(ended.accepts(task, pair(task, 55), 55), false);
  ended.stop();
  assert.equal(ended.plan(55), null);
});
test("resume with matching files only, checkpoints cannot import a pending quote", () => {
  const low = { fee: "3000" };
  const w = follow(low);
  assert.throws(() => w.arrive(pack.full.replace("16000", "15500"), 51));
  assert.equal(w.issue(51), null);
  const saved = JSON.parse(JSON.stringify(w.checkpoint()));
  assert.throws(() => follow(low, 50, { saved }));
  assert.throws(() => follow({}, 52, { saved }));
  assert.throws(() => follow(low, 52, { saved: { ...saved, state: [51, true, null, false] } }));
  const next = follow(low, 52, { saved });
  assert.equal(next.arrive(pack.full, 52), true);
  const task = next.issue(52);
  assert.equal(task.id, "C");
  const loaded = next.checkpoint();
  assert.throws(() => follow(low, 52, { saved: loaded }));
  const resumed = follow(low, 52, { saved: loaded, full: pack.full });
  assert.equal(resumed.issue(52), null);
  assert.equal(resumed.accepts(task, pair(task, 53), 53), false);
  assert.equal(resumed.issue(53).id, "C");
  assert.throws(() => resumed.issue(52));
});
test("changing terms, unavailable scopes, ties, exact and future uncertainty", () => {
  const w = follow({ threshold: "94000" });
  assert.equal(w.inspect(0).state, "unknown");
  assert.equal(w.arrive(pack.full, 5), true);
  assert.equal(w.issue(5).id, "C");
  for (const change of [
    { fixedTerms: false },
    { approved: false },
    { revision: 8 },
    { pin: "x" },
    { scope: { ...scope, currency: "EUR" } },
  ])
    assert.throws(() => follow(change));
  // B and D can both cost 100000. B precedes D. Change the visible D alias to sort before B instead.
  const run = (r) => Clear.compile(info, Split.retain(info, r), r.length, { ...q, fee: "7000" });
  assert.equal(run(rows).current(0).state, "unknown");
  assert.equal(run(rows.map((o) => (o.id === "D" ? { ...o, id: "AA" } : o))).current(0).id, "AA");
  assert.equal(run(rows.map((o) => (o.id === "B" ? { ...o, end: 58 } : o))).current(0).id, "D");
  const later = rows.map((o) => (o.id < "D" ? { ...o, start: 20 } : o));
  const partial = Clear.compile(info, Split.retain(info, later), later.length, { ...q, fee: "3000" });
  assert.equal(partial.current(19).state, "ready");
  assert.equal(partial.current(20).state, "unknown");
  assert.equal(partial.next(20), null);
});
test("merchant audit defaults to full, tests exact recovery boundary, exposes no identifier", () => {
  const small = Seller.demo();
  assert.equal(small.sizes.gzip.recommendation, "full");
  const root = path.resolve(__dirname, "../examples/twin/");
  const settings = JSON.parse(fs.readFileSync(path.join(root, "clearwin.json")));
  const [header, first] = fs.readFileSync(path.join(root, "relaytime.tsv"), "utf8").split("\n");
  const tsv =
    [
      header,
      ...Array.from({ length: 240 }, (_, i) => first.replace("\tA\t", "\tPRIVATE" + i + "\t")),
    ].join("\n") + "\n";
  const run = (extraPer10000) => Seller.audit({ ...settings, extraPer10000 }, tsv);
  const a = run(null);
  assert.equal(a.kept, 2);
  assert.ok(!JSON.stringify(a).includes("PRIVATE"));
  for (const encoding of ["identity", "gzip"]) {
    const { maxExtraPer10000: m, recommendation } = a.sizes[encoding];
    assert.equal(recommendation, "full");
    assert.ok(m > 0 && m < 10000);
    assert.equal(run(m).sizes[encoding].recommendation, "bands");
    assert.equal(run(m + 1).sizes[encoding].recommendation, "full");
  }
  for (const x of [-1, 10001, "1", 0.1]) assert.throws(() => run(x));
  assert.throws(() => Seller.audit({ ...settings, approved: false }, tsv));
  assert.throws(() => Seller.audit({ ...settings, email: "private" }, tsv));
  assert.throws(() => Seller.audit(settings, tsv.replace("LAMP", "OTHER")));
});
// Compare all asserted winners and all 'none' proofs to an independent full scan.
test("every certified decision matches full prices at every tick across varied schedules", () => {
  let seed = 9317,
    ready = 0,
    unknown = 0,
    none = 0;
  const draw = (n) => (seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) % n;
  for (let i = 0; i < 1200; i++) {
    const reserve = draw(4);
    const src = { ...info, reserve };
    const offers = Array.from({ length: 5 + draw(35) }, (_, j) => {
      const start = draw(18);
      return { id: "p" + j, start, end: start + 1 + draw(13), amount: String((1 + draw(22)) * 1000) };
    });
    const fee = draw(23) * 1000,
      cap = 90000 + draw(25) * 1000,
      threshold = i % 8 === 0 ? 94000 : 100000;
    const exclude = offers.filter(() => draw(5) < 2).map((r) => r.id);
    const basis = i % 3 ? "after" : "before";
    const request = {
      ...q,
      fee: String(fee),
      threshold: String(threshold),
      ceiling: String(cap),
      basis,
      exclude,
      until: 30,
    };
    const short = Clear.compile(src, Split.retain(src, offers), offers.length, request);
    const full = Clear.compile(src, offers, offers.length, request);
    function total(r) {
      const net = 110000 - Number(r.amount);
      return net + (net < threshold && basis === "after" ? fee : 0);
    }
    let predicted = null;
    for (let t = 29; t >= 0; t--) {
      const eligible = offers.filter(
        (r) =>
          !exclude.includes(r.id) &&
          t >= r.start &&
          t + reserve < Math.min(30, r.end) &&
          total(r) < 110000 &&
          total(r) <= cap,
      );
      eligible.sort((a, b) => total(a) - total(b) || b.end - a.end || (a.id < b.id ? -1 : 1));
      const best = eligible[0];
      assert.equal(full.current(t)?.id, best?.id);
      const maybe = short.current(t);
      if (maybe?.state === "unknown") unknown++;
      else {
        assert.equal(maybe?.id, best?.id);
        if (best) {
          ready++;
          assert.equal(maybe.total, String(total(best)));
          predicted = {
            at: t,
            id: best.id,
            total: maybe.total,
            amount: best.amount,
            expires: best.end,
          };
        } else none++;
      }
      assert.deepEqual(short.next(t), predicted);
    }
  }
  assert.ok(ready > 100 && unknown > 100 && none > 100);
});
