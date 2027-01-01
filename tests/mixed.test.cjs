"use strict";
// Synthetic only. This file is also run inside the standalone Aisle kit.
const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../tools/mixed.js");
const W = require("../tools/when.js");

const day = 86400,
  created = Date.parse("2026-01-01T00:00:00Z") / 1000;
const date = (n) => created + n * day;
const iso = (n) => new Date(date(n) * 1000).toISOString().replace(".000Z", "Z");
const scope = { store: "local", country: "KR", currency: "KRW", edition: "new" };
const origin = "https://shop.example";
const settings = { scope, created, identity: "same", language: "ko" };
const yes = { approved: true, confirmed: true };
const windowA = ["A", date(1), date(3)];
const term = iso(1) + "/" + iso(3);
const columns = [
  "id",
  "price",
  "sale_price",
  "sale_price_effective_date",
  "availability",
  "feed_label",
  "content_language",
  "disclosure_date",
  "item_group_id",
  "link",
  "title",
];
const line = (id = "A", extra = {}) => ({
  id,
  price: "12000 KRW",
  sale_price: "9000 KRW",
  sale_price_effective_date: term,
  availability: "in stock",
  feed_label: "KR",
  content_language: "ko",
  link: origin + "/item/" + id,
  title: 'hello, "test"\tprivate\nline',
  ...extra,
});
function table(rows, kind = "csv") {
  const sep = kind === "tsv" ? "\t" : ",";
  return (
    "\uFEFF" +
    [
      columns.join(sep),
      ...rows.map((row) =>
        columns.map((k) => '"' + (row[k] ?? "").replaceAll('"', '""') + '"').join(sep),
      ),
    ].join("\r\n") +
    "\r\n"
  );
}
const amount = (amountMicros) => ({ amountMicros, currencyCode: "KRW" });
const jsonRow = (offerId = "A", extra = {}) => ({
  offerId,
  feedLabel: "KR",
  contentLanguage: "ko",
  productAttributes: {
    price: amount("12000000000"),
    salePrice: amount("9000000000"),
    availability: "IN_STOCK",
    salePriceEffectiveDate: { startTime: iso(1), endTime: iso(3) },
    link: origin + "/item/" + offerId,
    ...extra,
  },
});
const inspect = (kind, source, extra = {}) => M.inspect({ ...settings, kind, source, ...extra });
const report = (rows, kind = "csv", extra = {}) =>
  inspect(kind, kind === "json" ? JSON.stringify({ products: rows }) : table(rows, kind), extra);

test("CSV, TSV and Merchant JSON publish the same schedule, hiding non-schedule fields", () => {
  const all = ["csv", "tsv"].map((k) =>
    report([line(), line("B", { sale_price_effective_date: "" })], k),
  );
  all.push(report([jsonRow(), jsonRow("B", { salePriceEffectiveDate: null })], "json"));
  for (const r of all) {
    assert.equal(r.rows, 2);
    assert.deepEqual(r.windows, [windowA]);
    assert.deepEqual(r.included, [{ number: 1, id: "A", start: date(1), end: date(3) }]);
    assert.deepEqual(r.held, [{ number: 2, code: "missing" }]);
    for (const opts of [
      {},
      { approved: true },
      { confirmed: true },
      { approved: 1, confirmed: true },
      { approved: true, confirmed: "true" },
    ])
      assert.throws(() => M.publish(r, opts), /approval/);
    assert.deepEqual(JSON.parse(M.publish(r, yes)), {
      v: "when-1",
      scope,
      created,
      windows: [windowA],
    });
  }
  const clean = inspect("json", JSON.stringify(jsonRow()));
  assert.equal(M.publish(clean, { approved: true }), M.publish(all[0], yes));
  assert.throws(() => M.publish(clean), /approval/);
  const none = report([line("0")]);
  assert.throws(() => M.publish(none, yes), /approval/);
});

test("ambiguous structure rejects the complete source before approval", () => {
  for (const kind of ["csv", "tsv"]) {
    const src = table([line()], kind);
    for (const bad of [
      src.replace("title", "id"),
      src.replace("title", "next_page_token"),
      src.replace("sale_price", "SalePrice"),
      src + "wrong\r\n",
      src + '"unterminated',
    ])
      assert.throws(() => inspect(kind, bad));
  }
  const row = JSON.stringify(jsonRow());
  for (const bad of [
    "{",
    '{"products":[]}',
    row.replace('"offerId"', '"offerId":"B","offer\\u0049d"'),
    row.replace("salePrice", "sale_price"),
    row.replace("productAttributes", "PRODUCT_ATTRIBUTES"),
    JSON.stringify({ products: [jsonRow()], nextPageToken: "more" }),
  ])
    assert.throws(() => inspect("json", bad));
  assert.throws(() => inspect("xml", "<!DOCTYPE rss><rss/>"), /xml/);
  assert.throws(() => report([line()], "csv", { identity: "unknown" }), /mode/);
  assert.throws(() => report([line()], "csv", { saved: "[]" }), /saved/);
});

test("stale, active, impossible and out-of-range offers stay private", () => {
  const terms = [
    [iso(-3) + "/" + iso(-1), "active"],
    [iso(0) + "/" + iso(1), "active"],
    [iso(1) + "/" + iso(1), "order"],
    [iso(31) + "/" + iso(33), "range"],
    [iso(30) + "/" + iso(61), "range"],
    ["2026-02-29T00:00:00Z/" + iso(2), "time"],
    ["2026-01-02T00:00/" + iso(3), "time"],
  ];
  const rows = terms.map(([value], i) => line("X" + i, { sale_price_effective_date: value }));
  rows.push(
    line("A", { sale_price_effective_date: "2026-01-02T09:00:00+09:00/" + iso(3) }),
    line("Z", { sale_price_effective_date: iso(30) + "/" + iso(60) }),
  );
  const r = report(rows);
  assert.deepEqual(
    r.held,
    terms.map(([, code], i) => ({ number: i + 1, code })),
  );
  assert.deepEqual(r.windows, [windowA, ["Z", date(30), date(60)]]);
});

test("hold duplicates even when a conflicting row has no schedule", () => {
  for (const kind of ["csv", "tsv", "json"]) {
    const rows =
      kind === "json"
        ? [jsonRow(), jsonRow("a", { salePriceEffectiveDate: null }), jsonRow("B"), jsonRow("GLA_2")]
        : [line(), line("a", { sale_price_effective_date: "" }), line("B"), line("GLA_2")];
    const r = report(rows, kind);
    assert.deepEqual(r.held, [
      { number: 1, code: "duplicate" },
      { number: 2, code: "duplicate" },
      { number: 4, code: "mapping" },
    ]);
    assert.deepEqual(r.windows, [["B", date(1), date(3)]]);
  }
});

test("market, disclosure, stock, variant and exact minor unit limits", () => {
  const invalid = [
    [{ sale_price: "0 KRW" }, "price"],
    [{ sale_price: "12000 KRW" }, "price"],
    [{ sale_price: "12.01 KRW" }, "price"],
    [{ price: "12000 USD" }, "price"],
    [{ availability: "out_of_stock" }, "stock"],
    [{ feed_label: "JP" }, "market"],
    [{ content_language: "ja" }, "market"],
    [{ item_group_id: "family" }, "variant"],
    [{ disclosure_date: iso(1) }, "embargo"],
  ];
  for (const k of ["csv", "tsv"]) {
    const r = report(
      [...invalid.map(([v], i) => line("X" + i, v)), line("A", { disclosure_date: iso(0) })],
      k,
    );
    assert.deepEqual(
      r.held.map((x) => x.code),
      invalid.map(([, code]) => code),
    );
    assert.deepEqual(r.windows, [windowA]);
  }
  const bad = [
    amount(9000000000),
    amount("9000000001"),
    amount("0"),
    amount("12000000000"),
    { amountMicros: "9000000000", currencyCode: "USD" },
  ];
  const r = report(
    bad.map((salePrice, i) => jsonRow("N" + i, { salePrice })),
    "json",
  );
  assert.deepEqual(
    r.held.map((x) => x.code),
    bad.map(() => "price"),
  );
  const usa = { scope: { ...scope, country: "US", currency: "USD" } };
  assert.deepEqual(
    report([line("A", { price: "1.00 USD", sale_price: "0.01 USD", feed_label: "US" })], "csv", usa)
      .windows,
    [windowA],
  );
});

test("direct identifiers can omit market labels, and Woo mappings still require them", () => {
  for (const kind of ["csv", "tsv"]) {
    const empty = { feed_label: "", content_language: "" };
    assert.deepEqual(report([line("A", empty)], kind).windows, [windowA]);
    assert.deepEqual(
      report([line("gla_42", empty)], kind, { origin, identity: "woo", saved: '[{"id":42}]' }).held,
      [{ number: 1, code: "market" }],
    );
  }
});

test("source limits count encoded bytes and all products, including held rows", () => {
  assert.throws(() => inspect("csv", "가".repeat(1400000)), /size/);
  assert.throws(
    () => inspect("json", JSON.stringify({ products: Array.from({ length: 2001 }, () => ({})) })),
    /rows/,
  );
});

test("GLA identities require an exact matching simple product record from the same store", () => {
  const saved = {
    id: 42,
    sku: "A",
    type: "simple",
    status: "publish",
    parent_id: 0,
    catalog_visibility: "visible",
    stock_status: "instock",
    permalink: origin + "/item/gla_42",
    date_on_sale_from_gmt: iso(1).slice(0, -1),
    date_on_sale_to_gmt: iso(3).slice(0, -1),
    regular_price: "12000",
    sale_price: "9000",
  };
  for (const kind of ["csv", "tsv", "json"]) {
    const rows = [kind === "json" ? jsonRow("gla_42") : line("gla_42")];
    const woo = (list) =>
      report(rows, kind, { identity: "woo", origin, saved: JSON.stringify(list) });
    assert.throws(() => report(rows, kind, { identity: "woo", origin }), /saved/);
    assert.deepEqual(woo([saved]).windows, [windowA]);
    assert.equal(woo([saved, { ...saved }]).held[0].code, "mapping");
    for (const [change, code] of [
      [{ id: 45 }, "mapping"],
      [{ sale_price: "8000" }, "price"],
      [{ status: "private" }, "stock"],
      [{ date_on_sale_to_gmt: iso(2).slice(0, -1) }, "saved"],
      [{ permalink: origin + "/else" }, "link"],
    ]) {
      assert.deepEqual(woo([{ ...saved, ...change }]).held, [{ number: 1, code }]);
    }
  }
});

const slots = Array.from({ length: 14 }, (_, i) => date(i + 1));
const options = {
  scope,
  created,
  registeredAt: created,
  until: date(16),
  items: ["A", "B", "C", "D", "E"],
  slots,
  budget: 2,
  reserve: 60,
  approved: true,
};
const notice = (windows) => W.publish({ scope, created, windows, approved: true });

test("daily comparisons verify scope, clock, freshness, authorization and the watch list", () => {
  const text = M.publish(report([line()]), yes);
  for (const bad of [
    { scope: { ...scope, store: "other" } },
    { created: created + 1 },
    { approved: false },
    { registeredAt: date(2) },
    { until: date(14) + 60 },
    { items: ["A", "a"] },
    { reserve: 0 },
    { budget: 0 },
    { budget: 3 },
    { slots: slots.slice(1) },
    { slots: slots.map((t, i) => t + Number(i === 8)) },
  ])
    assert.throws(() => M.compare(text, { ...options, ...bad }));
  assert.throws(() => M.compare(text + " ", options));
  assert.deepEqual(
    M.compare(text, options).spread.times,
    W.review(text, { ...options, preferStarts: true }).times,
  );
});

// Independent enumeration uses sorted sets of absolute timestamps and evaluates
// all permitted combinations, without a bitset or a window multiplicity shortcut.
function brute(windows, { items, slots, budget, reserve }) {
  const candidates =
    budget === 1
      ? slots.map((t) => [t])
      : slots.flatMap((t, i) => slots.slice(i + 1).map((u) => [t, u]));
  const open = windows
    .filter(([id]) => items.includes(id))
    .map(([, a, b]) => slots.filter((t) => t >= a && t + reserve < b));
  const delayed = open.map((s) => s.map((t) => t + day).filter((t) => slots.includes(t)));
  const results = candidates.map((times) => {
    function count(series) {
      return [
        series.filter((s) => s.some((t) => times.includes(t))).length,
        series.filter((s) => times.includes(s[0])).length,
      ];
    }
    const [onTime, starts] = count(open),
      [late, lateStarts] = count(delayed);
    const points = [created, ...times, date(15)];
    const gap = points.slice(1).reduce((sum, t, i) => sum + ((t - points[i]) / day) ** 2, 0);
    return { times, onTime, late, starts, lateStarts, gap };
  });
  function choose(score) {
    const ranked = results.map((r) => ({ r, rank: [...score(r), r.gap, ...[...r.times].reverse()] }));
    ranked.sort((a, b) => {
      for (let i = 0; i < a.rank.length; i++)
        if (a.rank[i] !== b.rank[i]) return a.rank[i] - b.rank[i];
      return 0;
    });
    const { gap, ...result } = ranked[0].r;
    return result;
  }
  return {
    spread: choose((r) => [-r.onTime, -r.starts]),
    hold: choose((r) => [-r.onTime, -r.late, -r.starts - r.lateStarts]),
    buffer: choose((r) => [-r.onTime - r.late, -r.starts - r.lateStarts]),
  };
}

test("all daily triples of policies match exhaustive checks using only watched offers", () => {
  let seed = 102,
    checks = 0;
  const draw = (n) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return Math.floor((seed / 2 ** 32) * n);
  };
  for (let trial = 0; trial < 240; trial++) {
    const windows = [["inactive-watch", date(1), date(15)]];
    for (const id of options.items.slice(0, trial % 6)) {
      const start = date(1 + draw(14)) + draw(3) - 1;
      const end = start + day * draw(5) + 59 + draw(3);
      windows.push([id, start, end]);
    }
    for (const budget of [1, 2]) {
      const args = { ...options, budget };
      assert.deepEqual(M.compare(notice(windows), args), brute(windows, args));
      checks += 3;
    }
  }
  assert.equal(checks, 1440);
});

test("reserve excludes equality, and moving past day fourteen cannot earn a late hit", () => {
  const text = notice([
    ["A", date(1), date(1) + 60],
    ["B", date(14), date(14) + 61],
    ["else", date(1), date(15)],
  ]);
  for (const v of Object.values(M.compare(text, { ...options, budget: 1 })))
    assert.deepEqual(v, { times: [date(14)], onTime: 1, late: 0, starts: 1, lateStarts: 0 });
  for (const [budget, expected] of [
    [1, [date(7)]],
    [2, [date(5), date(10)]],
  ])
    for (const v of Object.values(M.compare(text, { ...options, items: ["A"], budget })))
      assert.deepEqual(v, { times: expected, onTime: 0, late: 0, starts: 0, lateStarts: 0 });
});
test("a channel restriction, pause or early expiry cannot be lost during conversion", () => {
  const rows = [
    jsonRow("expiry", { expirationDate: iso(2) }),
    jsonRow("paused", { pause: "ALL" }),
    jsonRow("limited", { excludedDestinations: ["SHOPPING_ADS"] }),
    jsonRow("limited2", { includedDestinations: ["FREE_LISTINGS"] }),
    { ...jsonRow("status"), productStatus: { googleExpirationDate: iso(2) } },
    jsonRow("ok", { expirationDate: iso(3), includedDestinations: [] }),
  ];
  const r = report(rows, "json");
  assert.deepEqual(r.windows, [["ok", date(1), date(3)]]);
  assert.deepEqual(
    r.held.map((h) => h.code),
    ["expiration", "paused", "destination", "destination", "expiration"],
  );
  assert.throws(() => report([jsonRow("wrong", { expiration_date: iso(2) })], "json"));
  for (const kind of ["csv", "tsv"]) {
    const d = kind === "csv" ? "," : "\t";
    const columns =
      "id price sale_price sale_price_effective_date availability pause expiration_date excluded_destination included_destination".split(
        " ",
      );
    const rows = [
      ["all", "", "", ""],
      ["", iso(2), "", ""],
      ["", "", "shopping_ads", ""],
      ["", "", "", "free_listings"],
      ["", iso(3), "", ""],
    ].map((a, i) => ["X" + i, "12000 KRW", "9000 KRW", term, "in_stock", ...a]);
    const result = inspect(kind, [columns, ...rows].map((row) => row.join(d)).join("\n"));
    assert.deepEqual(
      result.held.map((h) => h.code),
      ["paused", "expiration", "destination", "destination"],
    );
    assert.deepEqual(result.windows, [["X4", date(1), date(3)]]);
  }
});
