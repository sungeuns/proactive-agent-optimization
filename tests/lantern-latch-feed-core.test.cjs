"use strict";

// Synthetic KRW offers only. The oracle reads every observation and never
// consults the compressed representation to decide when an episode began.
const test = require("node:test");
const assert = require("node:assert/strict");
const { compare, read, score } = require("../tools/lantern_latch_feed.js");

const SERIES = "TrialFeed";
const HEAD = "id\tprice\tavailability\tshipping(country:price)";
const row = (id, unit, fee = 0) => [id, unit + " KRW", "in_stock", "KR:" + fee + " KRW"].join("\t");
const file = (...rows) => [HEAD, ...rows].join("\n");
const history = (totals) => totals.map((amount, i) => file(row("L1", amount - (i % 3), i % 3)));
const withColumn = (source, key, value) => {
  const [header, body] = source.split("\n");
  return [header + "\t" + key, body + "\t" + value].join("\n");
};

function entry(totals, cap) {
  let active = null;
  for (let i = 1; i < totals.length; i++) {
    if (totals[i] > cap) active = null;
    else if (totals[i - 1] > cap) active = i + 1;
  }
  return active;
}

function checkPath(result, totals, cap) {
  assert.equal(result.reason, "");
  assert.deepEqual(result.totals, totals);
  assert.equal(result.origin, entry(totals, cap));
  assert.equal(result.latestOnly, totals[0] > cap && totals.at(-1) <= cap);
  assert.equal(result.lastTwo, totals.at(-2) > cap && totals.at(-1) <= cap);
  const board = JSON.parse(result.publicJson);
  const watch = JSON.parse(result.watchJson);
  assert.equal(board.series, SERIES);
  assert.equal(board.sku, result.id);
  assert.equal(board.seq, totals.length);
  assert.equal(board.first, 1);
  assert.equal(watch.seq, 1);
  assert.equal(watch.expected, totals.length);
  assert.equal(watch.cap, cap);
  for (const key of ["item", "series", "sku"]) assert.equal(board[key], watch[key]);
  // A revision is needed exactly when no later delivered total is as high.
  const maxima = totals.flatMap((value, i) =>
    value > Math.max(...totals.slice(i + 1)) ? [[i + 1, value]] : [],
  );
  assert.deepEqual(board.peaks, [["00000", "99999", maxima]]);
}

test("All 2–7 observation paths around the threshold match a full-history oracle", () => {
  const counts = { checked: 0, recheck: 0, latestOnly: 0, lastTwo: 0, bothMiss: 0 };
  for (let n = 2; n <= 7; n++) {
    for (let k = 0; k < 3 ** n; k++) {
      const totals = Array.from({ length: n }, (_, i) => 99999 + (Math.floor(k / 3 ** i) % 3));
      const files = history(totals);
      let previous;
      for (const cap of [99999, 100000, 100001]) {
        const rows = compare(files, cap, SERIES);
        assert.equal(rows.length, 1);
        const [result] = rows;
        checkPath(result, totals, cap);
        if (previous) {
          assert.equal(result.publicJson, previous.publicJson);
          assert.equal(result.publicHtml, previous.publicHtml);
        }
        previous = result;
        counts.checked++;
        if (result.origin !== null) {
          counts.recheck++;
          if (result.latestOnly) counts.latestOnly++;
          if (result.lastTwo) counts.lastTwo++;
          if (!result.latestOnly && !result.lastTwo) counts.bothMiss++;
        }
      }
    }
  }
  // Counts describe this enumeration, not the frequency of real price paths.
  assert.deepEqual(counts, {
    checked: 9828,
    recheck: 3018,
    latestOnly: 1456,
    lastTwo: 1456,
    bothMiss: 836,
  });
});

test("33 observations include both ends and retain an entry that the two baselines miss", () => {
  const totals = Array(33).fill(100000);
  totals[1] = 100001;
  for (const amounts of [
    totals,
    totals.toReversed(),
    Array.from({ length: 33 }, (_, i) => 100016 - i),
    Array.from({ length: 33 }, (_, i) => 99984 + i),
    Array.from({ length: 33 }, (_, i) => 100000 + (i % 2)),
  ]) {
    const [result] = compare(history(amounts), 100000, SERIES);
    checkPath(result, amounts, 100000);
  }
  const [miss] = compare(history(totals), 100000, SERIES);
  assert.equal(miss.origin, 3);
  assert.equal(miss.latestOnly, false);
  assert.equal(miss.lastTwo, false);
});

function held(files, reason) {
  const rows = compare(files, 100000, SERIES);
  const item = rows.find((r) => r.id === "L1");
  assert.ok(item?.reason, JSON.stringify(rows));
  assert.equal(item.reason, reason);
  assert.equal(item.origin, null);
  for (const key of ["publicJson", "publicHtml", "watchJson"]) assert.ok(!item[key]);
}

test("A bad observation holds that product even between a high and a qualifying total", () => {
  const start = file(row("L1", 101000));
  const middle = file(row("L1", 99000));
  const end = file(row("L1", 98000));
  const example = (body) => [start, body, end];
  for (const fee of [
    "",
    "US:0 KRW",
    "KR:-1 KRW",
    "KR:3 USD",
    "KR:0 KRW,KR:1500 KRW",
    "KR:Jeju:Ground:0 KRW",
  ])
    held(example(middle.replace("KR:0 KRW", fee)), "shipping");
  for (const state of ["", "unknown", "out_of_stock", "preorder"])
    held(example(middle.replace("in_stock", state)), "stock");
  for (const price of [
    "0 KRW",
    "-1 KRW",
    "1,000 KRW",
    "1.1 KRW",
    "9e2 KRW",
    "1 USD",
    "1 krw",
    "9999999999999999 KRW",
  ])
    held(example(middle.replace("99000 KRW", price)), "price");
  held(
    example(middle.replace("\tshipping(country:price)", "").replace("\tKR:0 KRW", "")),
    "shipping",
  );
  held(example(middle.replace("\tavailability", "").replace("\tin_stock", "")), "stock");
});

test("Rows align by ID across order changes, missing observations and case collisions", () => {
  const a = file(row("L1", 101000), row("L2", 102000));
  const b = file(row("L2", 100000), row("L1", 99000));
  const c = file(row("L1", 97000), row("L2", 98000));
  const rows = compare([a, b, c], 100000, SERIES);
  assert.equal(rows.length, 2);
  checkPath(
    rows.find((r) => r.id === "L1"),
    [101000, 99000, 97000],
    100000,
  );
  checkPath(
    rows.find((r) => r.id === "L2"),
    [102000, 100000, 98000],
    100000,
  );
  for (const [bad, reason] of [
    [file(row("L2", 100000)), "missing"],
    [b + "\n" + row("L1", 99000), "duplicate"],
    [b + "\n" + row("l1", 99000), "duplicate"],
    [b.replace("L1", "l1"), "duplicate"],
  ]) {
    const files = [a, bad, c];
    held(files, reason);
    checkPath(
      compare(files, 100000, SERIES).find((r) => r.id === "L2"),
      [102000, 100000, 98000],
      100000,
    );
  }
});

test("Rescoring one parsed catalog neither leaks prior watch settings nor alters its rows", () => {
  const files = history([100000, 100001, 99000, 100000]);
  const parsed = read(files);
  const original = structuredClone(parsed);
  for (const [cap, series] of [
    [100000, SERIES],
    [99999, "Another"],
    [100001, SERIES],
  ]) {
    assert.deepEqual(score(parsed, cap, series), compare(files, cap, series));
    assert.deepEqual(parsed, original);
  }
});

test("Malformed documents, invalid watch bounds and a 34th observation fail before comparison", () => {
  const source = file(row("L1", 100000));
  for (const files of [
    [],
    [source],
    Array(34).fill(source),
    [source, source.replace("L1", " L1")],
    [source, source.replace("L1", "L\u200b1")],
    [source, source.replace("L1", '"L1')],
    [source, source + "\textra"],
    [source, source.replace("price", "cost")],
    [source, withColumn(source, "shipping", "KR:::0 KRW")],
    [source, source.replace("price", "id")],
    [source, source.replace("price", "price\tprice").replace("100000 KRW", "1 KRW\t100000 KRW")],
  ])
    assert.throws(() => compare(files, 100000, SERIES));
  for (const cap of [0, -1, 0.5, NaN, Infinity, "100000", null, 1e12, Number.MAX_SAFE_INTEGER])
    assert.throws(() => compare([source, source], cap, SERIES));
  for (const name of ["", "Trial Feed", "Trial<script>", "123", "A".repeat(49)])
    assert.throws(() => compare([source, source], 100000, name));
});

test("A fee change alone can create an entry, including quoted CSV and explicit free shipping", () => {
  const csv =
    '\ufefftitle,shipping,price,availability,id\r\n"PRIVATE, ""컵""\r\n보온",KR:::3000.00 KRW,97500 KRW,in stock,L1\r\n';
  const tsv = file(row("L1", 97500, 0));
  const [result] = compare([csv, tsv], 100000, SERIES);
  checkPath(result, [100500, 97500], 100000);
  assert.deepEqual(result.prices, [97500, 97500]);
  assert.deepEqual(result.fees, [3000, 0]);
  assert.doesNotMatch(JSON.stringify(result), /PRIVATE|컵|보온/);
  assert.match(result.publicHtml, /1=100500 2=97500/);
});

test("An immediate sale must be positive and below the regular price, with shipping added once", () => {
  const source = file(row("L1", 101000, 3000));
  const sale = (value) => withColumn(source, "sale_price", value);
  const [result] = compare([source, sale("97000.00 KRW")], 100000, SERIES);
  checkPath(result, [104000, 100000], 100000);
  for (const value of ["0 KRW", "101000 KRW", "101001 KRW", "97000.01 KRW", "97 USD"])
    held([source, sale(value)], "price");
  const largest = file(row("L1", 999999999998, 1));
  checkPath(compare([source, largest], 100000, SERIES)[0], [104000, 999999999999], 100000);
  held([source, file(row("L1", 999999999999, 1))], "price");
});

test("Scheduled sales use each observation instant, including an offset change and exact start", () => {
  const interval = "2026-12-28T09:00+0900/2026-12-28T10:00+09:00";
  function observed(stamp, period = interval, price = "97000 KRW") {
    return [
      HEAD + "\tsale_price\tsale_price_effective_date\tobserved_at",
      [row("L1", 101000, 3000), price, period, stamp].join("\t"),
    ].join("\n");
  }
  const before = observed("2026-12-27T23:59Z");
  const start = observed("2026-12-28T00:00:00Z");
  const during = observed("2026-12-28T09:59+09:00");
  const after = observed("2026-12-28T10:01+0900");
  checkPath(compare([before, start, during], 100000, SERIES)[0], [104000, 100000, 100000], 100000);
  checkPath(
    compare([before, start, during, after], 100000, SERIES)[0],
    [104000, 100000, 100000, 104000],
    100000,
  );
  for (const second of [
    observed("2026-12-28T01:00Z"),
    observed("2026-12-28T08:59+09:00"),
    observed("2026-12-27T23:58Z"),
    observed("2026-12-28T09:30"),
    observed("2026-12-28T09:30-0000"),
    observed("2026-02-29T01:00Z"),
    observed(""),
    observed("2026-12-28T00:10Z", interval.split("/").reverse().join("/")),
    observed("2026-12-28T00:10Z", interval.replace("+0900", "")),
    observed("2026-12-28T00:10Z", interval, ""),
    file(row("L1", 100000)),
  ])
    held([before, second], "time");
});

test("Unverified conditions and identity changes invalidate the complete watch", () => {
  const base = file(row("L1", 101000));
  const current = file(row("L1", 98000));
  for (const key of [
    "shipping_label",
    "free_shipping_threshold",
    "loyalty_program",
    "promotion_id",
    "custom_fee",
  ])
    held([base, withColumn(current, key, "PRIVATE")], "conditions");
  for (const key of [
    "gtin",
    "brand",
    "item_group_id",
    "size",
    "color",
    "age_group",
    "gender",
    "mobile_link",
    "identifier_exists",
    "link",
    "feed_label",
    "content_language",
  ])
    held([withColumn(base, key, "A"), withColumn(current, key, "B")], "identity");
  for (const [key, value] of [
    ["target_country", "US"],
    ["channel", "local"],
  ])
    held([withColumn(base, key, value), withColumn(current, key, value)], "identity");
});

test("Per-file and aggregate byte limits count UTF-8, with separate limits for rows and IDs", () => {
  const source = file(row("L1", 100000));
  const text = withColumn(source, "title", "가");
  const full = text + "x".repeat(4 * 1024 * 1024 - Buffer.byteLength(text));
  assert.throws(() => compare([source, full + "x"], 100000, SERIES), /2번 파일/);
  assert.throws(() => compare([...Array(4).fill(full), source], 100000, SERIES), /5번 파일/);
  const complete = file(...Array.from({ length: 2000 }, (_, i) => row("P" + i, 100001)));
  assert.equal(compare([complete, complete], 100000, SERIES).length, 2000);
  assert.throws(() => compare([complete, source], 100000, SERIES), /2번 파일/);
  assert.throws(() => compare([complete, complete + "\n" + row("P1", 1)], 100000, SERIES));
});
