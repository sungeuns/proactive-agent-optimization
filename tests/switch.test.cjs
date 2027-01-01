"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { parse, prepare, publisher, project, read } = require("../tools/switch.cjs");

const scope = { store: "shop", country: "KR", currency: "KRW", edition: "winter" };
const start = (opts) => publisher({ scope, approved: true, end: 9000, ...opts });
const sample = () => ({
  items: [
    ["X37", "9737", "11000", true],
    ["X38", "9738", "11000", false],
  ],
  zones: { default: [301, 301, 20000], "04524": [301, 0, 20000] },
});

test("Switch publisher requires consent, domestic scope, an ordered clock and a finite edition", () => {
  for (const opts of [
    { approved: 1 },
    { approved: false },
    { end: 0.5 },
    { scope: { ...scope, country: "US" } },
    { scope: { ...scope, identity: "private" } },
  ])
    assert.throws(() => start(opts));
  const p = start();
  for (const at of [-0, -1, 1.5, 9000, 9001]) assert.throws(() => p.scan(sample(), at));
  assert.throws(() => start({ end: 86400002 }).scan(sample(), 1));
  assert.equal(start({ end: 86400001 }).scan(sample(), 1).step, 1);
  assert.equal(p.scan(sample(), 10).step, 1);
  assert.equal(p.scan(sample(), 20), null);
  assert.throws(() => p.scan(sample(), 19));
});

test("Switch seller input rejects repeated keys, extra fields and ambiguous prices or classes", () => {
  const raw = JSON.stringify(sample());
  assert.deepEqual(JSON.parse(JSON.stringify(parse(raw))), sample());
  for (const s of [
    "",
    raw + "[]",
    raw.replace('"items"', '"it\\u0065ms":[],"items"'),
    raw.replace("301", "301.0"),
    raw + " ".repeat(65536),
  ])
    assert.throws(() => parse(s));
  for (const edit of [
    (x) => delete x.zones.default,
    (x) => (x.zones["11111"] = [1, 2, 3]),
    (x) => x.zones["04524"].pop(),
    (x) => (x.zones.default[0] = -0),
    (x) => (x.zones.default[1] = "0"),
    (x) => x.zones.default.push(4),
    (x) => (x.customer = "buyer"),
    (x) => (x.items = []),
    (x) => x.items[0].pop(),
    (x) => (x.items[0][3] = 1),
    (x) => (x.items[1][0] = "x37"),
    (x) => (x.items[0][0] = "a<br>"),
    (x) => (x.items[0][1] = null),
    (x) => (x.items[0][2] = null),
    (x) => (x.items[0][2] = "9737"),
    (x) => (x.items[0][1] = "09737"),
    (x) => (x.items[0][1] = "11001"),
    (x) => (x.items[0][1] = 9737),
  ]) {
    const x = sample();
    edit(x);
    assert.throws(() => prepare(x), String(edit));
  }
});

test("Switch complete replacements track class moves, fees, removal and return even with unchanged prices", () => {
  const p = start(),
    x = sample();
  const first = p.scan(x, 100);
  assert.deepEqual(JSON.parse(first.docs.json), [
    "switch-1",
    ["shop", "KR", "KRW", "winter"],
    1,
    100,
    9000,
    [
      ["X37", "9737", 1],
      ["X38", "9738", 0],
    ],
    [
      ["04524", 301, 0, 20000],
      ["default", 301, 301, 20000],
    ],
  ]);
  assert(!first.docs.price.includes("04524"));
  for (const doc of Object.values(first.docs)) assert(!doc.includes("11000"));
  x.items[0][3] = false;
  x.items[1][3] = true;
  const second = p.scan(x, 100);
  assert.equal(second.step, 2);
  assert.equal(p.scan(structuredClone(x), 101), null);
  x.zones["04524"][1] = 2;
  const third = p.scan(x, 102);
  assert.equal(third.step, 3);
  const totals = [first, second, third].map(({ docs }) =>
    project(docs.html, "html", "04524", scope).rows.map((r) => r[2]),
  );
  assert.deepEqual(totals, [
    ["9737", "10039"],
    ["10038", "9738"],
    ["10038", "9740"],
  ]);
  for (const row of x.items) row[1] = row[2] = null;
  const removed = p.scan(x, 103);
  for (const [format, text] of Object.entries(removed.docs))
    assert.deepEqual(project(text, format, "04524", scope).rows, []);
  assert.equal(p.scan(sample(), 104).step, 5);
});

test("Switch approved SKU order and exception cannot change mid-edition, failed input keeps the prior revision", () => {
  const p = start();
  p.scan(sample(), 10);
  for (const edit of [
    (x) => x.items.reverse(),
    (x) => x.items.pop(),
    (x) => (x.items[1][0] = "A1"),
    (x) => (x.zones = { 63122: [301, 0, 20000], default: x.zones.default }),
  ]) {
    const x = sample();
    edit(x);
    assert.throws(() => p.scan(x, 11));
  }
  const valid = sample();
  valid.items[0][1] = "9700";
  assert.equal(p.scan(valid, 12).step, 2);
});

test("Switch cross-checks every fee and free boundary against integer totals at both destinations", () => {
  // The exception has the higher base fee but the lower class fee.
  const x = sample();
  x.zones = { "04524": [501, 1, 9700], default: [301, 601, 10000] };
  const prices = [1, 9699, 9700, 9701, 9999, 10000, 10001, 999999999998];
  x.items = prices.flatMap((v, i) =>
    [false, true].map((s) => ["S" + i + Number(s), String(v), String(v + 1), s]),
  );
  const large = x.items.splice(-2);
  const docs = start().scan(x, 10).docs;
  for (const zip of ["04524", "04525", "63122"])
    for (const [format, text] of Object.entries(docs)) {
      const expected = x.items.map(([sku, price, , member]) => {
        const unit = BigInt(price);
        let fee = 0n;
        if (format !== "price") {
          if (zip === "04524" && unit < 9700n) fee = member ? 1n : 501n;
          if (zip !== "04524" && unit < 10000n) fee = member ? 601n : 301n;
        }
        return [sku, price, String(unit + fee)];
      });
      assert.deepEqual(project(text, format, zip, scope).rows, expected);
    }
  x.items = large;
  assert.throws(() => start().scan(x, 11));
  x.zones = { default: [1, 1, 0], "04524": [1, 1, 999999999999] };
  assert.equal(
    project(start().scan(x, 11).docs.json, "json", "04524", scope).rows[0][2],
    "999999999999",
  );
});

test("Switch documents require the exact market, canonical fields, class and rate order", () => {
  const { docs } = start().scan(sample(), 100);
  for (const [fmt, text] of Object.entries(docs)) {
    assert.throws(() => project(text, fmt, "4524", scope));
    assert.throws(() => project(text, fmt, "04524", { ...scope, edition: "other" }));
    for (const bad of [
      text + " ",
      text.slice(0, -1),
      text.replace("X37", "x38"),
      text.replace("9737", "09737"),
      text.replace("switch-1", "switch-2"),
    ])
      assert.throws(() => read(bad, fmt));
  }
  for (const bad of [
    docs.html.replace("Class1", "Class2"),
    docs.html.replace("9737 1", "9737 2"),
    docs.html.replace("301 0", "301"),
    docs.price,
  ])
    assert.throws(() => read(bad, "html"));
  for (const edit of [
    (x) => x.pop(),
    (x) => x[6].reverse(),
    (x) => x[6][0].pop(),
    (x) => (x[5][0][2] = true),
    (x) => x[5][0].push("buyer"),
  ]) {
    const x = JSON.parse(docs.json);
    edit(x);
    assert.throws(() => read(JSON.stringify(x), "json"));
  }
});

test("Switch catalog accepts 100 exact offers and refuses a 101st", () => {
  const x = sample();
  x.items = Array.from({ length: 100 }, (_, i) => ["S" + i, String(9700 + i), "11000", i === 37]);
  const { docs } = start().scan(x, 100);
  for (const [format, text] of Object.entries(docs))
    assert.equal(project(text, format, "04524", scope).rows.length, 100);
  x.items.push(["extra", "1", "2", true]);
  assert.throws(() => start().scan(x, 100));
});
