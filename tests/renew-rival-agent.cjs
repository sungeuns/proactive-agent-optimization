"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const kit = path.basename(__filename) === "check.cjs";
const base = kit ? __dirname : path.join(__dirname, "../tools");
const rival = require(path.join(base, "offerwatch_renew_rival.js"));
const clock = require(path.join(base, "offerwatch_renew_rival_anchor.js"));
const review = require(path.join(base, "offerwatch_renew_rival_audit.js"));
const market = require(path.join(base, "offerwatch_renew_rival_windows.js"));
const pair = fs.readFileSync(
  path.join(__dirname, kit ? "pair.csv" : "../examples/renew-rival/pair.csv"),
  "utf8",
);
const options = {
  approved: "A:MUG1,B:CUP2",
  cap: 100000,
  start: 2000,
  end: 10000,
  minimum: 1000,
  skew: 0,
  mode: "return",
};
const compare = (csv, changes = {}) =>
  review.compare(csv, { ...options, ...changes }).result;
const result = compare(pair);
const doc = market.publish(pair, options);
assert.deepEqual(doc.peaks, [[6800, 101000]]);
assert.deepEqual(
  doc,
  market.publish(pair, { ...options, cap: 1, start: 2222 }),
);
const cert = (p, change = {}) =>
  market.qualifies(p, { ...options, ...change }, 99000, [99000, 100000]);
assert(cert(doc));
assert(!cert(doc, { cap: 101000 }));
assert(!cert(doc, { start: 5801 }));
assert(cert(doc, { start: 5800 }));
for (const change of [
  { approved: "A:MUG1,B:CUP8" },
  { end: 11000 },
  { skew: 1 },
  { minimum: 900 },
  { now: [99001, 100000] },
  { peaks: [[10001, 101000]] },
  {
    peaks: [
      [6800, 101000],
      [6900, 101000],
    ],
  },
  { peaks: [[6800, 99000]] },
  {
    peaks: [
      [6800, 101000],
      [6799, 100000],
    ],
  },
  { peaks: [[6800, "101000"]] },
])
  assert.throws(() => cert({ ...doc, ...change }), TypeError);
assert.deepEqual(result, {
  status: "candidate",
  returned: true,
  improved: false,
  windows: [[5100, 6800]],
  previous: 99000,
  best: 99000,
  store: "A",
});
assert.deepEqual(compare("\ufeff" + pair.replace(/\n/g, "\r\n")), result);
assert.deepEqual(compare(pair, { approved: "B:CUP2,A:MUG1" }), result);
assert.equal(compare(pair, { minimum: 1700 }).status, "candidate");
assert.equal(compare(pair, { minimum: 1701 }).status, "quiet");
assert.deepEqual(compare(pair, { skew: 350 }).windows, [[5450, 6450]]);
assert.equal(compare(pair, { skew: 351 }).status, "unproved");
assert.equal(compare(pair, { mode: "better" }).status, "quiet");
const handoff = pair.replaceAll("5100", "7100");
const cheaper = handoff.replace("8300,11000,100000", "8300,11000,98000");
assert.equal(compare(handoff).status, "quiet");
for (const mode of ["better", "either", "return"]) {
  const d = compare(cheaper, { mode });
  assert.equal(d.status, mode === "return" ? "quiet" : "candidate");
  assert(!d.returned && d.improved);
  assert.equal(d.store, "B");
}
for (const [changes, expected] of [
  [{ approved: "A:MUG1,B:CUP2,C:PLATE" }, "missing"],
  [{ start: 999 }, "missing"],
  [{ end: 11000 }, "missing"],
  [{ start: 5100 }, "notEnrolled"],
  [{ end: 6799 }, "over"],
]) {
  const d = compare(pair, changes);
  assert.equal(d.status, expected);
  assert.equal(d.returned, false);
  assert.equal(d.improved, false);
}
for (const changes of [
  { cap: 0 },
  { cap: 1e9 + 1 },
  { minimum: 0 },
  { skew: -1 },
  { skew: 86400001 },
  { start: 10000 },
  { end: Infinity },
  { mode: "peak" },
  { approved: "A:MUG1" },
  { approved: "A:MUG1,A:CUP2" },
  { approved: "A:MUG1,B:OTHER" },
  { approved: "A:MUG1,B:<b>" },
  { approved: Array.from({ length: 17 }, (_, i) => i + ":X").join(",") },
])
  assert.throws(() => compare(pair, changes), TypeError);
for (const csv of [
  "",
  pair.repeat(2),
  pair.replace("MUG1", "CUP2"),
  pair.replace("99000", "=1"),
  pair.replace("99000", "099000"),
  pair.replace("99000", "1e5"),
  pair.replace("99000", "1000000001"),
  pair.replace("3600,6800", "3599,6800"),
  pair.replace("3600,6800", "3600,3600"),
  pair.replace("99000", "99000,extra"),
  pair.replace("A,MUG1", "C,MUG1"),
  "x".repeat(1000001),
])
  assert.throws(() => compare(csv), TypeError);

// Exhaustively enumerate two shops and four interior ticks. The reference
// scans discrete states directly, without using interval intersection.
const small = { approved: "A:X,B:Y", start: 1, end: 6, cap: 10 };
let checked = 0;
for (let word = 0; word < 3 ** 8; word++) {
  const lines = [review.header];
  const known = [],
    possible = [];
  let n = word;
  for (let t = 1; t <= 6; t++) {
    const states = ["A,X", "B,Y"].map((key) => {
      let price = 10;
      if (t !== 1 && t !== 6) {
        price = [0, 10, 11][n % 3];
        n = Math.floor(n / 3);
      }
      if (price) lines.push([key, t, t + 1, price].join(","));
      return price;
    });
    known.push(states.every((x) => x > 10));
    possible.push(!states.includes(10));
  }
  for (const minimum of [1, 2]) {
    const expected = [];
    let maybe = false;
    for (let i = 0; i < 6; i++) {
      if (possible[i] && (minimum === 1 || possible[i + 1])) maybe = true;
      if (!known[i] || known[i - 1]) continue;
      let j = i;
      while (known[j]) j++;
      if (j - i >= minimum) expected.push([i + 1, j + 1]);
    }
    const d = compare(lines.join("\n"), { ...small, minimum });
    const o = { ...options, ...small, minimum };
    const pub = market.publish(lines.join("\n"), o);
    assert.equal(market.qualifies(pub, o, 10, [10, 10]), expected.length > 0);
    assert.deepEqual(d.windows, expected);
    assert.equal(
      d.status,
      expected.length ? "candidate" : maybe ? "unproved" : "quiet",
    );
    checked++;
  }
}
const high = [
  [1000, 1100, 11],
  [1100, 1200, 12],
];
assert.deepEqual(rival.overlap([high, high, high], 10, 1001, 100, 50), [
  [1050, 1150],
]);
assert.deepEqual(rival.overlap([high, high, []], 10, 1001, 100, 50), []);
assert.deepEqual(rival.overlap([high, high], 10, 1101), []);
for (const panel of [
  [
    [1, 5, 11],
    [4, 6, 11],
  ],
  [[1, 2, 1.2]],
  [[1, 2, 11, 1]],
  Array(513).fill([1, 2, 11]),
]) {
  assert.throws(() => rival.overlap([high, panel], 10, 1), TypeError);
}

const local = { rev: 1, cap: 100000, after: 1000, allowed: true, seen: false };
const offers = ["A", "B"].map((shop, i) => ({
  shop,
  sku: "OW-" + shop,
  stamp: 1,
  due: 11000,
  shipping: 4000,
  unit: 96000 - i * 1000,
  periods: [[i ? 1750 : 2250, i ? 2150 : 2650, 101000]],
}));
const quotes = offers.map((p, i) => ({
  rev: 1,
  shop: p.shop,
  sku: p.sku,
  currency: "KRW",
  quantity: 1,
  zone: "04524",
  until: p.due,
  status: 201,
  unit: p.unit,
  shipping: p.shipping,
  fee: 0,
  total: p.unit + p.shipping,
  opened: 9000,
  closed: 9010,
  serverMs: i ? 8755 : 9255,
}));
const adjusted = (method) => clock.adjust(method, offers, quotes, 9020);
const decide = (items, q = quotes, now = 9020) =>
  rival.decide(local, items, q, now);
const stamp = adjusted("stamp");
assert.deepEqual(decide(stamp), {
  status: "candidate",
  shop: "B",
  total: 99000,
  until: 11000,
  window: [2006, 2394],
});
assert.deepEqual(decide(adjusted("drift")).window, [2056, 2344]);
for (const k of ["raw", "guard"])
  assert.deepEqual(decide(adjusted(k)), { status: "silent" });
const staggered = offers.map((p) => ({
  ...p,
  periods: [[2250, 2550, 101000]],
}));
assert.equal(decide(staggered).status, "candidate");
assert.equal(
  decide(clock.adjust("stamp", staggered, quotes, 9020)).status,
  "silent",
);
assert.equal(decide(stamp, quotes, 9599).status, "candidate");
assert.equal(decide(stamp, quotes, 9600).status, "late");
for (const change of [{ allowed: false }, { seen: true }]) {
  assert.deepEqual(rival.decide({ ...local, ...change }, null, null, 9020), {
    status: "silent",
  });
}
for (const change of [
  { rev: 2 },
  { shop: "B" },
  { sku: "OW-B" },
  { currency: "USD" },
  { quantity: 2 },
  { zone: "04525" },
  { until: 11001 },
  { status: 200 },
  { unit: 96001 },
  { shipping: 3999 },
  { fee: 1 },
  { total: 99999 },
])
  assert.throws(
    () => decide(stamp, [{ ...quotes[0], ...change }, quotes[1]]),
    TypeError,
  );
assert.throws(() => decide([...stamp].reverse()), TypeError);
assert.throws(
  () => decide([{ ...stamp[0], periods: [[9000, 9200, 101000]] }, stamp[1]]),
  TypeError,
);
for (const change of [
  { opened: 9011 },
  { serverMs: null },
  { serverMs: 9262 },
  { closed: 9021 },
  { rev: 2 },
  { shop: "B" },
])
  assert.throws(
    () =>
      clock.adjust(
        "stamp",
        offers,
        [{ ...quotes[0], ...change }, quotes[1]],
        9020,
      ),
    TypeError,
  );
assert.throws(() => clock.trim(high, -1, 1), TypeError);
assert.throws(() => clock.reconcile(high, quotes[0], -1), TypeError);
// The returned interval must be contained in the true high interval for
// every integral initial offset, bounded movement and timestamp rounding.
let bounded = 0;
for (let shift = -250; shift <= 250; shift++) {
  for (const movement of [-50, 0, 50]) {
    for (const rounding of [-1, 0, 1]) {
      const reply = {
        opened: 9000,
        closed: 9010,
        serverMs: 9005 + shift + movement + rounding,
      };
      const [[a, b]] = clock.reconcile(
        [[2000 + shift, 2400 + shift, 11]],
        reply,
        50,
      );
      assert(a >= 2000 && b <= 2400 && b > a);
      bounded++;
    }
  }
}
console.log(
  checked + " history checks, " + bounded + " clock checks passed",
  JSON.stringify(result),
);

// Compare every retained witness with an independent scan over millisecond slots.
let seed = 1348321,
  verified = 0;
function draw(n) {
  seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
  return Math.floor((seed / 2 ** 32) * n);
}
for (let i = 0; i < 400; i++) {
  const lines = [review.header],
    count = i % 20 === 0 ? 16 : 2 + draw(4);
  const approved = Array.from({ length: count }, (_, j) => "S" + j + ":X").join(
    ",",
  );
  const slots = Array.from({ length: count }, (_, j) => {
    const values = Array(48).fill(null);
    for (let l = 1; l < 48;) {
      const b = l >= 39 ? 48 : Math.min(39, l + 1 + draw(7));
      const amount = b >= 39 || l <= 6 ? 10 : draw(15) === 0 ? 0 : 8 + draw(12);
      if (amount) lines.push(["S" + j, "X", l, b, amount].join(","));
      values.fill(amount, l, b);
      l = b;
    }
    return values;
  });
  const o = { approved, end: 43, minimum: 1 + draw(7), skew: draw(3) };
  const pub = market.publish(lines.join("\n"), o);
  for (const start of [4, 8, 14, 21, 27, 32, 39])
    for (const cap of [10, 11, 12, 14, 16, 18]) {
      let latest = 0;
      for (let end = start + o.minimum; end <= o.end; end++) {
        if (
          slots.every((arr) =>
            arr
              .slice(end - o.minimum - o.skew, end + o.skew)
              .every((v) => v > cap),
          )
        )
          latest = end;
      }
      const chosen = pub.peaks.filter(
        ([t, v]) => t >= start + o.minimum && v > cap,
      );
      assert.equal(chosen.at(-1)?.[0] || 0, latest);
      assert.equal(
        market.qualifies(pub, { ...o, cap, start }, 10, Array(count).fill(10)),
        !!latest,
      );
      verified++;
    }
}
console.log(
  verified,
  "joint window checks including missing intervals, skew and up to 16 alternatives",
);
