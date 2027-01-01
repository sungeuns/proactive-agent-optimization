"use strict";
// No accounts, network, seller files or external dependencies.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { parse } = require("../tools/patrol_feed.js");

function product(id = "001", patch = {}) {
  return {
    item_id: id,
    title: "PRIVATE mug",
    description: "하얀 머그 ☕",
    brand: "PRIVATE brand",
    seller_name: "PRIVATE merchant",
    url: "https://example.com/catalog/" + id,
    image_url: "https://example.com/photo/" + id + ".png",
    price: "18.00 USD",
    availability: "in_stock",
    target_countries: ["US"],
    ...patch,
  };
}
const file = (...rows) => rows.map((row) => JSON.stringify(row)).join("\n");
const first = file(product());
const one = (patch) => file(product("001", patch));
function reject(texts, location = /^파일 \d+ · \d+행 · /) {
  assert.throws(
    () => parse(texts),
    (err) => {
      assert.match(err.message, location);
      assert.doesNotMatch(err.message, /PRIVATE|example\.com|하얀 머그/);
      return true;
    },
  );
}

test("Patrol feed distinguishes absent delivery, a charge and an explicit zero at an unchanged unit price", () => {
  const docs = [
    first,
    one({ shipping_price: "3.00 USD" }),
    one({ shipping_price: "0.00 USD" }),
    one({ shipping_price: null }),
    one({ shipping_price: "" }),
  ];
  assert.deepEqual(parse(docs), {
    frames: [[[1800, null]], [[1800, 300]], [[1800, 0]], [[1800, null]], [[1800, null]]],
    counts: { regular: 5, sale: 0, unavailable: 0, unknown: 0, missingFee: 3 },
  });
});

test("Patrol feed tracks the first file order without retaining IDs, URLs, titles or seller fields", () => {
  const a = product("0001", { offer_id: "O.1", price: "5.03 USD", shipping_price: "0.01 USD" });
  const b = product("1", { offer_id: "O-2", availability: "unknown" });
  const c = product("0002", { price: "5.07 USD", availability: "out_of_stock" });
  const source = [
    file(a, b, c) + "\n",
    file(
      { ...b, availability: "in_stock", sale_price: "0.01 USD" },
      { ...c, availability: "in_stock", shipping_price: "5.50 USD", listing_has_variations: false },
      {
        ...a,
        price: "5.04 USD",
        sale_price: "5.03 USD",
        description: "edited",
        image_url: "https://example.org/other.jpg",
      },
    ).replaceAll("\n", "\r\n") + "\r\n",
  ];
  const out = parse(source);
  assert.deepEqual(out, {
    frames: [
      [[503, 1], "?", null],
      [
        [503, 1],
        [1, null],
        [507, 550],
      ],
    ],
    counts: { regular: 2, sale: 2, unavailable: 1, unknown: 1, missingFee: 1 },
  });
  assert.doesNotMatch(JSON.stringify(out), /PRIVATE|example|O-2|0001/);
});

test("Patrol feed treats deactivated, preorder and backordered items as unavailable, separating unknown stock", () => {
  const inactive = ["pre_order", "out_of_stock", "backorder"].map((availability) =>
    one({ availability }),
  );
  const docs = [
    ...inactive,
    one({ is_eligible_search: false }),
    one({ is_eligible_search: false, availability: "unknown" }),
    one({ availability: "unknown", shipping_price: "0.00 USD" }),
    one({ sale_price: null, is_eligible_search: null, shipping_price: null }),
    one({ sale_price: "", is_eligible_search: true, shipping_price: "0.00 USD" }),
  ];
  assert.deepEqual(parse(docs), {
    frames: [[null], [null], [null], [null], [null], ["?"], [[1800, null]], [[1800, 0]]],
    counts: { regular: 2, sale: 0, unavailable: 5, unknown: 1, missingFee: 1 },
  });
});

test("Patrol feed compares exact decimal cents against an independent integer series", () => {
  const usd = (n) => String(n / 100n) + "." + String(n % 100n).padStart(2, "0") + " USD";
  const nums = [1n, 7n, 29n, 57n, 101n, 1999n, 2000n, 2001n, 100000000007n, 999999999998n];
  const files = nums.map((n) => one({ price: usd(n), shipping_price: usd(999999999999n - n) }));
  assert.deepEqual(
    parse(files).frames,
    nums.map((n) => [[Number(n), Number(999999999999n - n)]]),
  );
  reject([first, one({ price: "9999999999.99 USD", shipping_price: "0.01 USD" })]);
  reject([first, one({ price: "10000000000.00 USD" })]);
  for (const value of [
    0,
    1.25,
    false,
    "-1.00 USD",
    "01.00 USD",
    "1 USD",
    "1.1 USD",
    "1.000 USD",
    "1.23 CAD",
    "1e2 USD",
    "1,000.00 USD",
    "1.00 USD ",
    "0.99 usd",
    "USD 3.00",
  ]) {
    for (const key of ["price", "sale_price", "shipping_price"])
      reject([first, one({ [key]: value })]);
  }
  for (const sale_price of ["0.00 USD", "18.00 USD", "18.01 USD"])
    reject([first, one({ sale_price })]);
  reject([first, one({ price: "0.00 USD" })]);
  reject([first, one({ availability: "out_of_stock", price: "-2.00 USD" })]);
});

test("Patrol feed rejects field aliases, variants, missing attributes and unverified shipping conditions", () => {
  for (const key of Object.keys(product())) {
    const row = product();
    delete row[key];
    reject([first, file(row)]);
  }
  for (const change of [
    { shipping: "US::Standard:1.00 USD" },
    { shipping_price: "1.00 USD", shipping: null },
    { shippingPrice: "1.00 USD" },
    { shipping_label: "class" },
    { shipping_price_currency: "USD" },
    { id: "001" },
    { sku: "001" },
    { group_id: "parent" },
    { variant_dict: {} },
    { listing_has_variations: true },
    { listing_has_variations: "false" },
    { is_eligible_search: "true" },
    { is_eligible_search: 0 },
    { product_id: "new" },
    { sale_price_effective_date: "tomorrow" },
    { target_countries: ["KR"] },
    { target_countries: ["US", "CA"] },
    { target_countries: "US" },
    { availability: "in stock" },
    { availability: "" },
    { availability: null },
    { availability: "OUT_OF_STOCK" },
    { brand: "unknown" },
    { title: " " },
    { description: "\ud83d" },
    { seller_name: "n/a" },
    { image_url: "relative.png" },
    { image_url: "http://example.com/mug.png" },
    { url: "https://PRIVATE@host.invalid/x" },
    { url: "https://example.com/a#PRIVATE" },
    { url: "https://example.com/%ff" },
    { item_id: 1 },
    { item_id: "x".repeat(101) },
    { offer_id: ["x"] },
  ]) {
    const bad = one(change);
    reject([bad, bad]);
  }
});

test("Patrol feed never unwraps an alternate JSON envelope or accepts duplicate escaped keys", () => {
  const duplicate = first.replace('"price"', '"pr\\u0069ce":"21.00 USD","price"');
  const concealed =
    first.slice(0, -1) + ',"shipping_price":"5.00 USD","shipping_\\u0070rice":"0.00 USD"}';
  for (const bad of [
    duplicate,
    concealed,
    JSON.stringify([product()]),
    JSON.stringify({ products: [product()] }),
    first + " " + first,
    '{"title":"PRIVATE"',
    first + "\r",
    first + "\n\n",
    "\n" + first,
    "\uFEFF" + first,
    first + '\n{"__proto__":"PRIVATE"}',
    "null",
    "",
    null,
    Buffer.from(first),
  ])
    reject([first, bad]);
  reject([first, first + "\n" + duplicate], /^파일 2 · 2행 · /);
});

test("Patrol feed rejects identity drift and URL or offer collisions even in a valid-looking cohort", () => {
  const a = product("A0", { offer_id: "one" }),
    b = product("A1", { offer_id: "two" });
  const catalog = file(a, b);
  for (const change of [
    { seller_name: "other" },
    { item_id: "A2" },
    { item_id: "a1" },
    { url: "https://example.org/new" },
    { offer_id: null },
    { offer_id: "TWO" },
  ])
    reject([catalog, file(a, { ...b, ...change })], /^파일 2 · 2행 · /);
  reject([catalog, file(b)]);
  reject([catalog, file(a, a)]);
  reject([first, one({ offer_id: "new" })]);
  for (const change of [
    { seller_name: "other" },
    { item_id: "a0" },
    { item_id: "A0" },
    { offer_id: "ONE" },
    { offer_id: "a0" },
    { url: a.url },
    { url: "https://EXAMPLE.COM:443/catalog/A0" },
    { url: "https://example.com/catalog/%410" },
  ])
    reject([file(a, { ...b, ...change }), catalog], /^파일 1 · 2행 · /);
});

test("Patrol feed bounds item and file counts and retains the first 2,000-item ordering", () => {
  for (const list of [undefined, [], [first], {}, new Array(2), Array(33).fill(first)])
    reject(list);
  assert.equal(parse(Array(32).fill(first)).frames.length, 32);
  const products = Array.from({ length: 2000 }, (_, i) =>
    product("T" + i, { price: String(i + 1) + ".00 USD" }),
  );
  const a = file(...products),
    b = file(...products.toReversed());
  const { frames, counts } = parse([a, b]);
  assert.equal(counts.missingFee, 4000);
  assert.deepEqual(frames[0], frames[1]);
  assert.deepEqual(frames[1].at(-1), [200000, null]);
  reject([a, b + "\n" + first], /^파일 2 · 2001행 · /);
});

test("Patrol feed enforces 4 and 16 MiB as UTF-8 bytes before parsing any oversize input", () => {
  const cap = 4 * 1024 * 1024;
  const full = first + " ".repeat(cap - Buffer.byteLength(first));
  assert(full.length < cap);
  assert.equal(parse(Array(4).fill(full)).frames.length, 4);
  reject([first, full + " "], /^파일 2 · 1행 · /);
  reject([...Array(4).fill(full), first], /^파일 5 · 1행 · /);
});

test("Patrol feed browser scripts and Node module have the same privacy-preserving output", () => {
  const script = ["launch.js", "patrol_feed.js"]
    .map((name) => fs.readFileSync(require.resolve("../tools/" + name), "utf8"))
    .join("\n");
  const docs = [first, one({ shipping_price: "0.00 USD" })];
  const browser = vm.runInNewContext(
    'Object.prototype.shipping_price="0.00 USD";\n' + script + "\nPatrolFeed;",
    { TextEncoder, URL },
    { timeout: 1000 },
  );
  assert.deepEqual(JSON.parse(JSON.stringify(browser.parse(docs))), parse(docs));
  assert.throws(
    () => browser.parse([first, one({ unknown: "PRIVATE" })]),
    /^Error: 파일 2 · 1행 · /,
  );
});
