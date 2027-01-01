"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const { discover, verify, pick, reuse } = require("../tools/signpost.cjs");

const origin = "http://offerwatch.invalid";
const now = 1800000000;
const until = now + 1800;
const watch = { origin, id: 13, sku: "OW-0" };
const pretty = origin + "/wp-json/offerwatch/v1/";
const plain = origin + "/index.php?rest_route=/offerwatch/v1/";
const link = {
  rel: "service-desc",
  type: "application/json",
  href: pretty + "signpost",
  "data-offerwatch": "v1",
  "data-coverage": "item",
  "data-id": "13",
  "data-sku": "OW-0",
  "data-prices": pretty + "prices",
  "data-until": String(until),
};
const doc = {
  format: "offerwatch-signpost-1",
  mode: "snapshot",
  method: "GET",
  endpoint: pretty + "prices",
  representation: "ow-lab/1",
  market: "lab-kr",
  currency: "KRW",
  quote: "separate",
  until,
};
const row = [13, "OW-0", 9700, 1];
const snapshot = {
  format: "ow-lab/1",
  currency: "KRW",
  market: "lab-kr",
  observed: now,
  until: now + 30,
  items: [row],
};
const expected = { id: 13, sku: "OW-0", unit: 9700, quote: "separate" };
const invalidNumbers = [null, undefined, "1", true, false, NaN, Infinity, -1, -0, 0.5, 2 ** 53];
const invalidSkus = [null, 1, "", "_X", "bad sku", "a/b", "a".repeat(65), "X\n"];
const unrelated = [
  { rel: "https://api.w.org/", href: origin + "/wp-json/" },
  { rel: "alternate", type: "application/json", href: origin + "/wp-json/wp/v2/posts/13" },
  { rel: "service-desc", type: "application/json", href: "https://elsewhere.invalid/description" },
  { rel: "canonical", href: origin + "/item/" },
];

function missing(obj) {
  return Object.keys(obj).map((key) => {
    const copy = { ...obj };
    delete copy[key];
    return copy;
  });
}

test("both WP permalink modes select only the marked head link and return the observed unit", () => {
  for (const root of [plain, pretty]) {
    const href = root + "signpost",
      endpoint = root + "prices";
    const plan = discover(watch, [...unrelated, { ...link, href, "data-prices": endpoint }], now);
    assert.deepEqual(plan, { ...watch, href, endpoint, until, coverage: "item" });
    assert.deepEqual(pick(plan, snapshot, now), expected);
    assert.equal(verify(plan, { ...doc, endpoint }, now), true);
    assert.deepEqual(pick(plan, { ...snapshot, items: [[13, "OW-0", 9650, 1]] }, now), {
      ...expected,
      unit: 9650,
    });
    assert.equal(pick(plan, { ...snapshot, items: [[13, "OW-0", 9650, 0]] }, now), null);
  }
});

test("store discovery is never evidence of coverage of a particular product", () => {
  const store = { ...link, "data-coverage": "store" };
  assert.equal(discover(watch, [store], now), null);
  delete store["data-sku"];
  assert.equal(discover(watch, [store], now), null);
  delete store["data-id"];
  const plan = discover(watch, [store], now);
  assert.deepEqual(plan, {
    ...watch,
    href: link.href,
    endpoint: doc.endpoint,
    until,
    coverage: "store",
  });
  assert.equal(verify(plan, doc, now), true);
  for (const other of [
    [12, "OW-0", 1, 1],
    [13, "OW-1", 1, 1],
    [13, "ow-0", 1, 1],
    [13, "OW-0", 9700, 0],
  ])
    assert.equal(pick(plan, { ...snapshot, items: [other] }, now), null);
  assert.deepEqual(pick(plan, snapshot, now), expected);
});

test("a malformed second marker cannot disambiguate two versions or products", () => {
  for (const links of [
    undefined,
    null,
    {},
    [],
    unrelated,
    [null, link],
    new Array(3),
    [link, link],
    [link, { "data-offerwatch": "" }],
    [{ "data-offerwatch": "v2" }, link],
    [link, { ...link, "data-sku": "other" }],
    [link, { ...link, "data-until": String(until - 1) }],
  ])
    assert.equal(discover(watch, links, now), null);
  for (const changed of [
    ...missing(link),
    { ...link, authorization: "private" },
    { ...link, type: "application/json; charset=utf-8" },
    { ...link, rel: "service-desc alternate" },
    { ...link, "data-offerwatch": "V1" },
    { ...link, "data-coverage": "group" },
    { ...link, "data-id": 13 },
    { ...link, "data-id": "013" },
    { ...link, "data-id": "12" },
    { ...link, "data-sku": "ow-0" },
    ...[
      String(now),
      String(until + 1),
      String(until) + ".0",
      "0" + until,
      " " + until,
      "1e9",
      until,
    ].map((v) => ({ ...link, "data-until": v })),
  ])
    assert.equal(discover(watch, [changed], now), null);
});

test("literal fixture endpoints reject aliases, credentials, mixed URL forms and added state", () => {
  const bases = [
    "https://offerwatch.invalid/wp-json/offerwatch/v1/",
    "http://offerwatch.invalid:80/wp-json/offerwatch/v1/",
    "http://guest@offerwatch.invalid/wp-json/offerwatch/v1/",
    "http://offerwatch.invalid.example/wp-json/offerwatch/v1/",
    "http://other.invalid/wp-json/offerwatch/v1/",
    "/wp-json/offerwatch/v1/",
    origin + "/wp-json/abc/../offerwatch/v1/",
    origin + "/wp-json//offerwatch/v1/",
    origin + "/wp-json/offerwatch/v2/",
    origin + "/?rest_route=%2Fofferwatch%2Fv1%2F",
  ];
  for (const base of bases) {
    assert.equal(
      discover(watch, [{ ...link, href: base + "signpost", "data-prices": base + "prices" }], now),
      null,
    );
    assert.equal(discover({ ...watch, origin: base }, [link], now), null);
  }
  for (const [name, path] of [
    ["href", "signpost"],
    ["data-prices", "prices"],
  ]) {
    for (const url of [
      plain + path,
      ...["/", ".txt", "?user=me", "&budget=10", "#", "\n"].map((s) => pretty + path + s),
    ])
      assert.equal(discover(watch, [{ ...link, [name]: url }], now), null);
  }
  assert.equal(
    discover(watch, [{ ...link, href: doc.endpoint, "data-prices": link.href }], now),
    null,
  );
});

test("watch, issued plan and service description bind the same origin and read operation", () => {
  for (const changed of [
    null,
    ...missing(watch),
    { ...watch, budget: 10000 },
    ...invalidSkus.map((sku) => ({ ...watch, sku })),
    ...[...invalidNumbers, 0, 1e12 + 1].map((id) => ({ ...watch, id })),
  ])
    assert.equal(discover(changed, [link], now), null);
  const input = { ...watch },
    advert = { ...link };
  const plan = discover(input, [advert], now);
  input.id = 99;
  advert["data-sku"] = "other";
  assert.ok(Object.isFrozen(plan));
  assert.throws(() => {
    plan.sku = "new";
  });
  for (const forged of [
    null,
    {},
    structuredClone(plan),
    { ...plan, origin: "http://other.invalid" },
    { ...plan, coverage: "store" },
    { ...plan, endpoint: plain + "prices" },
    Object.create(plan),
    new Proxy(plan, {}),
  ]) {
    assert.equal(verify(forged, doc, now), false);
    assert.equal(pick(forged, snapshot, now), null);
  }
  assert.deepEqual(pick(plan, snapshot, now), expected);
  for (const changed of [
    null,
    ...missing(doc),
    { ...doc, id: 13 },
    ...Object.keys(doc).map((k) => ({ ...doc, [k]: k === "until" ? until - 1 : "other" })),
    { ...doc, endpoint: plain + "prices" },
    { ...doc, method: "POST" },
    { ...doc, quote: "included" },
    { ...doc, mode: "subscribe" },
  ])
    assert.equal(verify(plan, changed, now), false);
});

test("time bounds are independent and exclusive at the end", () => {
  const plan = discover(watch, [link], now);
  for (const bad of invalidNumbers) {
    assert.equal(discover(watch, [link], bad), null);
    assert.equal(verify(plan, doc, bad), false);
    assert.equal(pick(plan, snapshot, bad), null);
  }
  assert.equal(verify(plan, doc, now - 1), false);
  assert.equal(verify(plan, doc, until - 1), true);
  assert.equal(verify(plan, doc, until), false);
  assert.deepEqual(pick(plan, snapshot, now + 29), expected);
  assert.equal(pick(plan, snapshot, now + 30), null);
  const last = { ...snapshot, observed: until - 5, until };
  assert.deepEqual(pick(plan, last, until - 1), expected);
  assert.equal(pick(plan, last, until), null);
  assert.equal(pick(plan, { ...last, until: until + 1 }, until - 1), null);
  for (const patch of [
    { observed: now + 1 },
    { until: now },
    { until: now + 31 },
    { observed: now - 1 },
    ...invalidNumbers.flatMap((v) => [{ observed: v }, { until: v }]),
  ])
    assert.equal(pick(plan, { ...snapshot, ...patch }, now), null);
});

test("validate all snapshot rows including those after a match", () => {
  const plan = discover(watch, [link], now);
  for (const changed of [
    null,
    {},
    [],
    ...missing(snapshot),
    { ...snapshot, token: "private" },
    { ...snapshot, market: "other" },
    { ...snapshot, format: "v2" },
    { ...snapshot, currency: "USD" },
  ])
    assert.equal(pick(plan, changed, now), null);
  const rows = Array.from({ length: 100 }, (_, i) => (i === 12 ? row : [i + 1, "T" + i, 1, i % 2]));
  assert.deepEqual(pick(plan, { ...snapshot, items: rows }, now), expected);
  for (const items of [
    null,
    {},
    [],
    new Array(1),
    [row, null],
    [row, []],
    [row, row],
    [row, [13, "B", 1, 1]],
    [row, [14, "ow-0", 1, 1]],
    [row, [11, "B", 1, 1]],
    [row, [14, "B", 1, 1, "extra"]],
    [row, [14, "B", 1]],
    [...rows, [101, "B", 1, 1]],
    ...[...invalidNumbers, 0, 1e12 + 1].map((v) => [row, [v, "B", 1, 1]]),
    ...invalidSkus.map((v) => [row, [14, v, 1, 1]]),
    ...[...invalidNumbers, 0, 1e12].map((v) => [row, [14, "B", v, 1]]),
    ...[...invalidNumbers, 2].map((v) => [row, [14, "B", 1, v]]),
  ])
    assert.equal(pick(plan, { ...snapshot, items }, now), null);
});

test("the upper PHP ID, unit and SKU limits are distinct", () => {
  const sku = "x" + "_".repeat(63),
    id = 1e12,
    unit = 1e12 - 1;
  const plan = discover(
    { origin, id, sku },
    [{ ...link, "data-id": String(id), "data-sku": sku }],
    now,
  );
  assert.deepEqual(pick(plan, { ...snapshot, items: [[id, sku, unit, 1]] }, now), {
    id,
    sku,
    unit,
    quote: "separate",
  });
});

test("non-data properties and uninspectable objects fail without running their getters", () => {
  let reads = 0;
  const dangling = Proxy.revocable({}, {});
  dangling.revoke();
  const accessor = (obj, k) =>
    Object.defineProperty({ ...obj }, k, {
      enumerable: true,
      get() {
        reads++;
        return obj[k];
      },
    });
  assert.equal(discover(watch, [accessor(link, "href")], now), null);
  assert.equal(discover(dangling.proxy, [link], now), null);
  const plan = discover(watch, [link], now);
  for (const data of [dangling.proxy, accessor(doc, "quote"), { ...doc, [Symbol("extra")]: 1 }])
    assert.equal(verify(plan, data, now), false);
  for (const data of [
    dangling.proxy,
    accessor(snapshot, "items"),
    { ...snapshot, items: [Object.assign([...row], { unknown: true })] },
  ])
    assert.equal(pick(plan, data, now), null);
  assert.equal(reads, 0);
});

test("browser-global build works offline without Node, fetch, location or a DOM dependency", () => {
  const source = readFileSync(require.resolve("../tools/signpost.cjs"), "utf8");
  const output = runInNewContext(
    source +
      `
    const {watch,link,now,doc,snapshot}=JSON.parse(input);
    const plan=Signpost.discover(watch,[link],now);
    JSON.stringify([Signpost.verify(plan,doc,now),Signpost.pick(plan,snapshot,now)])
  `,
    { input: JSON.stringify({ watch, link, now, doc, snapshot }) },
  );
  assert.deepEqual(JSON.parse(output), [true, expected]);
});

test("reuse transfers a store address, never membership, expiry or the old product", () => {
  const first = discover(watch, [link], now);
  const selected = { origin, id: 14, sku: "OW-1" };
  const other = reuse(first, selected, now + 1);
  assert.deepEqual(other, { ...first, ...selected, coverage: "store" });
  assert.notEqual(other, first);
  assert.ok(Object.isFrozen(other));
  selected.id = 55;
  assert.equal(verify(other, doc, now), false);
  assert.equal(verify(other, doc, now + 1), true);
  assert.equal(verify(other, { ...doc, until: until + 1 }, now + 1), false);
  assert.equal(pick(other, snapshot, now + 1), null);
  const fresh = { ...snapshot, observed: now + 1, until: now + 31 };
  for (const next of [
    [14, "OW-2", 6000, 1],
    [15, "OW-1", 6000, 1],
    [14, "OW-1", 6000, 0],
  ])
    assert.equal(pick(other, { ...fresh, items: [row, next] }, now + 1), null);
  const both = { ...fresh, items: [row, [14, "OW-1", 6000, 1]] };
  assert.deepEqual(pick(other, both, now + 1), {
    id: 14,
    sku: "OW-1",
    unit: 6000,
    quote: "separate",
  });
  assert.deepEqual(pick(first, both, now + 1), expected);
  const third = reuse(other, { origin, id: 15, sku: "OW-2" }, until - 1);
  assert.equal(third.coverage, "store");
  assert.equal(third.until, first.until);
  assert.equal(verify(third, doc, until), false);
  assert.equal(reuse(third, watch, until), null);
});

test("reuse rejects copied plans, ambiguous watches and another shop", () => {
  const first = discover(watch, [link], now);
  const target = { origin, id: 14, sku: "OW-1" };
  for (const plan of [
    undefined,
    null,
    {},
    { ...first },
    Object.freeze({ ...first, until: until + 500 }),
  ])
    assert.equal(reuse(plan, target, now), null);
  for (const t of [...invalidNumbers, now - 1, until, until + 1])
    assert.equal(reuse(first, target, t), null);
  for (const refused of [
    ...missing(target),
    null,
    watch,
    { ...target, id: 13 },
    { ...target, sku: "ow-0" },
    { ...target, origin: "https://other.invalid" },
    { ...target, id: "14" },
    { ...target, budget: 6000 },
    { ...target, sku: "~" },
  ])
    assert.equal(reuse(first, refused, now), null);
  const badPath = origin + "/?rest_route=/offerwatch/v1/";
  assert.equal(
    discover(
      watch,
      [{ ...link, href: badPath + "signpost", "data-prices": badPath + "prices" }],
      now,
    ),
    null,
  );
});
