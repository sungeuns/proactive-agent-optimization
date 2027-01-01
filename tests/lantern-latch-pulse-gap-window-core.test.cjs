"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const windowPolicy = require("../tools/lantern_latch_pulse_gap_window.cjs");
const { audit, choose, project, headers } = windowPolicy;
const csv = (id, rows) =>
  [headers[id], ...rows.map((row) => row.join(","))].join("\n") + "\n";
const watch = (count, until = 10000, cancel = "") =>
  csv(0, [["ITEM", 100, until, cancel, count]]);
const path = (events) =>
  csv(
    1,
    events.map(([when, price, live = 1], j) => [
      "ITEM",
      j + 1,
      when,
      price,
      live,
    ]),
  );
const offers = (rows) =>
  csv(
    2,
    rows.map((row) => ["ITEM", ...row]),
  );
const opening = [
  [0, 110],
  [100, 100],
];
const actual = path([...opening, [5000, 110]]);
const review = (rows) => audit(watch(3), actual, offers(rows));
const fail = (f) => assert.throws(f, /hold/);

test("strict timeout boundaries at the earlier of two deadlines", () => {
  for (const margin of [0, 1, 130, 60000])
    for (const minimum of [1, 420, 3000]) {
      for (const length of [0, 569, 570, 571, 3499, 3500, 3501]) {
        const due = 123 + margin + length;
        const expected =
          [3500, 570].find((n) => n >= minimum && 123 + margin + n < due) ?? 0;
        assert.equal(choose(123, due, due + 1, margin, minimum), expected);
        assert.equal(choose(123, due + 1, due, margin, minimum), expected);
      }
    }
  assert.equal(choose(30, 9000, 0), 0);
  for (const x of [-1, 0.5, false, null, Infinity, 2 ** 53])
    fail(() => choose(0, 10000, x));
  fail(() => choose(0, 10000, 10000, 130, 570));
});

test("no future request or stock information leaks into an earlier quote", () => {
  const seen = [
    [0, 126],
    [30, 99],
    [600, 90],
    [601, 112],
  ];
  const pending = path(seen);
  const withFuture = path([...seen, [1000, 11], [1111, 12, 0], [50000, 1]]);
  for (const lead of [1, 4, 5, 10, 30, 60]) {
    const quote = project(pending, 900, lead, 50000);
    assert.deepEqual(project(withFuture, 900, lead, 50000), quote);
    assert.deepEqual(quote.items, [
      {
        item: "ITEM",
        rev: 1,
        total_krw: 126,
        firm_until_ms: Math.min(50000, 30 + lead * 1000),
      },
    ]);
  }
  fail(() => project(withFuture, 1111, 1, 50000));
  fail(() => project(withFuture, 50001, 1, 60000));
  assert.deepEqual(project(pending, 1030, 1, 50000).items[0], {
    item: "ITEM",
    rev: 2,
    total_krw: 99,
    firm_until_ms: 1600,
  });
  assert.deepEqual(project(pending, 1600, 1, 50000).items[0], {
    item: "ITEM",
    rev: 3,
    total_krw: 90,
    firm_until_ms: 1601,
  });
  assert.deepEqual(project(pending, 1601, 1, 1699).items[0], {
    item: "ITEM",
    rev: 4,
    total_krw: 112,
    firm_until_ms: 1699,
  });
});

test("pending batches match a chronological request queue for every horizon", () => {
  const events = [
    [0, 105],
    [11, 99],
    [30, 103],
    [55, 110],
    [2121, 101],
    [4040, 111],
    [10000, 88],
  ];
  for (const lead of [1, 4, 5, 10, 30, 60]) {
    const wait = lead * 1000;
    for (const at of [
      0,
      1,
      20,
      55,
      1270,
      58000,
      ...events.flatMap(([t]) => [t, t + wait - 1, t + wait, t + wait + 1]),
    ]) {
      const prefix = events.filter(([t]) => t <= at);
      const published = prefix.filter(
        ([requested], i) => i === 0 || requested + wait <= at,
      );
      const pending = prefix.slice(published.length);
      const horizon = at + 7500;
      const quote = project(path(events), at, lead, horizon);
      assert.deepEqual(quote, project(path(prefix), at, lead, horizon));
      assert.deepEqual(quote.items, [
        {
          item: "ITEM",
          rev: published.length,
          total_krw: published.at(-1)[1],
          firm_until_ms: Math.min(horizon, (pending[0]?.[0] ?? at) + wait),
        },
      ]);
      assert.equal(quote.sent || quote.scheduled || quote.may_display, false);
    }
  }
});

test("known enrollment, sold-out restock and old revisions cannot create reviews", () => {
  const prices = path([
    [0, 100],
    [100, 110, 0],
    [200, 90],
    [300, 110],
    [400, 99],
    [500, 99],
    [600, 110],
    [700, 99],
  ]);
  const doc = audit(
    watch(8),
    prices,
    offers([
      [1, 0, 5000, 4500],
      [3, 200, 5000, 3000],
      [5, 500, 5000, 3000],
      [6, 700, 5000, 3000],
      [8, 701, 5000, 3000],
    ]),
  );
  assert.deepEqual(
    [
      doc.episodes,
      doc.reviewed,
      doc.without_check,
      doc.stale_read,
      doc.unmatched,
    ],
    [2, 1, 1, 2, 2],
  );
  assert.equal(doc.arms.B.short, 1);
  assert.equal(doc.arms.B.fit, 1);
  assert.equal(doc.commitments.honored, 1);
  assert.doesNotMatch(JSON.stringify(doc), /ITEM|firm_until_ms|total_krw/);
});

test("retries never replace an earlier hold, including when the file is reversed", () => {
  const terms = [
    [2, 100, 9000, ""],
    [2, 130, 9000, 7000],
    [2, 130, 9000, 7000],
  ];
  const doc = review(terms);
  assert.deepEqual(doc, review([...terms].reverse()));
  assert.equal(doc.repeats, 2);
  assert.equal(doc.commitments.absent, 1);
  assert.equal(doc.arms.B.hold, 1);
  assert.equal(doc.arms.A.long, 1);
  assert.equal(review([[2, 100, 9000, 100]]).commitments.expired, 1);
  assert.equal(review([]).without_check, 1);
});

test("conflicting same-time terms are rejected independently of file order", () => {
  const first = [2, 100, 9000, 8000],
    x = [2, 200, 9000, 4000],
    y = [2, 200, 9000, 5000];
  for (const rows of [
    [x, y],
    [x, y, first],
    [first, x, y],
    [y, first, x],
  ])
    fail(() => review(rows));
});

test("commitment and retrospective display fit are separate from future price changes", () => {
  const terms = offers([[2, 100, 9000, 4000]]);
  for (const [rise, until, revoked, fit, commit] of [
    [200, 10000, "", "overrun", "broken"],
    [3729, 10000, "", "overrun", "broken"],
    [3730, 10000, "", "fit", "broken"],
    [4000, 10000, "", "fit", "honored"],
    [5000, 10000, 101, "overrun", "honored"],
    [5000, 10000, 3730, "fit", "honored"],
    [null, 3729, "", "incomplete", "incomplete"],
    [null, 3730, "", "fit", "incomplete"],
  ]) {
    const events = rise ? [...opening, [rise, 110]] : opening;
    const r = audit(watch(events.length, until, revoked), path(events), terms);
    assert.equal(r.commitments[commit], 1);
    for (const arm of Object.values(r.arms)) {
      assert.equal(arm.long, 1);
      assert.equal(arm[fit], 1);
    }
  }
});

test("price improvement or lost stock breaks exact totals, equal revisions do not", () => {
  for (const [total, stock, expected] of [
    [99, 1, "broken"],
    [100, 0, "broken"],
    [100, 1, "honored"],
  ]) {
    const r = audit(
      watch(3),
      path([...opening, [600, total, stock]]),
      offers([[2, 100, 9000, 4000]]),
    );
    assert.equal(r.commitments[expected], 1);
    assert.equal(r.arms.B.overrun, Number(expected === "broken"));
  }
});

test("adversarial input shapes and clocks are held", () => {
  for (const row of [
    [3, 401, 7000, 6000],
    [4, 501, 7000, 6000],
    [0, 500, 7000, 6000],
    [2, 10000, 12000, 11000],
    [2, 200, "", 9000],
    [2, -1, 4000, 9000],
    [2, 100, 3000, "1e3"],
    [2, 100, 2000, 1234567890123],
  ])
    fail(() => review([row]));
  for (const broken of [
    actual.replace("ITEM,3", "ITEM,4"),
    actual.replace("ITEM,1,0", "ITEM,1,1"),
    actual.replace("ITEM,2,100", "ITEM,2,0"),
    actual.replace("110,1", "0,1"),
    actual.replace("ITEM", "item"),
    actual + "\n",
  ])
    fail(() => project(broken, 100, 1, 5000));
  for (const params of [
    [-1, 1, 10000],
    [0, 3, 10000],
    [0, 1, 0],
    [0, 1, 1e12],
  ])
    fail(() => project(actual, ...params));
  fail(() => audit(watch(2), actual, offers([])));
  fail(() => audit(watch(3), actual, offers([]), 60001));
  fail(() => audit(watch(3), actual, offers([]), 0, 100));
});

test("short histories match a direct sweep over later visible states", () => {
  let seed = 1027;
  const pick = (n) => {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return Math.floor((seed * n) / 4294967296);
  };
  for (let i = 0; i < 700; i++) {
    const at = 100 + pick(60),
      horizon = at + 1 + pick(6000);
    const cancel = pick(2) ? at + 1 + pick(horizon - at) : null;
    const sale = pick(6500) + 1,
      firm = pick(7000) + 1;
    const minimum = [1, 420, 3000][pick(3)],
      margin = [0, 130, 200][pick(3)];
    const events = [...opening];
    for (let t = at + 1; t <= horizon; t += pick(900) + 1) {
      if (pick(4) === 0)
        events.push([
          t,
          [100, 100, 100, 98, 105][pick(5)],
          Number(pick(6) > 0),
        ]);
    }
    const report = audit(
      watch(events.length, horizon, cancel ?? ""),
      path(events),
      offers([[2, at, sale, firm]]),
      margin,
      minimum,
    );
    const altered = events
      .slice(2)
      .filter(([, value, stock]) => !stock || value !== 100);
    const status =
      firm <= at
        ? "expired"
        : altered.some(([t]) => t < firm)
          ? "broken"
          : firm > horizon
            ? "incomplete"
            : "honored";
    assert.equal(report.commitments[status], 1);
    for (const [name, deadline] of [
      ["A", sale],
      ["B", Math.min(sale, firm)],
    ]) {
      const arm = report.arms[name];
      const timeout = [3500, 570].find(
        (d) => d >= minimum && at + d + margin < deadline,
      );
      if (!timeout) {
        assert.equal(arm.hold, 1);
        continue;
      }
      assert.equal(arm[timeout === 3500 ? "long" : "short"], 1);
      const stop = at + timeout + margin;
      const broken =
        (cancel !== null && cancel < stop) || altered.some(([t]) => t < stop);
      assert.equal(
        arm[broken ? "overrun" : stop > horizon ? "incomplete" : "fit"],
        1,
      );
    }
  }
});
