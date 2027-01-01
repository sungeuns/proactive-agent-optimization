"use strict";
const test = require("node:test"),
  assert = require("node:assert/strict");
const Relay = require("../tools/relaytime.js"),
  wire = require("../tools/relaytime_agent.cjs");
const { readFileSync } = require("node:fs");
const scope = { store: "demo", country: "KR", currency: "KRW", product: "LAMP", reserve: 5 };
const terms = {
  currency: "KRW",
  price: "101000",
  threshold: "100000",
  fee: "3000",
  basis: "after",
  reserve: 5,
};
const info = { ...scope, ...terms, observedAt: 0, revision: 1 };
const offers = [
  { id: "A", amount: "2000", start: 0, end: 90 },
  { id: "B", amount: "1000", start: 10, end: 50 },
  { id: "C", amount: "5000", start: 35, end: 65 },
  { id: "D", amount: "4000", start: 65, end: 90 },
];
const text = Relay.publish(info, offers, true, true),
  table = Relay.read(text, scope);
const request = (ready, ceiling = "100000", exclude) => ({ ready, until: 90, ceiling, exclude });
test("earliest private check, later benefit, one previously used coupon and exclusive reserve", () => {
  assert.equal(table.plain, "101000");
  assert.deepEqual(
    table.windows.map((x) => [x.start, x.end, x.id]),
    [
      [10, 35, "B"],
      [35, 60, "C"],
      [65, 85, "D"],
    ],
  );
  assert.equal(table.next(request(25, "99000")).at, 35);
  assert.equal(table.next(request(35)).id, "C");
  assert.equal(table.next(request(35, "100000", "c")).id, "B");
  assert.equal(table.next(request(45, "100000", "C")).at, 65);
  assert.equal(table.next(request(60, "99000")), null);
  assert.equal(table.next(request(85)), null);
  assert.equal(table.next({ ...request(25), until: 30 }), null);
  assert.equal(table.next({ ...request(25), until: 31 }).at, 25);
  assert.throws(() => Relay.compile({ ...terms, offers }).next(request(25, "100000", "B")));
  assert.throws(() => {
    table.windows[0].end = 0;
  });
  assert.throws(() => {
    table.info.revision = 4;
  });
  assert.deepEqual(wire.demo(), {
    form: "offers",
    plans: [
      [25, "B", "100000"],
      [35, "C", "99000"],
      [35, "B", "100000"],
    ],
    accepted: true,
    duplicate: false,
    withdrawn: true,
    replay: false,
  });
});
test("independent second-by-second enumeration including one blocked public ID", () => {
  let cases = 0;
  for (let j = 1; j <= 80; j++) {
    const before = j % 2 === 0,
      reserve = j % 4;
    const rows = Array.from({ length: (j % 13) + 1 }, (_, i) => ({
      id: "x" + i,
      amount: String((((i * 31 + j * 7) % 6) + 1) * 1000),
      start: (i * i + j) % 11,
      end: 12 + ((i * 7 + j) % 8),
    }));
    const data = { ...info, reserve, basis: before ? "before" : "after" };
    const next = Relay.read(Relay.publish(data, rows, true, true), { ...scope, reserve }).next;
    for (let ready = 0; ready <= 20; ready++)
      for (const cap of [95000, 98000, 99000, 100000, 102000])
        for (const exclude of [undefined, rows[0].id, rows.at(-1).id]) {
          const until = 14 + (j % 9);
          let oracle = null;
          for (let t = ready; t + reserve < until && !oracle; t++) {
            let best = null;
            for (const r of rows) {
              const net = 101000 - Number(r.amount),
                total = net + (before || net >= 100000 ? 0 : 3000);
              if (
                r.id === exclude ||
                r.start > t ||
                t + reserve >= r.end ||
                total > cap ||
                total >= 101000
              )
                continue;
              if (
                !best ||
                total < best.total ||
                (total === best.total &&
                  (r.end > best.expires || (r.end === best.expires && r.id < best.id)))
              )
                best = { at: t, total, expires: r.end, id: r.id, amount: r.amount };
            }
            if (best) oracle = { ...best, total: String(best.total) };
          }
          assert.deepEqual(next({ ready, until, ceiling: String(cap), exclude }), oracle);
          cases++;
        }
  }
  assert.equal(cases, 25200);
});
test("reject inconsistent intervals, duplicate keys, invalid currency, unknown scope and hidden fields", () => {
  const invalid = (change) => {
    const v = JSON.parse(text);
    change(v);
    assert.throws(() => Relay.read(JSON.stringify(v), scope));
  };
  invalid((v) => (v.second = []));
  invalid((v) => v.second[0][1]++);
  invalid((v) => v.slots[0][1]--);
  invalid((v) => (v.slots[0][4] = 20));
  invalid((v) => (v.slots[1][3] = "500"));
  invalid((v) => v.slots.push(v.slots[0]));
  invalid((v) => (v.slots[1][1] = 40));
  invalid((v) => (v.info.ceiling = "99999"));
  invalid((v) => (v.info.product = "OTHER"));
  invalid((v) => (v.info.currency = "USD"));
  invalid((v) => (v.info.country = "JP"));
  invalid((v) => (v.info.reserve = 0));
  assert.throws(() => Relay.read(text.replace('"version":1', '"version":2,"version":1'), scope));
  assert.throws(() => Relay.publish(info, offers, false, true));
  for (const delta of [
    { id: "A" },
    { id: "a" },
    { code: "one" },
    { start: 51 },
    { end: 0 },
    { amount: "500000" },
    { amount: "1.01" },
    { id: "=SECRET" },
  ]) {
    assert.throws(() => Relay.publish(info, [offers[0], { ...offers[1], ...delta }], true));
  }
  const before = Relay.compile({ ...terms, offers, basis: "before" });
  assert.equal(before.next(request(0)).id, "A");
});
const user = { scope, approved: true, ready: 25, until: 90, maxAge: 90, ceiling: "100000" };
function setup() {
  const w = Relay.watch(user);
  w.load(table, 0);
  const task = w.issue(25);
  const pair = {
    ...scope,
    forTask: task,
    quantity: 1,
    id: "B",
    applied: true,
    available: true,
    revision: 1,
    observedAt: 26,
    price: "101000",
    plainExtra: "0",
    plainTotal: "101000",
    discount: "1000",
    extra: "0",
    total: "100000",
  };
  return { w, task, pair };
}
test("two owners cannot cross-accept guest receipts and one request can pass only once", () => {
  const { w, task, pair } = setup(),
    other = setup();
  assert.equal(w.issue(25), null);
  assert.equal(w.accepts(task, other.pair, 26), false);
  assert.equal(other.w.accepts(task, pair, 26), false);
  for (const [k, value] of Object.entries({
    store: "other",
    product: "other",
    country: "JP",
    currency: "USD",
    discount: "2000",
    id: "C",
    price: "102000",
    plainTotal: "100000",
    plainExtra: "30",
    extra: "3000",
    total: "99000",
    quantity: 2,
    available: false,
    applied: false,
    revision: 2,
    observedAt: 24,
  })) {
    assert.equal(w.accepts(task, { ...pair, [k]: value }, 26), false, k);
  }
  assert.equal(w.accepts(task, pair, 26), true);
  assert.equal(w.accepts(task, pair, 26), false);
  assert.equal(w.issue(27), null);
  assert.equal(other.w.accepts(other.task, other.pair, 50), false);
});
test("withdrawal, conflicting revision, stale snapshot and revocation invalidate pending checks", () => {
  for (const kind of ["withdraw", "conflict", "revoke"]) {
    const { w, task, pair } = setup();
    if (kind === "revoke") w.stop();
    else
      assert.equal(
        w.load(
          Relay.read(
            Relay.publish(
              { ...info, observedAt: 26, revision: kind === "withdraw" ? 2 : 1 },
              [],
              true,
              true,
            ),
            scope,
          ),
          26,
        ),
        kind === "withdraw",
      );
    assert.equal(w.accepts(task, pair, 27), false);
    assert.equal(w.load(table, 28), false);
    assert.equal(w.plan(30), null);
  }
  const w = Relay.watch({ ...user, maxAge: 3 });
  assert.equal(w.load(table, 0), true);
  assert.equal(w.plan(0), null);
  assert.equal(w.issue(25), null);
  assert.throws(() => w.load(table, 20));
  assert.throws(() => Relay.watch({ ...user, approved: false }));
  assert.throws(() => Relay.watch({ ...user, exclude: ["A", "C"] }));
  assert.throws(() =>
    Relay.watch({ ...user, exclude: "C" }).load(
      Relay.read(Relay.publish(info, offers, true), scope),
      0,
    ),
  );
});
test("seller TSV uses intersection, exact product, explicit offset and only public projection", () => {
  const raw = readFileSync(
    require("node:path").join(__dirname, "../examples/twin/relaytime.tsv"),
    "utf8",
  );
  const a = wire.promotions(raw, info, true);
  assert.equal(a.length, 4);
  const lines = raw.trimEnd().split("\n"),
    parts = lines[1].split("\t");
  parts[5] = "2026-12-27T01:00:15Z/2026-12-27T01:00:40Z";
  const narrowed = wire.promotions(lines[0] + "\n" + parts.join("\t"), info, true);
  assert.equal(narrowed[0].start, a[0].start + 15);
  assert.equal(narrowed[0].end, a[0].start + 40);
  for (const invalid of [
    raw.replace("LAMP", "X"),
    raw.replace("money_off\t", "percent_off\t"),
    raw.replace(" KRW", " USD"),
    raw.replace("+09:00", ""),
    raw.replace("item_id", "private_code"),
    raw.replace("\tB\t", "\ta\t"),
    raw.replace("10:00:00", "11:00:00"),
  ]) {
    assert.throws(() => wire.promotions(invalid, info, true));
  }
  assert.throws(() => wire.promotions(raw, info, false));
});
test("pick smaller public representation, retain fallback, cents and strings past 2^53", () => {
  const dense = Array.from({ length: 500 }, (_, i) => ({ ...offers[2], id: "K" + i }));
  for (const encoding of ["gzip", "identity"]) {
    const delivered = wire.pack(info, dense, true, encoding);
    assert.equal(delivered.form, "slots");
    assert.ok(delivered.slotBytes < delivered.fullBytes);
    assert.equal(wire.receive(delivered.text, scope).next(request(35, "99000", "K0")).id, "K1");
  }
  const a = Relay.compile({
    ...terms,
    currency: "MYR",
    price: "999999999999999.98",
    fee: "0.02",
    threshold: "999999999999999.97",
    offers: [{ ...offers[0], amount: "0.01" }],
  });
  assert.equal(a.next(request(3, "999999999999999.97")).total, "999999999999999.97");
});
test("checkpoint stays local, resumes from same publication and rejects cancelled or already settled carts", () => {
  const config = { ...user, localId: "owner1" };
  const first = Relay.watch(config);
  first.load(table, 0);
  const task = first.issue(25);
  const saved = JSON.parse(JSON.stringify(first.checkpoint()));
  assert.ok(!JSON.stringify(saved).includes("owner1"));
  for (const delta of [{ localId: "owner2" }, { maxAge: 60 }, { ceiling: "99000" }, { exclude: "A" }])
    assert.throws(() => Relay.watch({ ...config, ...delta }, saved, table));
  assert.throws(() =>
    Relay.watch(
      config,
      saved,
      Relay.read(Relay.publish({ ...info, revision: 2 }, [], true, true), scope),
    ),
  );
  assert.throws(() => Relay.watch(config, { ...saved, state: [25, 0, 1, true, null, null] }, table));
  const restarted = Relay.watch(config, saved, Relay.read(text, scope));
  assert.equal(restarted.issue(25), null);
  const { pair } = setup();
  assert.equal(restarted.accepts(task, { ...pair, forTask: task }, 26), false);
  const again = restarted.issue(26);
  assert.equal(restarted.accepts(again, { ...pair, forTask: again }, 26), true);
  const done = Relay.watch(config, restarted.checkpoint());
  assert.equal(done.load(table, 27), false);
  assert.equal(done.issue(28), null);
  const cancelled = Relay.watch(config, saved, table);
  const empty = Relay.read(
    Relay.publish({ ...info, revision: 2, observedAt: 26 }, [], true, true),
    scope,
  );
  assert.equal(cancelled.load(empty, 26), true);
  const back = Relay.watch(config, cancelled.checkpoint(), empty);
  assert.equal(back.load(table, 27), false);
  assert.equal(back.issue(27), null);
});
