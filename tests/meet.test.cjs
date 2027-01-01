"use strict";
const assert = require("node:assert/strict"),
  test = require("node:test"),
  A = require("../tools/aisle.js"),
  C = require("../tools/carry.js"),
  M = require("../tools/meet.js"),
  W = require("../tools/when.js"),
  { subscribe, book } = require("../tools/carry_agent.cjs");
const scope = { store: "merchant", country: "KR", currency: "KRW", edition: "one" };
const created = 1800000000,
  t = (n) => created + 60 * n;
const slots = [1, 2, 3, 4, 5].map(t),
  windows = [
    ["X", t(1), t(3)],
    ["Y", t(3), t(6)],
  ],
  benefits = [
    [t(2), t(3)],
    [t(4), t(6)],
  ];
const notice = W.publish({ scope, created, windows, approved: true });
const text = M.publish({ notice, benefits, approved: true });
const grant = {
  scope,
  created,
  slots,
  slack: 5,
  calendarApproved: true,
  approved: true,
  index: 0,
  parts: 1,
  localId: "demo",
  registeredAt: created,
  registeredStep: created,
  until: t(7),
  reserve: 5,
  maxAge: 60,
  maxReads: 2,
  maxMessages: 5,
  items: ["X", "Y"].map((item) => ({ item, price: "110", ceiling: "100", approved: true })),
};
const spec = (n, x = "110", y = "110") =>
  A.create({
    scope,
    parts: 1,
    approved: true,
    observedAt: t(n),
    validUntil: t(n + 1),
    step: t(n),
    prices: [
      ["X", x],
      ["Y", y],
    ],
  });
const fixed = spec(0),
  one = spec(1, "90"),
  two = spec(2, "91"),
  four = spec(4, "110", "93");
const packet = (history, kind = "below") =>
  C.issue(history, { kind, approved: true }).packets[0]?.text;
function quote(task, now) {
  return {
    ...scope,
    forTask: task,
    item: task.item,
    price: task.price,
    step: task.step,
    quantity: 1,
    available: true,
    observedAt: now,
    extra: "1",
    total: String(+task.price + 1),
  };
}
test("All nonempty shipping calendars preserve maximum coverage, including fragmented offers", () => {
  const digits = [1, 2, 3, 4, 5];
  const ranges = [
    ["X", 1, 3],
    ["Y", 2, 6],
    ["Z", 5, 6],
    ["W", 3, 5],
  ];
  for (let bits = 1; bits < 32; bits++)
    for (const budget of [0, 1, 2, 3]) {
      const available = digits.filter((d) => (bits >> (d - 1)) & 1);
      const p = M.plan({
        slots: digits,
        windows: ranges,
        benefits: available.map((d) => [d, d + 1]),
        budget,
      });
      const all = Array.from({ length: 32 }, (_, i) =>
        available.filter((d) => (i >> (d - 1)) & 1),
      ).filter((days) => days.length <= budget);
      const scores = all.map(
        (days) => ranges.filter(([, l, h]) => days.some((d) => l <= d && d < h)).length,
      );
      assert.equal(p.covered.length, Math.max(...scores));
      assert(p.times.every((t) => available.includes(t)));
    }
  assert.deepEqual(
    M.plan({ slots: [1, 2], windows: ranges, budget: 1, reserve: 1, benefits: [[1, 2]] }).times,
    [],
  );
});
test("A seller's extra interval cannot add tracking consent or other market data", () => {
  for (const interval of [
    [],
    [[t(3), t(2)]],
    [
      [t(1), t(3)],
      [t(2), t(4)],
    ],
    [[t(0), t(2)]],
    [[t(1), t(1) + 61 * 86400]],
  ])
    assert.throws(() => M.publish({ notice, benefits: interval, approved: true }));
  assert.throws(() => M.publish({ notice, benefits, approved: false }));
  for (const tweak of [
    { calendarApproved: false },
    { approved: false },
    { items: [] },
    { scope: { ...scope, edition: "two" } },
    { slack: 60 },
    { registeredAt: created + 2 },
    { created: created - 1 },
  ])
    assert.throws(() => book(text, { ...grant, ...tweak }));
  for (const malformed of [
    notice,
    text + " ",
    text.replace("meet-1", "meet-2"),
    text.replace('"benefits"', '"private":1,"benefits"'),
  ])
    assert.throws(() => book(malformed, grant));
});
test("A real timestamp alarm triggers once, can skip late delivery and validates a new quote", () => {
  const a = book(text, grant);
  assert.equal(a.wake(t(1)).next, t(2));
  assert.equal(a.receive(packet([fixed, one]), t(2)).state, "reserved");
  const { request, next } = a.wake(t(2) + 1);
  assert.equal(next, t(4));
  assert.equal(a.wake(t(2) + 1).state, "wait");
  const [task] = a.refresh(request, two, t(2) + 2).tasks;
  assert(!a.accepts(task, { ...quote(task, t(2) + 3), total: "101" }, t(2) + 3));
  assert(a.accepts(task, quote(task, t(2) + 4), t(2) + 4));
  const b = book(text, grant, JSON.parse(JSON.stringify(a.checkpoint())));
  assert.equal(b.wake(t(3)).next, t(4));
  assert.equal(b.status().active, 1);
  const req = b.wake(t(4) + 5);
  assert.equal(req.next, null);
  const [last] = b.refresh(req.request, four, t(4) + 6).tasks;
  assert(b.accepts(last, quote(last, t(4) + 7), t(4) + 7));
  assert.equal(b.wake(t(5)).state, "closed");
  assert.equal(b.status().reads, 2);
});
test("An absent signal never forces an early debit, missed timers cannot cause a burst or restart twice", () => {
  const a = book(text, { ...grant, maxMessages: 0 });
  assert.equal(a.wake(t(2) + 6).next, t(4));
  assert.equal(a.status().reads, 0);
  const { request } = a.wake(t(4));
  const saved = a.checkpoint(),
    b = book(text, { ...grant, maxMessages: 0 }, saved);
  assert.equal(b.wake(t(4) + 1).state, "wait");
  assert.equal(b.refresh(request, four, t(4) + 2).state, "closed");
  assert.equal(b.status().reads, 1);
  assert.throws(() => book(text, { ...grant, maxMessages: 0, slack: 6 }, saved));
  assert.throws(() => a.refresh(request, two, t(4) + 1));
  assert.equal(a.refresh(request, four, t(4) + 2).state, "closed");
  assert.throws(() => b.wake(t(3)));
});
test("A current price replaces a timer but a price-free signal still needs a fresh read", () => {
  for (const kind of ["group", "below", "refresh"]) {
    const a = book(text, grant);
    const q = a.receive(packet([fixed, two], kind), t(2));
    const d = a.wake(t(2) + 1);
    if (kind === "refresh") {
      assert.equal(q.state, "reserved");
      assert.equal(d.state, "refresh");
      assert.equal(a.refresh(d.request, two, t(2) + 2).tasks[0].price, "91");
    } else {
      assert.equal(q.state, "check");
      assert.equal(d.state, "wait");
      assert.equal(a.status().reads, 0);
    }
    a.stop();
    assert.equal(a.wake(t(4)).state, "closed");
  }
});
test("A later trusted round invalidates old quotes and a reserved check survives earlier debits", () => {
  const a = subscribe({ ...grant, schedule: { approved: true, steps: [t(4)], useFree: true } });
  const d = a.receive(packet([fixed, one]), t(2));
  const [old] = a.refresh(d.request, two, t(2)).tasks;
  a.advance(t(3), t(2) + 1);
  assert(!a.accepts(old, quote(old, t(2) + 2), t(2) + 2));
  assert.equal(a.receive(packet([fixed, spec(3, "95")]), t(4)).state, "reserved");
  const next = a.advance(t(4), t(4));
  assert.equal(a.refresh(next.request, four, t(4)).tasks[0].item, "Y");
  assert.equal(a.status().reads, 2);
  for (const schedule of [
    { approved: true, steps: [] },
    { approved: false, steps: [t(1)] },
    { approved: true, steps: [t(1), t(1)] },
  ])
    assert.throws(() => subscribe({ ...grant, schedule }));
});
test("First reduction of a different SKU can recover a missed prior price, maintaining wire compatibility", () => {
  const current = spec(2, "95", "94");
  assert.equal(packet([fixed, one, two], "onceBelow"), undefined);
  const found = packet([fixed, one, current], "onceBelow");
  assert.deepEqual(C.read(found, grant).prices, [
    ["X", "95"],
    ["Y", "94"],
  ]);
  assert.equal(found, packet([fixed, one, current], "below"));
  assert.equal(C.read(packet([fixed, one, current], "once"), grant).prices.length, 1);
});
test("Every reported group maximum matches the encoded wire size and the read fallback", () => {
  const prices = Array.from({ length: 1200 }, (_, i) => ["SKU" + i, "100"]);
  const input = (n, amount, parts) =>
    A.create({
      approved: true,
      scope,
      step: t(n),
      observedAt: t(n),
      validUntil: t(n + 1),
      parts,
      prices: prices.map(([k]) => [k, amount]),
    });
  const info = C.fit(input(1, "100", 1));
  assert.ok(info.first > 1);
  assert.throws(() => C.fit(input(1, "100", 1), 0));
  assert.equal(C.fit(two).first, null);
  for (const { parts, peak, smallest, over } of info.rows) {
    const last = input(1, "100", parts);
    const rows = last
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
    assert.equal(
      peak,
      Math.max(...rows.map((r) => Buffer.byteLength(JSON.stringify(["carry-1", "group", r])))),
    );
    assert.equal(smallest, Math.min(...rows.map((r) => r[10].length)));
    const sent = C.issue([input(0, "110", parts), last], { approved: true, kind: "group" });
    assert.equal(over, sent.packets.filter((x) => x.kind === "refresh").length);
  }
});
test("A late packet during a reserved lookup cannot cancel that already debited read", () => {
  const a = book(text, grant);
  const { request } = a.wake(t(2));
  assert.equal(a.receive(packet([fixed, one]), t(2) + 1).state, "old");
  const [task] = a.refresh(request, two, t(2) + 2).tasks;
  assert.equal(task.price, "91");
  assert.equal(a.status().reads, 1);
  assert(a.accepts(task, quote(task, t(2) + 3), t(2) + 3));
  assert.equal(a.refresh(request, two, t(2) + 4).state, "closed");
});
