"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const pages = require("../docs/catch-pages.js");
const { step, exportCSV } = require("../docs/catch-follow.js");

const series = "Store";
const watch = { series, sku: "BOOK", cap: 100, stop: 1_000_000 };
const page = (...tables) => pages.publish({ series, tables }) + "\n";
const line = (base, end, edits) =>
  JSON.stringify(["OfferWatch-Pages-1", series, base, end, edits]) + "\n";
const sync = (raw, at, now = at) => ["sync", now, at, raw];
const peek = (at, now = at) => ["peek", now, at];
const take = (at, now = at) => ["take", now, at];
const clone = (state) => JSON.parse(JSON.stringify(state));
const next = (old, event) => step(clone(old), watch, event);
const review = (observed, total = 99, over_at = 1) => ({
  status: "review",
  over_at,
  observed,
  total,
});
const empty = { status: "empty" };
const initial = [1, { BOOK: 120, PEN: 2 }];
const lower = [2, { BOOK: 99, PEN: 2 }];
const start = page(initial);
const both = start + page(initial, lower);
const baseline = next(null, sync(start, 1)).state;
const pending = next(baseline, sync(both, 2)).state;
const header = "hour,sku,total\n";
const csv = header + "1,BOOK,99\n0,PEN,2\n0,BOOK,120\n1,PEN,2\n2,,\n3,PEN,2";

test("the CSV exporter preserves complete hours, decimal totals, exact LF and optional BOM", () => {
  const expected = [
    '["OfferWatch-Pages-1","Store",0,1,[[1,[["BOOK",120],["PEN",2]]]]]',
    '["OfferWatch-Pages-1","Store",1,3601,[[3601,[["BOOK",99]]]]]',
    '["OfferWatch-Pages-1","Store",3601,7201,[[7201,[["BOOK",null],["PEN",null]]]]]',
    '["OfferWatch-Pages-1","Store",7201,10801,[[10801,[["PEN",2]]]]]',
    "",
  ].join("\n");
  for (const ending of ["\n", "\r\n", "\r"]) {
    const raw = csv.replaceAll("\n", ending);
    assert.equal(exportCSV(series, 1, raw), expected);
    assert.equal(exportCSV(series, 1, "\uFEFF" + raw + ending), expected);
  }
  assert.equal(next(null, sync(expected, 10801)).reply.status, "stored");
});

test("strict ledger bounds, blank snapshots, consecutive hours and canonical numbers", () => {
  for (const bad of [
    null,
    Buffer.from(csv),
    "",
    "\uFEFF\uFEFF" + csv,
    csv + "\n\n",
    csv.replace("hour", "hours"),
    csv.replace("3,PEN,2", "4,PEN,2"),
    csv.replace("3,PEN,2", "168,PEN,2"),
    csv.replace("2,,", "2,," + "\n2,,"),
    csv + "\n2,X,3",
    csv + "\n1,,",
    csv + "\n0,BOOK,123",
    header + "0,A,2\n1,,\n2,,",
    header + "0,,\n1,,\n2,,\n3,,",
    ...[
      "00,A,1",
      "0,lower,1",
      "0,_A,1",
      "0,A,0",
      "0,A,1.0",
      "0,A,01",
      "0,A,-1",
      "0,A,1 ",
      "0,A,1000000000000",
      "0,,2",
      "0,A,",
      "0,A,1,2",
      "0," + "A".repeat(51) + ",1",
    ].map((row) => csv + "\n" + row),
    csv + Array.from({ length: 1999 }, (_, i) => "\n3,A" + i + ",1").join(""),
    " ".repeat(8 * 1024 * 1024 + 1),
  ])
    assert.throws(() => exportCSV(series, 1, bad));
  for (const bad of [0, -1, "1", 1.5, 9_999_999_999 - 10799])
    assert.throws(() => exportCSV(series, bad, csv));
  assert.throws(() => exportCSV("0Store", 1, csv));
  assert.doesNotThrow(() => exportCSV(series, 9_999_999_999 - 10800, csv));
});

test("each length from 128 to 168 hours starts quietly and can be followed and consumed once", () => {
  const ledger =
    header +
    Array.from({ length: 168 }, (_, h) =>
      [h, "BOOK", h % 2 ? 99 : 120].join(","),
    ).join("\n");
  const raw = exportCSV(series, 1, ledger);
  const lines = raw.trimEnd().split("\n");
  assert.equal(lines.length, 168);
  const prefix = (n) => lines.slice(0, n).join("\n") + "\n";
  const hour = (n) => 1 + (n - 1) * 3600;
  for (let n = 128; n <= 168; n++) {
    const at = hour(n);
    const file = prefix(n);
    const opened = next(null, sync(file, at));
    assert.deepEqual(opened.reply, { status: "stored" });
    assert.deepEqual(next(opened.state, take(at)).reply, empty);
    const old = next(null, sync(prefix(n - 1), hour(n - 1))).state;
    const fresh = next(old, sync(file, at));
    const taken = next(fresh.state, take(at));
    assert.deepEqual(taken.reply, n % 2 ? empty : review(at, 99, hour(n - 1)));
    const replay = next(taken.state, sync(file, at));
    assert.deepEqual(replay.reply, { status: "replay" });
    assert.deepEqual(next(replay.state, take(at)).reply, empty);
  }
  const tooLong = sync(raw + line(hour(168), hour(169), []), hour(169));
  assert.throws(() => next(null, tooLong));
  assert.throws(() => next(next(null, sync(raw, hour(168))).state, tooLong));
});

test("a first file never backdates permission, and every later closing observation counts", () => {
  assert.deepEqual(next(next(null, sync(both, 2)).state, peek(2)).reply, empty);
  const late = next(null, sync(start, 1, 3)).state;
  assert.deepEqual(
    next(next(late, sync(both, 2, 3)).state, take(2, 3)).reply,
    empty,
  );
  const noChange = start + line(1, 3, []);
  const drop = noChange + line(3, 4, [[4, [["BOOK", 99]]]]) + line(4, 5, []);
  const fresh = next(late, sync(drop, 5));
  assert.deepEqual(next(fresh.state, peek(5)).reply, review(5, 99, 3));
  const replay = next(fresh.state, sync(drop, 5, 6));
  assert.deepEqual(next(replay.state, take(5, 6)).reply, review(5, 99, 3));
  const expired = next(fresh.state, sync(drop, 5, 10804));
  assert.deepEqual(next(expired.state, take(5, 10804)).reply, empty);
});

test("multi-page suffixes and internal edits match CatchPages including removal and re-entry", () => {
  for (const [boards, expected] of [
    [
      [lower, [3, { BOOK: 99, PEN: 4 }], [4, { BOOK: 94 }], [5, { BOOK: 94 }]],
      review(5, 94),
    ],
    [[lower, [3, {}], [4, { BOOK: 94 }], [5, { BOOK: 94 }]], empty],
    [
      [lower, [3, { BOOK: 113 }], [4, { BOOK: 92 }], [5, { BOOK: 92 }]],
      review(5, 92, 3),
    ],
    [
      [
        [2, { PEN: 12 }],
        [3, { BOOK: 97 }],
        [4, {}],
        [5, {}],
      ],
      empty,
    ],
    [
      [
        [2, { BOOK: 120, PEN: 12 }],
        [3, { BOOK: 99 }],
        [4, { BOOK: 99 }],
        [5, { BOOK: 99 }],
      ],
      review(5, 99, 1),
    ],
  ]) {
    const first = page(initial, ...boards);
    const second = line(5, 6, []);
    const reference = pages.inspect({
      watch,
      events: [
        sync(start.trimEnd(), 1),
        sync(first.trimEnd(), 5, 6),
        sync(second.trimEnd(), 6),
        take(6),
      ],
    });
    const single = next(baseline, sync(start + first, 5));
    assert.deepEqual(next(single.state, take(5)).reply, expected);
    const batch = next(baseline, sync(start + first + second, 6));
    assert.equal(reference.status, "ok");
    assert.deepEqual(
      next(batch.state, take(6)).reply,
      reference.results.at(-1),
    );
  }
});

test("first contact remembers a prior listing even if the closing snapshot is empty", () => {
  const visible =
    both +
    line(2, 3, [
      [
        3,
        [
          ["BOOK", null],
          ["PEN", null],
        ],
      ],
    ]);
  const unseen = line(0, 3, [[3, []]]);
  const batched = line(3, 5, [
    [4, [["BOOK", 120]]],
    [5, [["BOOK", 95]]],
  ]);
  for (const [file, expected] of [
    [visible, review(5, 95, 4)],
    [unseen, empty],
  ]) {
    const registration = next(null, sync(file, 3));
    assert.deepEqual(next(registration.state, peek(3)).reply, empty);
    const follow = next(registration.state, sync(file + batched, 5));
    assert.deepEqual(next(follow.state, take(5)).reply, expected);
  }
  const late = next(null, sync(visible, 3, 5));
  const follow = next(late.state, sync(visible + batched, 5));
  assert.deepEqual(next(follow.state, take(5)).reply, empty);
});

test("unknown, absent and unrelated products cannot fabricate a crossing", () => {
  const blank = line(0, 1, [[1, []]]);
  const missing = next(null, sync(blank, 1)).state;
  const sale = blank + line(1, 2, [[2, [["BOOK", 90]]]]);
  assert.deepEqual(
    next(next(missing, sync(sale, 2)).state, take(2)).reply,
    empty,
  );
  const gone = both + line(2, 3, [[3, [["BOOK", null]]]]);
  const removed = next(pending, sync(gone, 3));
  assert.deepEqual(next(removed.state, take(3)).reply, empty);
  const other = both + line(2, 4, [[3, [["PEN", null]]]]);
  assert.deepEqual(
    next(next(pending, sync(other, 4)).state, take(4)).reply,
    review(4),
  );
});

test("prefix rewrites, stale trusted ends and malformed suffixes fail atomically", () => {
  const before = clone(pending);
  for (const bad of [
    sync(start, 1, 2),
    sync(both, 3),
    sync(both.replaceAll('"PEN",2', '"PEN",1'), 2),
    sync(both.replace('"BOOK",120', '"BOOK",121') + line(2, 3, []), 3),
    sync(both + line(2, 3, []), 4),
    sync(both + line(3, 4, []), 4),
    sync(both + line(2, 3, []) + line(2, 3, []), 3),
    sync(both + line(2, 3, [[3, [["PEN", 5]]]]) + "bad\n", 4),
    ...[
      [[3, [["PEN", 2]]]],
      [[3, [["X", null]]]],
      [[3, [["BOOK", 99]]]],
      [
        [3, [["PEN", null]]],
        [4, [["PEN", null]]],
      ],
      [[3, []]],
      [[2, [["X", 1]]]],
      [[5, [["X", 1]]]],
      [
        [3, [["X", 1]]],
        [3, [["Y", 2]]],
      ],
      [
        [
          3,
          [
            ["X", 1],
            ["A", 2],
          ],
        ],
      ],
      [
        [
          3,
          [
            ["X", 1],
            ["X", 2],
          ],
        ],
      ],
      [[3, [["X", 1, 2]]]],
      [[3, [["x", 1]]]],
      [[3, [["X", 0]]]],
      [[3, [["X", 1.2]]]],
      [[3, [["X", 1000000000000]]]],
      [[3, [["X", "1"]]]],
    ].map((edits) => sync(both + line(2, 4, edits), 4)),
  ]) {
    assert.throws(() => step(pending, watch, bad));
    assert.deepEqual(pending, before);
  }
  assert.deepEqual(next(pending, take(2)).reply, review(2));
});

test("only canonical ASCII opening, bounded LF-terminated pages and a complete chain are accepted", () => {
  for (const file of [
    null,
    "",
    "\n",
    start + "\n",
    start.trimEnd(),
    start.trimEnd() + "\r\n",
    "\uFEFF" + start,
    " " + start,
    start.replace("120", "120.0"),
    start.replace("BOOK", "\\u0042OOK"),
    start.replace("BOOK", "한글"),
    start.replace(series, "Other"),
    start.replace("Pages-1", "Pages-2"),
    line(0, 1, []),
    line(0, 1, [[1, [["BOOK", null]]]]),
    line(0, 1, [[0, []]]),
    line(0, 1, [
      [1, []],
      [1, []],
    ]),
    line(0, 1, [
      [
        1,
        [
          ["A", 1],
          ["A", 1],
        ],
      ],
    ]),
    line(1, 2, []) + start,
    "x".repeat(2 * 1024 * 1024 + 1) + "\n",
    "\n".repeat(32 * 1024 * 1024 + 1),
  ])
    assert.throws(() => next(null, sync(file, 1)));
});

test("the 2000 SKU bound applies after a simultaneous swap and at every intermediate instant", () => {
  const rows = (prefix, n, total) =>
    Array.from({ length: n }, (_, i) => [
      prefix + String(i).padStart(4, "0"),
      total,
    ]);
  const full = line(0, 1, [[1, rows("Z", 2000, 1)]]);
  const two = [...rows("A", 2000, 1), ...rows("Z", 2000, null)];
  const three = [...rows("A", 2000, null), ...rows("Z", 2000, 1)];
  const many = [
    [2, two],
    [3, three],
    [4, rows("Z", 2000, null)],
  ];
  assert.doesNotThrow(() => next(null, sync(full + line(1, 4, many), 4)));
  assert.throws(() =>
    next(null, sync(line(0, 1, [[1, rows("Z", 2001, 1)]]), 1)),
  );
  assert.throws(() =>
    next(null, sync(full + line(1, 5, [...many, [5, [["A", 1]]]]), 5)),
  );
  assert.throws(() =>
    next(
      null,
      sync(
        full +
          line(1, 3, [
            [2, [["A", 2]]],
            [3, [["A", null]]],
          ]),
        3,
      ),
    ),
  );
  const edits = Array.from({ length: 128 }, (_, i) => [2 + i, [["A", i + 1]]]);
  assert.doesNotThrow(() =>
    next(null, sync(start + line(1, 128, edits.slice(0, 127)), 128)),
  );
  assert.throws(() => next(null, sync(start + line(1, 129, edits), 129)));
});

test("stable watch, independent clocks, take-once, inclusive lifetime and terminal erasure", () => {
  for (const bad of [
    { sku: "book" },
    { sku: "OTHER" },
    { cap: 200 },
    { stop: 100 },
    { series: "Other" },
    { extra: 1 },
  ]) {
    assert.throws(() => step(pending, { ...watch, ...bad }, peek(2)));
    assert.throws(() => step(pending, { ...watch, ...bad }, sync(both, 2)));
    assert.throws(() =>
      step(pending, { ...watch, ...bad }, sync(both + line(2, 3, []), 3)),
    );
  }
  assert.throws(() => step(null, { ...watch, sku: "book" }, sync(start, 1)));
  assert.throws(() => next(null, sync(start, 1, watch.stop)));
  assert.throws(() => next(null, peek(1)));
  const later = next(pending, peek(2, 10)).state;
  for (const event of [
    peek(2, 9),
    take(1, 10),
    sync(both, 2, 9),
    sync(both, 2, 1),
    sync(both, 2, 10.1),
    sync(both, 2, 1e10),
    ["withdraw", 1],
    ["peek", 10],
    ["other"],
  ])
    assert.throws(() => next(later, event));
  const taken = next(later, take(2, 10801));
  assert.deepEqual(taken.reply, review(2));
  assert.deepEqual(next(taken.state, take(2, 10801)).reply, empty);
  assert.deepEqual(next(later, take(2, 10802)).reply, empty);
  assert.deepEqual(next(later, sync(both, 2, watch.stop)), {
    state: { closed: "expired" },
    reply: { status: "expired" },
  });
  const closed = next(later, ["withdraw"]);
  assert.deepEqual(closed, {
    state: { closed: "withdrawn" },
    reply: { status: "withdrawn" },
  });
  assert.deepEqual(next(closed.state, take(2, 11)), closed);
  assert.deepEqual(next(closed.state, sync(both, 2, 11)), closed);
});

test("offline browser and CommonJS agree across a JSON state round-trip", () => {
  const window = {};
  for (const name of ["reader", "carry", "pages", "follow"])
    runInNewContext(
      readFileSync(require.resolve("../docs/catch-" + name + ".js"), "utf8"),
      { window, TextEncoder },
    );
  const follow = window.CatchFollow;
  assert.deepEqual(Object.keys(follow).sort(), ["exportCSV", "step"]);
  assert.equal(follow.exportCSV(series, 1, csv), exportCSV(series, 1, csv));
  const browser = follow.step(clone(baseline), watch, sync(both, 2));
  assert.deepEqual(clone(browser.state), pending);
  assert.deepEqual(next(browser.state, take(2)).reply, review(2));
});
