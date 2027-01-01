"use strict";
// This suite also runs from the standalone kit. Only synthetic offers are used.
const test = require("node:test");
const assert = require("node:assert/strict");
const When = require("../tools/when.js");

const list = (n, f) => Array.from({ length: n }, (_, i) => f(i));
// Enumerate every possible subset, including non-contiguous choices. The
// smaller mask wins a final tie: its highest differing bit is zero.
function oracle({ slots, windows, budget, reserve = 0 }) {
  const visible = (times) =>
    windows.filter(([, a, b]) => times.some((t) => a <= t && b - t > reserve)).map(([id]) => id);
  let best;
  for (let mask = 0; mask < 2 ** slots.length; mask++) {
    const indices = slots.map((_, i) => i + 1).filter((k) => mask & (1 << (k - 1)));
    if (indices.length !== budget) continue;
    const times = indices.map((k) => slots[k - 1]);
    const covered = visible(times);
    const path = [0, ...indices, slots.length + 1];
    const gap = path.slice(1).reduce((n, b, k) => n + (b - path[k]) ** 2, 0);
    if (
      !best ||
      covered.length > best.covered.length ||
      (covered.length === best.covered.length && gap < best.gap)
    ) {
      best = { times, covered, gap };
    }
  }
  return { ...best, reachable: visible(slots).length };
}

test("every interval family on four slots and all budgets match an independent exhaustive search", () => {
  let checks = 0;
  for (const [slots, reserves] of [
    [[0, 1, 2, 3], [0]],
    [
      [0, 1, 2],
      [0, 1, 2],
    ],
    [
      [0, 1, 4],
      [0, 1, 2],
    ],
  ]) {
    const family = [];
    for (const a of slots)
      for (const t of slots) if (t >= a) family.push(["item" + family.length, a, t + 1]);
    for (let mask = 0; mask < 2 ** family.length; mask++) {
      const windows = family.filter((_, i) => mask & (1 << i));
      for (const reserve of reserves)
        for (let budget = 0; budget <= slots.length; budget++) {
          const args = { slots, windows, budget, reserve };
          assert.deepEqual(When.plan(args), oracle(args));
          checks++;
        }
    }
  }
  assert.equal(checks, 6656);
});

test("ties use candidate positions, then earlier final choices, independently of wall-clock gaps", () => {
  const slots = [1, 3, 4, 90, 91, 200];
  assert.deepEqual(When.plan({ slots, budget: 1, windows: [] }).times, [4]);
  assert.deepEqual(When.plan({ slots, budget: 2, windows: [] }).times, [3, 90]);
  const windows = [
    ["a", 1, 2],
    ["b", 1, 4],
    ["c", 90, 201],
    ["d", 90, 201],
    ["e", 201, 220],
  ];
  for (let budget = 0; budget <= slots.length; budget++)
    for (const reserve of [0, 1, 2, 100]) {
      const args = { slots, budget, windows, reserve };
      assert.deepEqual(When.plan(args), oracle(args));
    }
});

test("largest overlap first can lose a fifth item, repeated coverage never counts twice", () => {
  const slots = Object.freeze(list(10, (i) => i + 1));
  const windows = Object.freeze(
    [
      ["a", 1, 3],
      ["b", 2, 6],
      ["c", 4, 9],
      ["d", 4, 10],
      ["e", 8, 11],
    ].map(Object.freeze),
  );
  const input = Object.freeze({ slots, windows, budget: 2 });
  const expected = oracle(input);
  assert.deepEqual(expected.times, [2, 8]);
  assert.equal(expected.covered.length, 5);
  const selected = When.plan(input);
  assert.deepEqual(selected, expected);
  selected.times[0] = 7;
  selected.covered.pop();
  assert.deepEqual(When.plan(input), expected);
  const reversed = When.plan({ ...input, windows: [...windows].reverse() });
  assert.deepEqual(reversed.times, expected.times);
  assert.deepEqual(reversed.covered, [...expected.covered].reverse());
});

test("expiry is exclusive even with reserve, including the safe integer boundary", () => {
  const end = Number.MAX_SAFE_INTEGER;
  const slots = [end - 5, end - 3, end - 2, end - 1, end];
  const windows = [
    ["a", end - 3, end],
    ["b", end - 2, end],
    ["ended", end - 7, end - 5],
    ["gap", end - 4, end - 3],
  ];
  assert.deepEqual(When.plan({ slots, windows, budget: 1, reserve: 2 }), {
    times: [end - 3],
    covered: ["a"],
    gap: 20,
    reachable: 1,
  });
  for (const budget of [0, 2, 5])
    for (const reserve of [0, 1, 3, end]) {
      const args = { slots, windows, budget, reserve };
      assert.deepEqual(When.plan(args), oracle(args));
    }
});

test("documented largest inputs preserve all distinct SKUs without count overflow", () => {
  const slots = list(1024, (i) => i);
  const windows = list(2000, (i) => ["sku" + i, 1023, 1024]);
  const result = When.plan({ slots, budget: 32, windows });
  assert.equal(result.reachable, 2000);
  assert.deepEqual(
    result.covered,
    windows.map(([k]) => k),
  );
  assert.equal(result.times.at(-1), 1023);
  assert.equal(new Set(result.times).size, 32);
  for (const bad of [
    { slots: [...slots, 1024] },
    { budget: 33 },
    { windows: [...windows, ["extra", 0, 1]] },
  ])
    assert.throws(() => When.plan({ slots, budget: 32, windows, ...bad }));
});

const invalidInt = [-1, 1.5, NaN, Infinity, 2 ** 53, null, false, true, "1"];
const invalidWindows = [
  null,
  {},
  [null],
  [[]],
  [["x", 0, 1, 2]],
  [["x", 2, 2]],
  [["x", 4, 3]],
  [
    ["dup", 0, 1],
    ["dup", 1, 2],
  ],
  [
    ["x", 0, 1],
    ["X", 2, 3],
  ],
  ...["", "_id", "../a", "a b", "x\n", "코드", "0".repeat(51), null, 0].map((v) => [[v, 0, 1]]),
];
test("reject invalid sets, clocks, identifiers and case aliases before optimization", () => {
  const check = (bad) =>
    assert.throws(() => When.plan({ slots: [1, 2, 3], budget: 1, windows: [], ...bad }));
  for (const slots of [undefined, null, [], [2, 1], [1, 1], new Array(3)]) check({ slots });
  for (const windows of invalidWindows) check({ windows });
  for (const x of invalidInt) {
    check({ budget: x });
    check({ reserve: x });
    check({ slots: [x] });
    check({ windows: [["x", x, 10]] });
    check({ windows: [["x", 0, x]] });
  }
  check({ budget: 4 });
});

const scope = Object.freeze({ store: "market", country: "KR", currency: "KRW", edition: "one" });
const created = Date.UTC(2026, 10, 15) / 1000;
const stamp = (offset) => new Date((created + offset) * 1000).toISOString();
const date = { startTime: "2026-11-15T09:01:00+09:00", endTime: stamp(120) };
const span = date.startTime + "/" + date.endTime;
const minimal = "id,sale_price_effective_date\nA," + span;
const money = (n) => ({ amountMicros: String(n) + "000000", currencyCode: "KRW" });
const product = {
  offerId: "A",
  feedLabel: "KR",
  productAttributes: {
    title: "PRIVATE",
    salePriceEffectiveDate: date,
    price: money(132700),
    salePrice: money(88700),
  },
};
const productText = (attrs = {}, fields = {}) =>
  JSON.stringify({
    ...product,
    ...fields,
    productAttributes: { ...product.productAttributes, ...attrs },
  });
const first = ["A", created + 60, created + 120];
const sale = [first, ["B", created + 150, created + 210]];
const publish = (overrides = {}) =>
  When.publish({ scope, created, windows: sale, approved: true, ...overrides });
const config = {
  scope,
  created,
  registeredAt: created,
  until: created + 240,
  slots: [created + 60, created + 90, created + 150, created + 210],
  budget: 1,
  reserve: 10,
  items: ["A", "C"],
  approved: true,
};

test("CSV, TSV and JSON normalize time offsets and omit all columns unrelated to the appointment", () => {
  assert.deepEqual(When.importRows(minimal, "csv", created), [first]);
  for (const [text, kind] of [
    [
      "\uFEFFid,sale_price_effective_date,feed_label,price,sale_price,title\r\nA," +
        span +
        ',KR,132700 KRW,88700 KRW,"PRIVATE, NOTE"\r\n',
      "csv",
    ],
    ["id\tsale_price_effective_date\tfeed_label\tprice\nA\t" + span + "\tKR\t132700 KRW", "tsv"],
    [productText(), "json"],
    [JSON.stringify({ products: [product] }), "json"],
  ]) {
    const windows = When.importRows(text, kind, created, scope);
    assert.deepEqual(windows, [first]);
    const textOut = publish({ windows, customer: "PRIVATE", ceiling: 88701 });
    assert.deepEqual(JSON.parse(textOut), { v: "when-1", scope, created, windows: [first] });
    assert.doesNotMatch(textOut, /PRIVATE|132700|88700|88701/);
  }
});

test("market, base and sale currencies are checked on every labelled or priced source", () => {
  for (const source of [
    productText({}, { feedLabel: "US" }),
    productText({ price: { ...money(1), currencyCode: "USD" } }),
    productText({ salePrice: { ...money(1), currencyCode: "MYR" } }),
  ]) {
    assert.throws(() => When.importRows(source, "json", created, scope));
    assert.throws(() => When.importRows(source, "json", created));
  }
  const header =
    "id,sale_price_effective_date,feed_label,price,sale_price\nA," +
    span +
    ",KR,132700 KRW,88700 KRW";
  assert.throws(() => When.importRows(header, "csv", created));
  for (const bad of ["US,132700 KRW,88700 KRW", "KR,132700 USD,88700 KRW", "KR,132700 KRW,88700 MYR"])
    assert.throws(() => When.importRows(header + "\nB," + span + "," + bad, "csv", created, scope));
});

test("partial, ambiguous, embargoed and malformed files have no exportable prefix", () => {
  for (const text of [
    minimal + "\nB,",
    minimal + "\nA," + span,
    minimal + "\na," + span,
    minimal + "\nB," + span + ",x",
    minimal.replace("09:01:00+09:00", "09:01:00"),
    minimal.replace(span, stamp(0) + "/" + stamp(120)),
    minimal.replace(span, stamp(120) + "/" + stamp(120)),
    minimal.replace("11-15", "02-30"),
    minimal.replace("09:00", "14:01"),
    minimal.replace("id,", "id,id,"),
    "id,disclosure_date,sale_price_effective_date\nA," + stamp(1) + "," + span,
  ])
    assert.throws(() => When.importRows(text, "csv", created, scope));
  for (const text of [
    JSON.stringify({ products: [product], nextPageToken: "abc" }),
    JSON.stringify({ products: [product], next_page_token: null }),
    JSON.stringify({ products: [product, { offerId: "B" }] }),
    productText({ disclosureDate: stamp(1) }),
    productText().replace('"offerId":', '"offerId":"B","offerId":'),
  ])
    assert.throws(() => When.importRows(text, "json", created, scope));
  assert.throws(() => When.importRows(minimal, "html", created, scope));
});

test("publication and monitoring each require explicit approval and matching market, version and time", () => {
  const text = publish();
  for (const approved of [undefined, 0, 1, false, "true", null]) {
    assert.throws(() => publish({ approved }));
    assert.throws(() => When.review(text, { ...config, approved }));
  }
  for (const wrong of [
    { ...scope, store: "other" },
    { ...scope, edition: "two" },
    { ...scope, country: "JP", currency: "JPY" },
  ]) {
    assert.throws(() => When.review(text, { ...config, scope: wrong }));
    assert.throws(() => When.review(publish({ scope: wrong }), config));
  }
  for (const bad of [
    { ...scope, country: "US" },
    { ...scope, currency: "EUR" },
    { ...scope, country: "kr" },
    { ...scope, edition: "" },
    { ...scope, visitor: "secret" },
    null,
  ])
    assert.throws(() => publish({ scope: bad }));
  for (const broken of [
    text.slice(0, -1),
    text + "\n",
    text.replace("when-1", "when-2"),
    text.replace('"v":', '"v":"when-1","v":'),
    JSON.stringify({ ...JSON.parse(text), secret: "x" }),
    JSON.stringify({ scope, created, v: "when-1", windows: sale }),
    null,
  ])
    assert.throws(() => When.review(broken, config));
});

test("only exact requested items influence choices, and replacing the schedule changes the plan", () => {
  const original = publish();
  const before = When.review(original, config);
  assert.deepEqual(before, {
    times: [created + 90],
    covered: ["A"],
    reachable: 1,
    withoutNotice: 1,
    gap: 13,
  });
  const revision = { created: created + 30, windows: [["A", created + 150, created + 170]] };
  const later = publish(revision);
  assert.throws(() => When.review(later, config));
  const changed = { ...config, created: revision.created };
  assert.throws(() => When.review(original, changed));
  assert.deepEqual(When.review(later, changed).times, [created + 150]);
  assert.throws(() => When.review(later, { ...changed, slots: [created + 29, created + 60] }));
  const absent = When.review(original, { ...config, items: ["a", "C"] });
  assert.deepEqual(absent, {
    times: [created + 90],
    covered: [],
    reachable: 0,
    withoutNotice: 2,
    gap: 13,
  });
  assert.deepEqual(When.review(original, config), before);
});

test("publication horizon, item uniqueness, reserve and local authorization bounds", () => {
  const text = publish();
  const day = 86400;
  assert.ok(publish({ windows: [["A", created + 30 * day, created + 60 * day]] }));
  for (const windows of [
    [],
    [["A", created, created + 1]],
    [["A", created + 30 * day + 1, created + 60 * day]],
    [["A", created + 1, created + 60 * day + 1]],
    [first, ["a", created + 10, created + 20]],
    [["A", created + 20, created + 10]],
    ...invalidWindows,
  ])
    assert.throws(() => publish({ windows }));
  for (const bad of [
    { slots: [created + 60], registeredAt: created + 61 },
    { until: created + 220 },
    { until: created + 60 * day + 1 },
    { reserve: 0 },
    { slots: [created + 230] },
    { slots: [created + 150, created + 90] },
    { slots: [] },
    { items: ["A", "a"] },
    { items: ["A", "A"] },
    { items: ["x/"] },
    { items: [] },
    { budget: 5 },
  ])
    assert.throws(() => When.review(text, { ...config, ...bad }));
  for (const n of invalidInt) {
    assert.throws(() => publish({ created: n }));
    for (const field of ["registeredAt", "until", "reserve", "budget"])
      assert.throws(() => When.review(text, { ...config, [field]: n }));
  }
  assert.deepEqual(When.review(text, { ...config, slots: [created + 110] }), {
    times: [created + 110],
    covered: [],
    reachable: 0,
    withoutNotice: 1,
    gap: 2,
  });
});

test("market-aware imports require a matching scope even with just one market field", () => {
  for (const [country, currency] of [
    ["KR", "KRW"],
    ["JP", "JPY"],
    ["US", "USD"],
    ["MY", "MYR"],
    ["DE", "EUR"],
  ]) {
    const market = { ...scope, country, currency };
    const other = {
      ...scope,
      country: country === "KR" ? "JP" : "KR",
      currency: currency === "KRW" ? "JPY" : "KRW",
    };
    for (const [header, value] of [
      ["feed_label", country],
      ["price", "8 " + currency],
      ["sale_price", "7 " + currency],
    ]) {
      const source = "id,sale_price_effective_date," + header + "\nA," + span + "," + value;
      assert.deepEqual(When.importRows(source, "csv", created, market), [first]);
      assert.throws(() => When.importRows(source, "csv", created));
      assert.throws(() => When.importRows(source, "csv", created, other));
    }
  }
});

test("each input and publication edge is checked even if the malformed product is unwatched", () => {
  const day = 86400;
  const raw = (start, end) => minimal.replace(span, stamp(start) + "/" + stamp(end));
  assert.deepEqual(When.importRows(raw(30 * day, 60 * day), "csv", created), [
    ["A", created + 30 * day, created + 60 * day],
  ]);
  for (const source of [raw(30 * day + 1, 60 * day), raw(5, 60 * day + 1), raw(30, 29)])
    assert.throws(() => When.importRows(source, "csv", created));
  const document = JSON.parse(publish());
  for (const row of [
    ["B", created + 120, created + 120],
    ["B", created + 60, null],
    ["a", created + 80, created + 100],
  ]) {
    const broken = JSON.stringify({ ...document, windows: [first, row] });
    assert.throws(() => When.review(broken, config));
  }
  const quiet = When.review(publish(), { ...config, budget: 0 });
  assert.deepEqual(quiet, { times: [], covered: [], gap: 25, reachable: 1, withoutNotice: 1 });
  const today = When.review(publish(), {
    ...config,
    registeredAt: created - 86400,
    slots: [created],
  });
  assert.deepEqual(today.times, [created]);
  assert.equal(today.reachable, 0);
});
