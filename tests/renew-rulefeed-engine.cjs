/* RuleFeed local engine. No browser, store, credentials or network. */
"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const feed = require("../tools/offerwatch_renew_rulefeed.js");

const epoch = Date.UTC(2032, 0, 1) / 1000;
const scope = { product: 10, count: 2, offset: 540 };
const options = (n = 1) => ({
  ...scope,
  times: Array.from({ length: n }, (_, i) => epoch * 1000 - 2 + i),
});
const analyze = (csv, opts = scope) => feed.analyze([csv], opts);
const packet = (texts, opts = options(texts.length)) =>
  feed
    .prepare(texts, opts, true)
    .trimEnd()
    .split("\n")
    .map((line) => JSON.parse(line));
const header =
  "id,enabled,deleted,exclusive,title,priority,apply_to,filters,conditions,product_adjustments,cart_adjustments,buy_x_get_x_adjustments,buy_x_get_y_adjustments,bulk_adjustments,set_adjustments,other_discounts,date_from,date_to,usage_limits,rule_language,used_limits,additional,max_discount_sum,advanced_discount_message,discount_type,used_coupons,created_by,created_on,modified_by,modified_on";
const filter = {
  type: "products",
  method: "in_list",
  value: ["10"],
  product_variants: [],
  product_variants_for_sale_badge: [],
};
const tier = { from: "2", to: "2", type: "percentage", value: "10", label: "" };
const discount = { operator: "product", ranges: [tier], cart_label: "" };
const rule = {
  id: "913724",
  enabled: 1,
  deleted: 0,
  exclusive: 0,
  title: 'private, "상점"\n=미공개',
  priority: 4,
  filters: [filter],
  conditions: [],
  product_adjustments: { cart_label: "" },
  cart_adjustments: [],
  buy_x_get_x_adjustments: [],
  buy_x_get_y_adjustments: [],
  bulk_adjustments: discount,
  set_adjustments: { cart_label: "" },
  date_from: epoch + 32400,
  date_to: epoch + 33000,
  usage_limits: 0,
  rule_language: [],
  additional: { condition_relationship: "and" },
  advanced_discount_message: "<private>",
  discount_type: "wdr_bulk_discount",
  used_coupons: [],
  created_by: 745423,
  created_on: "2026-12-01 00:00:00",
  modified_by: 854797,
  modified_on: "2026-12-02 00:00:00",
};
function encode(x) {
  const value = typeof x === "object" ? JSON.stringify(x) : String(x);
  return /[,"\n\r]/.test(value)
    ? '"' + value.replaceAll('"', '""') + '"'
    : value;
}
function row(change = {}) {
  const r = { ...rule, ...change };
  return (
    header
      .split(",")
      .map((k) => encode(r[k] ?? ""))
      .join(",") + "\n"
  );
}
const csv = (...rows) => header + "\n" + rows.map(row).join("");
const base = csv({});
const expected = {
  promotionId: "R1",
  versionNumber: "1",
  attributes: {
    itemIdInclusion: ["Item"],
    promotionEffectiveTimePeriod: {
      startTime: "2032-01-01T00:00:00Z",
      endTime: "2032-01-01T00:10:01Z",
    },
  },
};

// Only allow the exact outbound projection. Source IDs, labels, rates, authors,
// condition text and private store data must not escape in reports or errors.
assert.deepEqual(packet([base]), [
  { now: options().times[0], updates: [expected] },
]);
const one = analyze(base);
assert.deepEqual(one.events, [
  {
    alias: "R1",
    prior: undefined,
    live: { start: epoch, end: epoch + 601, percent: 10 },
    reason: "added",
  },
]);
assert.doesNotMatch(
  JSON.stringify(one),
  /private|상점|미공개|913724|745423|854797|2026-12/,
);
for (const approval of [false, undefined, null, 1, "true", {}])
  assert.throws(() => feed.prepare([base], options(), approval), /approval/);
for (const opts of [
  { product: "10" },
  { product: 0 },
  { product: 2147483648 },
  { count: 0 },
  { count: true },
  { count: 10000 },
  { count: 1.5 },
  { offset: "540" },
  { offset: 32400 },
  { offset: 600 },
])
  assert.throws(
    () => analyze(base, { ...scope, ...opts }),
    /scope|unsupported/,
  );
for (const texts of [[], [base, base, base], base])
  assert.throws(() => feed.analyze(texts, scope), /scope/);
for (const times of [
  [],
  [true],
  ["1956528000000"],
  [0],
  [946684799999],
  [4102444800000],
  [1.2e12 + 0.5],
  [Infinity],
  [NaN],
  [epoch * 1000, epoch * 1000],
  new Array(1),
])
  assert.throws(() => feed.prepare([base], { ...scope, times }, true), /times/);
for (const times of [
  [epoch * 1000, epoch * 1000],
  [epoch * 1000, epoch * 1000 - 1],
  [epoch * 1000],
])
  assert.throws(
    () => feed.prepare([base, base], { ...scope, times }, true),
    /times/,
  );
assert.equal(
  packet([base, base], { ...scope, times: [946684800000, 4102444799999] })[1]
    .now,
  4102444799999,
);

// CSV structure fails as a whole. Unsupported rules are classified individually.
assert.equal(feed.maxBytes, 2097152);
assert.equal(feed.fromBytes(Buffer.from("\uFEFF" + base)), base);
assert.throws(() => feed.fromBytes(Uint8Array.of(0xc3, 0x28)));
assert.throws(() => feed.fromBytes(new Uint8Array(feed.maxBytes + 1)), /file/);
assert.throws(() => feed.fromBytes(""), /file/);
assert.deepEqual(analyze("\uFEFF" + base.replaceAll("\n", "\r\n")), one);
for (const broken of [
  "",
  base.trimEnd(),
  base + "\n",
  base.replaceAll(",", ";"),
  base.replaceAll(",", "\t"),
  base.replace(/^id/, "ID"),
  base.replace("deleted", "enabled"),
  base.replace("id,", " id,"),
  base.replace("private", "\0"),
  base.replace("private", "\uFFFD"),
  base.replace("private", "가".repeat(700000)),
  base.replace("private", "a".repeat(65537)),
  base.replace("\n", "\r"),
  base.replace("private", '\\"'),
  base.replace("private", '"private'),
  base.replace('미공개"', '미공개"x'),
  base.replace("913724", '91"3724'),
  base + '1,"abc\n',
  base + "1,1,0,too,few\n",
  base.trimEnd() + ",extra\n",
  base + row(),
  base + row({ enabled: 0 }),
  csv({ id: "0" }),
  csv({ id: "01" }),
  csv({ id: "12345678901" }),
  csv({ id: "1e2" }),
  csv({ enabled: "true" }),
  csv({ deleted: "2" }),
  csv({ enabled: " 1" }),
]) {
  assert.throws(
    () => analyze(broken),
    /^(Error: )?(file|incomplete|header|shape|escape)$/,
  );
  assert.throws(() => feed.prepare([base, broken], options(2), true));
}
const compact = (n) =>
  header +
  "\n" +
  Array.from(
    { length: n },
    (_, i) => [i + 1, 0, 0, ...Array(27).fill("")].join(",") + "\n",
  ).join("");
assert.equal(analyze(compact(5000)).stats[0].counts.off, 5000);
assert.throws(() => analyze(compact(5001)), /shape/);
const many = (n, start = 1) =>
  csv(...Array.from({ length: n }, (_, i) => ({ id: start + i })));
assert.equal(packet([many(256)])[0].updates.length, 256);
assert.throws(() => packet([many(257)]), /capacity/);
assert.throws(() => packet([many(128), many(129, 129)]), /capacity/);
assert.throws(() => packet([csv()]), /capacity/);

// Fixed UTC offsets include both half hours and quarter hours. A final
// inclusive second becomes a one-second half-open interval in the output.
for (const offset of [-210, 0, 330, 345, 540]) {
  const t = epoch + 60 * offset;
  const [event] = analyze(csv({ date_from: t, date_to: t }), {
    ...scope,
    offset,
  }).events;
  assert.deepEqual(event.live, { start: epoch, end: epoch + 1, percent: 10 });
}
assert.equal(
  analyze(csv({ date_from: 946684800, date_to: 2147483647 }), {
    ...scope,
    offset: 0,
  }).events.length,
  1,
);
const supported = csv({
  filters: { 1: { ...filter, value: [10] } },
  bulk_adjustments: {
    operator: "product",
    ranges: { 1: { ...tier, from: 2, to: 2, value: 10 } },
  },
});
assert.deepEqual(analyze(supported), one);

function classify(reason, changes) {
  for (const change of changes) {
    const result = analyze(csv(change));
    assert.equal(result.stats[0].counts[reason], 1, JSON.stringify(change));
    assert.equal(result.events.length, 0);
    assert.throws(() => packet([csv(change)]), /capacity/);
  }
}
classify("dates", [
  { date_from: "" },
  { date_to: "" },
  { date_to: rule.date_from - 1 },
  { date_from: 946684799 + 32400 },
]);
classify("off", [{ enabled: 0 }, { deleted: 1 }]);
classify("other", [{ filters: [{ ...filter, value: ["11"] }] }]);
classify("quantity", [
  { bulk_adjustments: { ...discount, ranges: [{ ...tier, from: 1, to: 1 }] } },
]);
classify("restricted", [
  { exclusive: 1 },
  { apply_to: "all" },
  { used_limits: 1 },
  { usage_limits: 1 },
  { max_discount_sum: 50 },
  ...[
    "conditions",
    "rule_language",
    "cart_adjustments",
    "buy_x_get_x_adjustments",
    "buy_x_get_y_adjustments",
    "other_discounts",
    "used_coupons",
  ].map((key) => ({ [key]: ["private"] })),
]);
const changeTier = (fields) => ({
  bulk_adjustments: { ...discount, ranges: [{ ...tier, ...fields }] },
});
const rawFilter = JSON.stringify([filter]);
classify("unsupported", [
  { date_from: 2147483648, date_to: 2147483648 },
  { date_to: 2147483648 },
  { discount_type: "WDR_BULK_DISCOUNT" },
  { filters: "{" },
  { filters: null },
  { filters: [filter, filter] },
  { filters: rawFilter.replace('"type":', '"type":"other","type":') },
  { filters: rawFilter.replace('"type":', '"t\\u0079pe":"other","type":') },
  { filters: rawFilter.replace('"type":', '"__proto__":{},"type":') },
  { filters: rawFilter.replace('["10"]', "[1e1]") },
  { filters: rawFilter.replace('["10"]', "[10.0]") },
  { filters: rawFilter.replace('["10"]', "[true]") },
  { filters: "[".repeat(13) + "]".repeat(13) },
  ...[
    { type: "Products" },
    { method: "not_in_list" },
    { value: [10, 11] },
    { value: ["010"] },
    { product_variants: [11] },
    { product_variants_for_sale_badge: [11] },
  ].map((f) => ({ filters: [{ ...filter, ...f }] })),
  { bulk_adjustments: { ...discount, operator: "product_cumulative" } },
  { bulk_adjustments: { ...discount, cart_label: "private" } },
  { bulk_adjustments: { ...discount, ranges: [tier, tier] } },
  { product_adjustments: { cart_label: "private" } },
  { set_adjustments: { value: 1 } },
  { additional: { condition_relationship: "or" } },
  ...[
    { from: 1 },
    { to: "" },
    { from: "02" },
    { type: "flat" },
    { label: "private" },
    { value: 0 },
    { value: 100 },
    { value: "10.5" },
    { value: "10%" },
    { value: true },
  ].map(changeTier),
]);

// Aliases are local to this comparison. Numeric ID order, not priority or
// CSV position, determines the match, even with no modified_on change.
const before = csv(
  { id: 10 },
  { id: 2 },
  { id: 11 },
  { id: 4 },
  { id: 9 },
  { id: 20 },
);
const after = csv(
  { id: 20, conditions: ["private"] },
  { id: 2, priority: 9, title: "renamed" },
  { id: 4, ...changeTier({ value: 19 }) },
  { id: 11, enabled: 0 },
  { id: 17 },
  { id: 10, date_from: rule.date_from + 60 },
);
const report = feed.analyze([before, after], scope);
assert.deepEqual(report.delta, {
  same: 1,
  terms: 1,
  left: 3,
  moved: 1,
  added: 1,
});
assert.deepEqual(
  report.events.map((e) => e.reason),
  ["same", "terms", "left", "moved", "left", "added", "left"],
);
const [first, last] = packet([before, after]);
assert.deepEqual(
  first.updates.map((u) => u.promotionId),
  ["R1", "R2", "R3", "R4", "R5", "R7"],
);
assert.deepEqual(
  last.updates.map((u) => [u.promotionId, u.versionNumber, !!u.withdraw]),
  [
    ["R2", "2", false],
    ["R3", "2", true],
    ["R4", "2", false],
    ["R5", "2", true],
    ["R6", "1", false],
    ["R7", "2", true],
  ],
);
assert.deepEqual(last.updates[0].attributes, expected.attributes);
assert.deepEqual(last.updates[1], {
  promotionId: "R3",
  versionNumber: "2",
  withdraw: true,
});
assert.equal(
  last.updates[2].attributes.promotionEffectiveTimePeriod.startTime,
  "2032-01-01T00:01:00Z",
);
assert.deepEqual(
  packet([csv({ id: 10 }, { id: 2 }), csv({ id: 2 }, { id: 10 })])[1].updates,
  [],
);
assert.deepEqual(packet([base, csv()])[1].updates, [
  { promotionId: "R1", versionNumber: "2", withdraw: true },
]);
assert.deepEqual(packet([csv(), base])[0].updates, []);
assert.throws(() => feed.analyze(new Array(1), scope), /file/);

// Real administrator CSV from synthetic stores. Expectations are derived from
// the requested operations, independent of the engine and event summaries.
const raw = readFileSync(
  join(__dirname, "../results/measured/catch-renew-rulefeed-exports.json"),
);
assert.equal(
  require("node:crypto").createHash("sha256").update(raw).digest("hex"),
  "80726137db9860a8e6ebb1698bd0d6e9c27da3200eb9cb3fa388a2252f52d322",
);
const native = JSON.parse(feed.fromBytes(raw));
assert.equal(native.offset / 60, scope.offset);
assert.equal(native.product, scope.product);
assert.equal(native.versions[2], "2.6.18");
const pair = [native.before, native.after];
const compare = feed.analyze(pair, scope);
assert.deepEqual(compare.stats, [
  {
    rows: 13,
    counts: {
      approved: 7,
      off: 3,
      other: 1,
      quantity: 0,
      restricted: 1,
      dates: 1,
      unsupported: 0,
    },
  },
  {
    rows: 13,
    counts: {
      approved: 4,
      off: 4,
      other: 2,
      quantity: 1,
      restricted: 1,
      dates: 1,
      unsupported: 0,
    },
  },
]);
assert.deepEqual(compare.delta, {
  added: 1,
  left: 4,
  moved: 1,
  terms: 1,
  same: 1,
});
assert.deepEqual(
  compare.events.map((e) => e.reason),
  ["same", "terms", "left", "left", "left", "moved", "left", "added"],
);
assert.equal(compare.events[1].live.percent, 15);
assert.equal(compare.events[5].live.start, epoch + 19800);
assert.deepEqual(feed.analyze(pair.slice().reverse(), scope).delta, {
  added: 4,
  left: 1,
  moved: 1,
  terms: 1,
  same: 1,
});
const [a, b] = packet(pair);
assert.equal(a.updates.length, 7);
assert.deepEqual(a.updates[0], expected);
assert.deepEqual(
  b.updates.map((u) => [u.promotionId, u.versionNumber, !!u.withdraw]),
  [
    ["R2", "2", false],
    ["R3", "2", true],
    ["R4", "2", true],
    ["R5", "2", true],
    ["R6", "2", false],
    ["R7", "2", true],
    ["R8", "1", false],
  ],
);
assert.deepEqual(b.updates[0].attributes, a.updates[1].attributes);
assert.deepEqual(b.updates[4].attributes.promotionEffectiveTimePeriod, {
  startTime: "2032-01-01T05:30:00Z",
  endTime: "2032-01-01T05:40:01Z",
});
assert.equal(analyze(native.after, { ...scope, count: 3 }).events.length, 1);
assert.equal(
  analyze(native.after, { ...scope, product: native.other }).events.length,
  2,
);
const large = analyze(native.large);
assert.equal(large.stats[0].rows, 123);
assert.equal(large.stats[0].counts.off, 3);
assert.equal(large.events.length, 120);
const bulk = packet([native.large])[0].updates;
assert.equal(bulk.length, 120);
for (let i = 0; i < 120; i++) {
  const start = epoch + 3600 * i;
  assert.deepEqual(large.events[i].live, {
    start,
    end: start + 601,
    percent: 5 + (i % 11),
  });
  assert.equal(bulk[i].promotionId, "R" + (i + 1));
  const t = bulk[i].attributes.promotionEffectiveTimePeriod;
  assert.equal(Date.parse(t.startTime), start * 1000);
  assert.equal(Date.parse(t.endTime), (start + 601) * 1000);
}
console.log(
  "RuleFeed engine OK · native CSV 13/13/123 rows · 120 windows · 4 withdrawals · 5 offsets · strict malformed and privacy checks",
);
