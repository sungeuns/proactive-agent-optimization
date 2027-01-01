"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const { analyze, replay, compare, money } = require("../tools/catch-proof.js");

// Independent chronological replay. A rise above the cap invalidates any
// previous entry. Retain the actual file numbers on both sides of a crossing.
function crossing(prices, cap, files) {
  let previous = null;
  let pair = null;
  for (const index of files) {
    if (prices[index] > cap) pair = null;
    else if (previous !== null && prices[previous] > cap)
      pair = [previous, index];
    previous = index;
  }
  return pair;
}

const caps = [1n, 2n, 3n, 4n, 5n, 6n];
const alphabet = [1n, 2n, 3n, 5n];

function preserves(prices, files, expected) {
  let valid = true;
  for (const [i, cap] of caps.entries()) {
    const pair = crossing(prices, cap, files);
    if (pair?.[0] !== expected[i]?.[0] || pair?.[1] !== expected[i]?.[1])
      valid = false;
  }
  return valid;
}

function interval(limits) {
  if (!limits.length) return null;
  const end = limits.at(-1) + 1n;
  assert.equal(BigInt(limits.length), end - limits[0]);
  return [limits[0], end];
}

test("all short series agree on entries, exact source pairs and the unique minimum set and suffix", () => {
  let series = 0,
    subsets = 0,
    suffixes = 0,
    comparisons = 0;
  for (let n = 2; n <= 7; n++) {
    const all = Array.from({ length: n }, (_, i) => i);
    const ends = [0, n - 1];
    const choices = Array.from({ length: 2 ** (n - 2) }, (_, mask) =>
      all.filter((i) => i === 0 || i === n - 1 || mask & (1 << (i - 1))),
    );
    const tails = all.map((i) => all.slice(i));
    for (let code = 0; code < alphabet.length ** n; code++) {
      const prices = all.map(
        (i) =>
          alphabet[Math.floor(code / alphabet.length ** i) % alphabet.length],
      );
      const row = analyze(prices);
      const expected = caps.map((cap) => crossing(prices, cap, all));
      const bands = [],
        hidden = [],
        late = [];
      series++;
      for (const [i, cap] of caps.entries()) {
        const at = expected[i]?.[1] ?? null;
        const endPoints = crossing(prices, cap, ends)?.[1] ?? null;
        assert.deepEqual(replay(row, cap), { all: at, endPoints });
        comparisons++;
        if (at === null) continue;
        if (endPoints === null) hidden.push(cap);
        else if (endPoints > at) late.push(cap);
        if (bands.at(-1)?.at === at && bands.at(-1).hi === cap)
          bands.at(-1).hi++;
        else bands.push({ lo: cap, hi: cap + 1n, at });
      }
      assert.deepEqual(row.bands, bands);
      assert.deepEqual(row.hidden, interval(hidden));
      assert.deepEqual(row.late, interval(late));

      let shortest = Infinity;
      const winners = [];
      for (const files of choices) {
        subsets++;
        if (!preserves(prices, files, expected)) continue;
        if (files.length < shortest) {
          shortest = files.length;
          winners.length = 0;
        }
        if (files.length === shortest) winners.push(files);
      }
      assert.deepEqual(winners, [row.keep]);
      let shortestTail = Infinity;
      for (const files of tails) {
        suffixes++;
        if (preserves(prices, files, expected))
          shortestTail = Math.min(shortestTail, files.length);
      }
      assert.equal(row.suffix, shortestTail);
    }
  }
  assert.deepEqual(
    [series, comparisons, subsets, suffixes],
    [21840, 131040, 599184, 145632],
  );
});

test("plateaus keep the last over-budget sample and its original next file, including half-open boundaries", () => {
  const row = analyze([9n, 9n, 11n, 5n, 8n, 8n, 4n, 4n, 2n, 2n]);
  assert.deepEqual(row.keep, [0, 2, 3, 5, 6, 7, 8, 9]);
  assert.equal(row.suffix, 8);
  assert.deepEqual(row.hidden, [9n, 11n]);
  assert.deepEqual(row.late, [2n, 9n]);
  assert.deepEqual(row.bands, [
    { lo: 2n, hi: 4n, at: 8 },
    { lo: 4n, hi: 8n, at: 6 },
    { lo: 8n, hi: 11n, at: 3 },
  ]);
  const reduced = analyze(row.keep.map((i) => row.prices[i]));
  for (let cap = 1n; cap <= 12n; cap++) {
    const at = replay(reduced, cap).all;
    assert.equal(at === null ? null : row.keep[at], replay(row, cap).all);
  }
});

test("a full 32-file run can require every file or only the endpoints", () => {
  const descending = Array.from({ length: 32 }, (_, i) => BigInt(32 - i));
  const record = analyze(descending);
  assert.deepEqual(
    record.keep,
    descending.map((_, i) => i),
  );
  assert.equal(record.suffix, 32);
  assert.equal(record.bands.length, 31);
  assert.deepEqual(record.late, [2n, 32n]);
  assert.deepEqual(replay(record, 1n), { all: 31, endPoints: 31 });
  assert.deepEqual(replay(record, 31n), { all: 1, endPoints: 31 });
  descending.fill(1n);
  assert.equal(record.prices[0], 32n);
  const flat = analyze(descending);
  assert.deepEqual(flat.keep, [0, 31]);
  assert.equal(flat.suffix, 1);
  assert.deepEqual(flat.bands, []);
  assert.deepEqual(replay(analyze([4n, 1n, 4n]), 2n), {
    all: null,
    endPoints: null,
  });
});

test("analysis and cap replay require positive BigInt amounts and the agreed window", () => {
  for (const values of [
    [],
    [1n],
    Array(33).fill(1n),
    [1, 1n],
    [2n, "1"],
    [1n, 0n, 3n],
    [-1n, 2n],
    [1n, , 1n],
  ])
    assert.throws(() => analyze(values));
  const row = analyze([3n, 2n]);
  for (const cap of [0n, -1n, 1, "1", null, NaN])
    assert.throws(() => replay(row, cap));
});

// Synthetic rows with the same display name. Only stable identifiers and
// comparable terms can join rows when the export order changes.
function naver(rows) {
  return JSON.stringify({
    page: 1,
    size: 50,
    totalElements: rows.length,
    totalPages: 1,
    first: true,
    last: true,
    contents: rows.map(
      ([id, price, { origin = id + 7000, ...extra } = {}]) => ({
        originProductNo: origin,
        channelProducts: [
          {
            originProductNo: origin,
            channelProductNo: id,
            channelServiceType: "STOREFARM",
            statusType: "SALE",
            channelProductDisplayStatusType: "ON",
            name: "같은 이름",
            salePrice: 50000,
            discountedPrice: price,
            deliveryFee: 3200,
            stockQuantity: 2,
            deliveryAttributeType: "NORMAL",
            modifiedDate: "2026-12-10T09:00:00+09:00",
            ...extra,
          },
        ],
      }),
    ),
  });
}

const shopHeaders = [
  "Handle",
  "Title",
  "Status",
  "Published",
  "Option1 Name",
  "Option1 Value",
  "Variant SKU",
  "Variant Price",
  "Variant Compare At Price",
  "Variant Inventory Tracker",
  "Variant Inventory Qty",
  "Variant Requires Shipping",
  "Variant Barcode",
  "Variant Grams",
];
function shopify(rows) {
  return (
    "\uFEFF" +
    [
      shopHeaders.join(","),
      ...rows.map(([id, price, extra = {}]) => {
        const values = {
          Handle: "tea-" + id,
          Title: '"같은, ""이름""\r\n상품"',
          Status: "active",
          Published: "TRUE",
          "Option1 Name": "Size",
          "Option1 Value": "100 g",
          "Variant SKU": id,
          "Variant Price": price,
          "Variant Compare At Price": "",
          "Variant Inventory Tracker": "shopify",
          "Variant Inventory Qty": 2,
          "Variant Requires Shipping": "TRUE",
          "Variant Barcode": "1234" + id,
          "Variant Grams": 100,
          ...extra,
        };
        return shopHeaders.map((key) => values[key]).join(",");
      }),
    ].join("\r\n")
  );
}

for (const [source, pack] of Object.entries({ naver, shopify })) {
  const run = (...snapshots) =>
    compare(snapshots.map(pack), source, "KRW", true);

  test(
    source +
      " joins every window length from 2 to 32 by ID in observation order",
    () => {
      for (let n = 2; n <= 32; n++) {
        const prices = Array.from(
          { length: n },
          (_, i) => [12000, 14000, 9000, 9500][i % 4],
        );
        const pages = prices.map((price, i) => {
          const rows = [
            [101, price],
            [102, 10000],
          ];
          return i % 2 ? rows.reverse() : rows;
        });
        const result = run(...pages);
        assert.deepEqual(result.rows, [
          { id: "101", ...analyze(prices.map(BigInt)) },
          { id: "102", ...analyze(Array(n).fill(10000n)) },
        ]);
        assert.equal(result.checks.length, n);
        assert.equal(result.held, 0);
        assert.equal(result.source, source);
        assert.equal(result.currency, "KRW");
      }
    },
  );

  test(
    source +
      " counts overlapping hidden and late cases separately, deduplicating whole files",
    () => {
      const result = run(
        [
          [101, 100],
          [102, 50],
          [103, 110],
          [104, 300],
          [105, 50],
        ],
        [
          [101, 150],
          [102, 50],
          [103, 110],
          [104, 200],
          [105, 50],
        ],
        [
          [101, 90],
          [102, 80],
          [103, 110],
          [104, 200],
          [105, 50],
        ],
        [
          [101, 70],
          [102, 20],
          [103, 110],
          [104, 200],
          [105, 150],
        ],
        [
          [101, 70],
          [102, 20],
          [103, 110],
          [104, 200],
          [105, 50],
        ],
      );
      assert.equal(result.total, 5);
      assert.equal(result.active, 4);
      assert.equal(result.hidden, 3);
      assert.equal(result.late, 3);
      assert.deepEqual(result.files, [0, 1, 2, 3, 4]);
      assert.deepEqual(
        result.rows.map((row) => row.keep.length),
        [5, 4, 2, 3, 3],
      );
      assert.equal(result.records, 17);
      assert.deepEqual(replay(result.rows[0], 120n), {
        all: 2,
        endPoints: null,
      });
      assert.deepEqual(replay(result.rows[0], 80n), { all: 3, endPoints: 4 });
      assert.deepEqual(replay(result.rows[0], 150n), {
        all: null,
        endPoints: null,
      });
    },
  );

  test(
    source +
      " excludes interruptions, replacements and new arrivals against the final denominator",
    () => {
      const [stock, condition, replacement] =
        source === "naver"
          ? [{ stockQuantity: 0 }, { deliveryFee: 4000 }, { origin: 777 }]
          : [
              { "Variant Inventory Qty": 0 },
              { "Variant Grams": 250 },
              { Handle: "different" },
            ];
      const result = run(
        [101, 102, 103, 104, 105, 106, 107].map((id) => [id, 15000]),
        [
          [101, 11000],
          [102, 11000, stock],
          [104, 11000, condition],
          [105, 11000, replacement],
          [108, 11000],
        ],
        [101, 102, 103, 104, 105, 108].map((id) => [id, 9000]),
      );
      assert.deepEqual(
        result.checks.map(({ total, usable }) => [total, usable]),
        [
          [7, 7],
          [5, 4],
          [6, 6],
        ],
      );
      assert.deepEqual(
        result.rows.map(({ id }) => id),
        ["101"],
      );
      assert.equal(result.total, 6);
      assert.equal(result.held, 5);
      assert.equal(result.active, 1);
      assert.equal(result.records, 3);
      assert.equal(result.held + result.rows.length, result.total);

      const none = run([[101, 200]], [[101, 180, stock]], [[101, 120]]);
      assert.deepEqual(none.files, []);
      assert.deepEqual(none.rows, []);
      assert.equal(none.held, 1);
      assert.equal(none.records + none.active + none.late + none.hidden, 0);
    },
  );
}

test("Naver preserves repeated modification times, holds conditional prices and rejects ambiguous exports", () => {
  const input = naver([[101, 12000]]);
  const final = naver([
    [101, 12000],
    [102, 8000, { multiPurchaseDiscount: 500 }],
  ]);
  const result = compare(
    [input, naver([[101, 15000]]), final],
    "naver",
    "KRW",
    true,
  );
  assert.deepEqual(result.rows[0].hidden, [12000n, 15000n]);
  assert.equal(result.held, 1);
  assert.equal(result.checks[2].usable, 1);
  for (const invalid of [
    naver([
      [101, 12000],
      [101, 14000, { origin: 99 }],
    ]),
    input.replace('"last":true', '"last":false'),
    input.replace('"totalElements":1', '"totalElements":2'),
    input.replace('"salePrice":50000', '"salePrice":90000,"salePrice":50000'),
    input.replace(
      '"channelProductNo":101',
      '"channelProductNo":9007199254740993',
    ),
    input.replace(
      '"discountedPrice":12000',
      '"discountedPrice":12000.0000000000001',
    ),
    '{"private-record":',
  ]) {
    assert.throws(
      () => compare([input, invalid, final], "naver", "KRW", true),
      (error) =>
        error.message.includes("2번째") &&
        !error.message.includes("private-record"),
    );
  }
});

test("Shopify holds duplicate and remapped options and accounts for every rejected final variant", () => {
  const before = shopify(
    [101, 102, 103, 104, 105, 106, 107].map((id) => [id, 20000]),
  );
  const after = shopify([
    [101, 16000],
    [102, 15000],
    [102, 14000, { Handle: "second-tea" }],
    [103, 13000, { "Option1 Value": "250 g" }],
    [104, 13000, { "Variant Barcode": "88123" }],
    [105, 12000, { Published: "FALSE" }],
    [106, 11000, { "Variant Requires Shipping": "FALSE" }],
    [107, "10500.10"],
    [108, 10000, { "Variant Inventory Qty": 0 }],
    ["?bad", 12000],
  ]);
  const result = compare([before, after], "shopify", "KRW", true);
  assert.deepEqual(
    result.rows.map(({ id }) => id),
    ["101"],
  );
  assert.equal(result.total, 10);
  assert.equal(result.held, 9);
  const final = result.checks.at(-1);
  assert.deepEqual(final.reasons, {
    identity: 2,
    unlisted: 1,
    inventory: 1,
    shipping: 1,
    price: 1,
    sku: 1,
  });
  assert.equal(
    final.usable +
      Object.values(final.reasons).reduce((n, value) => n + value, 0),
    final.total,
  );
});

test("Shopify keeps adjacent cents above 2^53 exact and ignores compare-at changes alone", () => {
  const start = shopify([
    [101, "90071992547409.93"],
    [102, "12.50"],
  ]);
  const end = shopify([
    [101, "90071992547409.92"],
    [102, "12.5", { "Variant Compare At Price": "15.00" }],
  ]);
  for (const currency of ["USD", "EUR", "MYR"]) {
    const result = compare([start, end], "shopify", currency, true);
    const exact = result.rows[0];
    assert.deepEqual(exact.prices, [9007199254740993n, 9007199254740992n]);
    assert.deepEqual(replay(exact, 9007199254740992n), {
      all: 1,
      endPoints: 1,
    });
    assert.equal(replay(exact, 9007199254740993n).all, null);
    assert.equal(money(currency).print(exact.prices[0]), "90071992547409.93");
    assert.equal(result.active, 1);
    assert.equal(result.rows[1].bands.length, 0);
  }
  assert.equal(compare([start, end], "shopify", "JPY", true).held, 2);
});

test("rejects absent confirmation, mixed or malformed files, invalid currency, encoding and file counts", () => {
  const one = shopify([[101, 12000]]);
  const json = naver([[101, 12000]]);
  for (const consent of [false, undefined, "true", 1])
    assert.throws(() => compare([one, one], "shopify", "KRW", consent));
  for (const inputs of [
    [],
    [one],
    Array(33).fill(one),
    [one, json],
    [one, null],
    [one, one + "\0"],
    [one, one + "\ufffd"],
    [one, one.replace("Handle", "Title")],
    [one, one + '"'],
    [one, one + ",extra"],
  ])
    assert.throws(() => compare(inputs, "shopify", "KRW", true));
  assert.throws(() => compare([json, one], "naver", "KRW", true));
  assert.throws(() => compare([json, json], "naver", "USD", true));
  assert.throws(() => compare([one, one], "shopify", "BTC", true));
  assert.throws(() => compare([one, one], "unknown", "KRW", true));
});

test("UTF-8 byte limits cover both individual files and the cumulative export", () => {
  const mib = 1024 * 1024;
  const small = shopify([[101, 12000]]);
  const template = shopify([[101, 12000, { Title: "" }]]);
  const remaining = 16 * mib - Buffer.byteLength(template);
  const title =
    '"' +
    "한".repeat(Math.floor((remaining - 2) / 3)) +
    "a".repeat((remaining - 2) % 3) +
    '"';
  const large = shopify([[101, 12000, { Title: title }]]);
  assert.equal(Buffer.byteLength(large), 16 * mib);
  assert.throws(
    () => compare([small, large + "\n"], "shopify", "KRW", true),
    /2번째/,
  );
  assert.throws(
    () => compare([...Array(4).fill(large), small], "shopify", "KRW", true),
    /5번째/,
  );
  const json = naver([[101, 12000]]);
  const bigJson = naver([[101, 12000, { name: "한".repeat(3 * mib) }]]);
  assert.throws(
    () => compare([json, bigJson], "naver", "KRW", true),
    /2번째.*크기/,
  );
});
