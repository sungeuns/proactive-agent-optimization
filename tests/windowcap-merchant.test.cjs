"use strict";

// No store connections. Use a fixed UTC instant and the same synthetic files as the page.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const Twin = require("../tools/twin.js");
const { inspect, join: attach } = require("../tools/windowcap.js");
const { start, queue } = require("../tools/twin_agent.cjs");

const sample = (name) => readFileSync(join(__dirname, "../examples/twin", name + ".csv"), "utf8");
const baseline = sample("before"),
  current = sample("after"),
  feed = sample("merchant");
const at = Date.parse("2026-12-27T00:00:00Z") / 1000;
const iso = (t) => new Date(t * 1000).toISOString();
const heading = "id,price,sale_price,sale_price_effective_date,availability";
const item = (sku, price, sale, end, unit = "KRW") => [
  sku,
  price + " " + unit,
  sale + " " + unit,
  iso(at - 1) + "/" + iso(end),
  "in_stock",
];
const quilt = (end = at + 7200) => item("AG-QUILT-O", 119000, 99500, end);
const lamp = (end = at + 600) => item("AG-LAMP", 132000, 99000, end);
const csv = (...rows) => [heading, ...rows.map((r) => r.join(","))].join("\r\n");
const lookup = (text = feed, t = at, kind = "csv") => inspect(baseline, current, "KRW", text, kind, t);
const sorted = (rows) => rows.map((r) => r.before);
const checked = (text, t = at) => sorted(lookup(text, t).priorities);
const scope = { store: "practice-store", currency: "KRW" };
const session = (extra = {}, saved) =>
  start(
    {
      ...scope,
      baseline,
      approved: [1, 2, 3],
      registeredAt: at - 10,
      expiresAt: at + 3600,
      maxAge: 900,
      priority: "deadline",
      nextIn: 600,
      margin: 0,
      ...extra,
    },
    saved,
  );
const snapshot = (t = at, extra = {}) => ({
  ...scope,
  current,
  observedAt: t,
  now: t,
  limit: 1,
  schedule: { ...scope, confirmed: true, text: feed, kind: "csv", observedAt: t },
  ...extra,
});
const saved = (s) => JSON.parse(JSON.stringify(s.checkpoint()));

test("example deadlines identify only independent drops, in UTC order, without exporting feed fields", () => {
  const expected = {
    eligible: 2,
    matched: 2,
    unlinked: 0,
    priorities: [
      { before: 3, after: 3, end: at + 600 },
      { before: 1, after: 1, end: at + 7200 },
    ],
  };
  assert.deepEqual(lookup(), expected);
  assert.deepEqual(lookup("\uFEFF" + feed.replaceAll(",", "\t"), at, "tsv"), expected);
  const { priorities, ...comparison } = attach(baseline, current, "KRW", feed, "csv", at);
  assert.deepEqual(priorities, expected.priorities);
  assert.deepEqual(comparison, Twin.compare(baseline, current, "KRW"));
  assert.doesNotMatch(JSON.stringify(lookup()), /AG-|QUILT|KRW|99500|99000/);
  // Row 2 only gained a compare-at price. Row 4 currently has no stock.
  const noDrop = csv(item("AG-QUILT-S", 109000, 109000, at + 1), item("AG-FLASK", 32000, 26500, at + 1));
  assert.deepEqual(lookup(noDrop), { eligible: 2, matched: 0, unlinked: 2, priorities: [] });
});

test("SKU and option must both match even when positions reverse and both options drop", () => {
  const header =
    "Handle,Published,Status,SKU,Option1 name,Option1 value,Price,Compare-at price,Inventory tracker,Inventory quantity";
  const old = header + "\ncoat,TRUE,active,A,색,검정,130,,shopify,3\ncoat,,,B,,남색,160,,shopify,3";
  const revised = header + "\ncoat,TRUE,active,B,색,남색,110,,shopify,4\ncoat,,,A,,검정,90,130,shopify,1";
  const text = csv(item("B", 160, 110, at + 60), item("A", 130, 90, at + 60));
  const read = (body) => inspect(old, body, "KRW", text, "csv", at);
  assert.deepEqual(read(revised).priorities, [
    { before: 1, after: 2, end: at + 60 },
    { before: 2, after: 1, end: at + 60 },
  ]);
  for (const variant of [
    revised.replace("남색", "흰색"),
    revised.replace("shopify,4", "shopify,0"),
    revised.replace("110,,", "110.2,,"),
    revised.replace("active,B", "active,C"),
  ]) {
    assert.deepEqual(read(variant).priorities, [{ before: 1, after: 2, end: at + 60 }]);
  }
  assert.deepEqual(read(revised.replace("TRUE", "FALSE")).priorities, []);
  assert.deepEqual(read(revised.replace("active,B", "active,A")).priorities, []);
  const timed = session({ baseline: old, approved: [2, 1] });
  const task = timed.plan(snapshot(at, { current: revised, schedule: { ...snapshot().schedule, text } }));
  assert.deepEqual(
    task.map((x) => [x.before, x.after, x.checkBefore]),
    [[2, 1, at + 60]],
  );
});

test("start is inclusive, end is exclusive, timezone and fractional boundaries must be explicit", () => {
  const base = lamp();
  base[3] = "2026-12-27T09:00:00+0900/2026-12-26T16:10-08:00";
  for (const [delta, expected] of [
    [-1, []],
    [0, [3]],
    [599, [3]],
    [600, []],
    [601, []],
  ]) {
    assert.deepEqual(checked(csv(base), at + delta), expected);
  }
  for (const bad of [
    "2026-12-27T00:00:00",
    "2026-12-26T12:00:00-0000",
    "2026-12-26T21:00:00+14:01",
    "2026-12-26T12:00:00.1Z",
    "2026-11-31T12:00:00Z",
    "2026-12-26T24:00:00Z",
    iso(at + 1),
    iso(at + 600),
    "",
    iso(at) + "/" + iso(at - 2),
  ]) {
    const row = lamp();
    row[3] = bad + "/" + iso(at + 600);
    assert.deepEqual(checked(csv(row, quilt())), [1], bad);
  }
  for (const invalid of [-1, at + 0.01, NaN, Infinity, String(at), null, Number.MAX_SAFE_INTEGER + 1]) {
    assert.throws(() => lookup(feed, invalid));
  }
});

test("money requires two exact prices, the common currency and representable minor units", () => {
  for (const unit of ["KRW", "JPY", "MYR", "USD", "EUR"]) {
    const offer = item("AG-LAMP", "132000.00", "99000.0", at + 600, unit);
    const read = (fields) => inspect(baseline, current, unit, csv(fields), "csv", at).matched;
    assert.equal(read(offer), 1);
    for (const [i, wrong] of [
      [1, "131999 " + unit],
      [2, "99001 " + unit],
      [1, "132000"],
      [2, "99000 " + unit.toLowerCase()],
      [2, "99000 " + (unit === "USD" ? "JPY" : "USD")],
      [1, "132000.001 " + unit],
      [1, "1.32e5 " + unit],
      [2, "099000 " + unit],
      [2, "99000.01 " + unit],
    ])
      assert.equal(read(offer.with(i, wrong)), 0, wrong);
  }
  // The exact amounts in cents exceed the safe integer range.
  const before = baseline.replace("132000", "999999999999999.01");
  const after = current.replace("99000", "999999999999999.00");
  const large = item("AG-LAMP", "999999999999999.01", "999999999999999.00", at + 10, "MYR");
  assert.equal(inspect(before, after, "MYR", csv(large), "csv", at).matched, 1);
  assert.equal(inspect(before, after, "MYR", csv(large.with(1, large[2])), "csv", at).matched, 0);
  assert.equal(inspect(before, after, "JPY", csv(large), "csv", at).matched, 0);
});

test("duplicate or visually colliding IDs cannot lend a deadline to the unique neighbor", () => {
  for (const id of ["AG-LAMP", "ag-lamp", "AG-LAMP ", "ＡＧ-LAMP", "AG-\u200bLAMP"]) {
    const duplicate = lamp().with(0, id).with(4, "out_of_stock");
    for (const rows of [
      [lamp(), duplicate],
      [duplicate, lamp()],
      [lamp(), duplicate, lamp()],
    ])
      assert.deepEqual(checked(csv(...rows, quilt())), [1], id);
    if (id !== "AG-LAMP") assert.deepEqual(checked(csv(lamp().with(0, id))), []);
  }
  for (const stock of ["", "backorder", "out_of_stock", "in_stock ", "preorder"])
    assert.deepEqual(checked(csv(lamp().with(4, stock), quilt())), [1]);
  assert.deepEqual(checked(csv(lamp().with(4, "in stock"))), [3]);
});

test("unreleased, malformed and differently scoped records are not merged", () => {
  for (const time of [iso(at + 30), iso(at - 30), "invalid"]) {
    const text = [heading + ",disclosure_date", lamp().join(",") + "," + time, quilt().join(",") + ","].join(
      "\n",
    );
    assert.deepEqual(checked(text), [1]);
  }
  for (const key of ["feed_label", "content_language"]) {
    const text = [heading + "," + key, lamp().join(",") + ",A", quilt().join(",") + ",B"].join("\n");
    assert.throws(() => lookup(text));
  }
  for (const extra of [
    "id",
    "PRICE",
    "salePrice",
    "Sale_Price_Effective_Date",
    "Ａvailability",
    "disclosureDate",
    "feedLabel",
    "Content Language",
  ]) {
    assert.throws(() => lookup(heading + "," + extra + "\n" + lamp().join(",") + ",private"), extra);
  }
});

test("a quoted newline cannot hide a conflicting header, but a multiline title remains data", () => {
  for (const [kind, delimiter] of [
    ["csv", ","],
    ["tsv", "\t"],
  ]) {
    const header = heading
      .split(",")
      .map((k) => '"' + k + '"')
      .join(delimiter);
    const entry = lamp().join(delimiter);
    for (const breakAt of ["\n", "\r\n"]) {
      for (const conflict of ["salePrice", "Availability", "feedLabel", "disclosureDate"]) {
        const names = [header, '"extra' + breakAt + 'column"', conflict].join(delimiter);
        const row = [entry, "metadata", "555 KRW"].join(delimiter);
        assert.throws(() => lookup(names + breakAt + row, at, kind), conflict);
      }
      const body =
        header + delimiter + "title" + breakAt + entry + delimiter + '"private,' + breakAt + 'second line"';
      assert.deepEqual(sorted(lookup(body, at, kind).priorities), [3]);
    }
  }
});

test("wrong delimiter, missing columns, size, row limits and decoding errors are contained", () => {
  for (const kind of ["tsv", "json", "CSV", "", null]) assert.throws(() => lookup(feed, at, kind));
  for (const invalid of [
    feed.replace("sale_price,", "unit_price,"),
    feed.replace("in_stock", "in_stock,extra"),
    feed.replace("AG-LAMP", '"AG-LAMP'),
    feed.replace("AG-LAMP", "AG-\0LAMP"),
    feed.replace("AG-LAMP", "AG-\ufffdLAMP"),
    heading,
    "",
    null,
    {},
  ])
    assert.throws(() => lookup(invalid));
  const padded = heading + ",title\n" + lamp().join(",") + ",";
  const exact = padded + "x".repeat(4 * 1024 * 1024 - padded.length);
  assert.deepEqual(checked(exact), [3]);
  assert.throws(() => lookup(exact + "x"));
  assert.throws(() => lookup(padded + "한".repeat(1400000)));
  const many = Array.from({ length: 1999 }, (_, i) => lamp().with(0, "other" + i));
  assert.deepEqual(checked(csv(...many, lamp())), [3]);
  assert.throws(() => lookup(csv(...many, lamp(), quilt())));
});

test("confirmed schedules prioritize the last usable turn, with no extra authority or price changes", () => {
  const urgent = session().plan(snapshot());
  assert.deepEqual(urgent, [
    {
      before: 3,
      after: 3,
      kind: "drop",
      from: "132000",
      to: "99000",
      observedAt: at,
      checkBefore: at + 600,
    },
  ]);
  assert.deepEqual(sorted(session({ approved: [1, 2] }).plan(snapshot())), [1]);
  assert.deepEqual(sorted(session({ approved: [2] }).plan(snapshot())), []);
  assert.deepEqual(sorted(session({ nextIn: 599 }).plan(snapshot())), [1]);
  assert.deepEqual(sorted(session({ nextIn: 599, margin: 1 }).plan(snapshot())), [3]);
  assert.deepEqual(sorted(session().plan(snapshot(at, { schedule: undefined }))), [1]);
  const badPrice = { ...snapshot().schedule, text: feed.replace("99000 KRW", "98000 KRW") };
  const ordinary = session().plan(snapshot(at, { schedule: badPrice, limit: 2 }));
  assert.deepEqual(sorted(ordinary), [1, 3]);
  assert.equal(ordinary[1].checkBefore, at + 901);
});

test("a deadline valid at observation may expire before planning, inclusive of the safety margin", () => {
  for (const margin of [0, 1, 59]) {
    for (const delta of [-1, 0, 1]) {
      const now = at + 600 - margin + delta;
      const tasks = session({ margin }).plan(snapshot(at, { now, limit: 2 }));
      assert.deepEqual(sorted(tasks), delta < 0 ? [3, 1] : [1]);
      if (delta < 0) assert.equal(tasks[0].checkBefore, at + 600 - margin);
      assert.ok(tasks.every((task) => task.checkBefore > now));
    }
  }
  assert.equal(session({ expiresAt: at + 10 }).plan(snapshot())[0].checkBefore, at + 10);
  assert.equal(session({ maxAge: 4 }).plan(snapshot(at, { now: at + 4 }))[0].checkBefore, at + 5);
  assert.deepEqual(session({ maxAge: 4 }).plan(snapshot(at, { now: at + 5 })), []);
  assert.deepEqual(session({ expiresAt: at + 10 }).plan(snapshot(at, { now: at + 10 })), []);
});

test("a newer observation can change the end but replay cannot change an accepted deadline", () => {
  const active = session();
  const request = (t) =>
    snapshot(t, { schedule: { ...snapshot(t).schedule, text: csv(quilt(at + 4), lamp(at + 3600)) } });
  assert.deepEqual(sorted(active.plan(snapshot())), [3]);
  assert.deepEqual(active.plan(request(at)), []);
  const next = session({}, saved(active));
  assert.deepEqual(next.plan(request(at)), []);
  const [task] = next.plan(request(at + 1));
  assert.equal(task.before, 1);
  assert.equal(task.checkBefore, at + 4);
  assert.deepEqual(sorted(next.plan({ ...request(at + 2), now: at + 4, limit: 2 })), [3]);
  assert.throws(() => next.plan(request(at + 3)));
});

test("invalid schedule is rejected without consuming the eligible export or changing order", () => {
  for (const patch of [
    { confirmed: false },
    { confirmed: 1 },
    { confirmed: "true" },
    { confirmed: undefined },
    { store: "other" },
    { currency: "USD" },
    { observedAt: at + 1 },
    { observedAt: at - 1 },
    { text: null },
    { text: "bad feed" },
    { kind: "json" },
    { kind: undefined },
  ]) {
    const active = session();
    const initial = saved(active);
    assert.throws(() => active.plan(snapshot(at, { schedule: { ...snapshot().schedule, ...patch } })));
    const next = saved(active);
    assert.deepEqual(next.pending, initial.pending);
    assert.equal(next.last, initial.last);
    assert.deepEqual(sorted(active.plan(snapshot())), [3]);
  }
  for (const priority of ["rotation", "fresh"]) assert.throws(() => session({ priority }).plan(snapshot()));
  for (const invalid of [null, false, {}, []])
    assert.throws(() => session().plan(snapshot(at, { schedule: invalid })));
  for (const val of [-1, 1.5, "1", 2592001, Infinity, NaN, null]) {
    assert.throws(() => session({ nextIn: val }));
    assert.throws(() => session({ margin: val }));
  }
  assert.throws(() => session({ nextIn: 0 }));
  assert.throws(() => session({ nextIn: undefined }));
});

test("ties rotate in approval order and keep that order after a restart, replay, removal and stop", () => {
  const text = csv(quilt(at + 20), lamp(at + 20));
  const read = (t) => snapshot(t, { schedule: { ...snapshot(t).schedule, text } });
  const config = { approved: [3, 1, 2], margin: 2, nextIn: 20 };
  const live = session(config);
  assert.deepEqual(sorted(live.plan(read(at))), [3]);
  const state = saved(live);
  assert.deepEqual(state.pending, [1, 2, 3]);
  assert.doesNotMatch(JSON.stringify(state), /AG-|QUILT|lamp|price|schedule|99500|sale_price/);
  const restored = session(config, state);
  for (const change of [{ margin: 3 }, { nextIn: 19 }, { approved: [1, 3, 2] }, { priority: "rotation" }])
    assert.throws(() => session({ ...config, ...change }, state));
  for (const active of [live, restored]) {
    assert.deepEqual(active.plan(read(at)), []);
    assert.deepEqual(sorted(active.plan(read(at + 1))), [1]);
    active.remove(3);
  }
  assert.deepEqual(saved(live), saved(restored));
  const removed = session(config, saved(restored));
  assert.deepEqual(sorted(removed.plan(read(at + 2))), [1]);
  removed.stop();
  assert.deepEqual(session(config, saved(removed)).plan(read(at + 3)), []);
});

test("deadline queue keeps unlinked and later checks in rotation, never reusing an expired slot", () => {
  const tasks = queue([2, 1, 3, 4, 5, 6]),
    lower = new Set(tasks.list());
  const ends = new Map([
    [1, at + 30],
    [2, at + 21],
    [3, at + 20],
    [4, at + 1],
    [5, at + 2],
  ]);
  // A one-second margin puts row 2 inside the horizon and excludes row 4.
  assert.deepEqual(tasks.deadline(lower, 6, ends, at, 20, 1), [5, 3, 2, 1, 6]);
  for (const broken of [-1, 1.1, undefined, null, "5", NaN]) {
    const previous = tasks.list();
    assert.throws(() => tasks.deadline(lower, 1, new Map([[5, broken]]), at, 20, 0));
    assert.deepEqual(tasks.list(), previous);
  }
});
