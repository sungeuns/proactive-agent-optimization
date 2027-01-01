"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const { publish, inspect } = require("../docs/catch-pages.js");

const series = "Store";
const watch = { series, sku: "BOOK", cap: 100, stop: 30000 };
const page = (...tables) => publish({ series, tables });
const body = (base, end, edits) =>
  JSON.stringify(["OfferWatch-Pages-1", series, base, end, edits]);
const sync = (raw, at, now = at) => ["sync", now, at, raw];
const peek = (at, now = at) => ["peek", now, at];
const take = (at, now = at) => ["take", now, at];
const rejection = { status: "reject" };
const empty = { status: "empty" };
const stored = { status: "stored" };
const replay = { status: "replay" };
const review = (observed, total, over_at = 1) => ({
  status: "review",
  observed,
  total,
  over_at,
});
const high = [1, { BOOK: 120 }];
const low = [2, { BOOK: 99 }];
const start = sync(page(high), 1);
const entry = sync(page(high, low), 2);

function receive(...events) {
  const reply = inspect({ watch, events });
  assert.equal(reply.status, "ok");
  assert.equal(reply.results.length, events.length);
  return reply.results;
}

test("opening and changes have canonical ASCII order, explicit unknowns and a closing clock", () => {
  const initial = [1, { PEN: 11, 2: 12, BOOK: 120, 10: 13 }];
  assert.equal(page([1, {}]), body(0, 1, [[1, []]]));
  assert.equal(
    page(initial),
    body(0, 1, [
      [
        1,
        [
          ["10", 13],
          ["2", 12],
          ["BOOK", 120],
          ["PEN", 11],
        ],
      ],
    ]),
  );
  assert.equal(page(initial, [2, initial[1]]), body(1, 2, []));
  const after = { PEN: 10, 2: 12, ZIP: 15 };
  assert.equal(
    page(initial, [2, initial[1]], [3, after], [4, after]),
    body(1, 4, [
      [
        3,
        [
          ["10", null],
          ["BOOK", null],
          ["PEN", 10],
          ["ZIP", 15],
        ],
      ],
    ]),
  );
});

test("a page spanning an outage recovers a hidden rebound and the newest total", () => {
  const opening = [1, { BOOK: 99 }];
  const rows = [
    opening,
    [5, { BOOK: 120 }],
    [7, { BOOK: 99 }],
    [12, { BOOK: 98 }],
  ];
  for (let t = 13; t < 113; t++) rows.push([t, { BOOK: 98, PEN: t }]);
  rows.push([907, { BOOK: 98, PEN: 112 }]);
  const update = sync(page(...rows), 907);
  assert.deepEqual(
    receive(
      sync(page(opening), 1),
      update,
      peek(907),
      update,
      take(907),
      update,
      take(907),
    ),
    [
      stored,
      stored,
      review(907, 98, 5),
      replay,
      review(907, 98, 5),
      replay,
      empty,
    ],
  );
});

test("empty pages confirm the end but unrelated edits cannot advance a watch within a page", () => {
  const mixed = sync(
    page(high, [2, { BOOK: 120, PEN: 3 }], [3, { BOOK: 99, PEN: 1 }]),
    3,
  );
  const quiet = sync(
    page([3, { BOOK: 99, PEN: 1 }], [4, { BOOK: 99, PEN: 1 }]),
    4,
  );
  const extra = sync(page([4, { BOOK: 99, PEN: 1 }], [5, { BOOK: 98 }]), 5);
  assert.deepEqual(
    receive(start, mixed, peek(3), quiet, take(4), extra, take(5)),
    [stored, stored, review(3, 99), stored, review(4, 99), stored, empty],
  );
});

test("missing price breaks continuity, a later new crossing is eligible", () => {
  const missing = sync(page(low, [3, {}], [4, { BOOK: 99 }]), 4);
  const next = sync(
    page([4, { BOOK: 99 }], [5, { BOOK: 101 }], [6, { BOOK: 100 }]),
    6,
  );
  assert.deepEqual(receive(start, entry, missing, take(4), next, take(6)), [
    stored,
    stored,
    stored,
    empty,
    stored,
    review(6, 100, 5),
  ]);
  const absent = sync(page([1, {}]), 1);
  const initial = sync(page([1, {}], [2, { BOOK: 120 }], [3, { BOOK: 99 }]), 3);
  // The first confirmed price registers at receipt time, not retroactively.
  assert.deepEqual(receive(absent, initial, take(3)), [stored, stored, empty]);
  assert.deepEqual(receive(sync(start[3], 1, 2), entry, peek(2)).at(-1), empty);
});

test("the age limit applies at receipt and on replay, including after an unchanged close", () => {
  const quiet = sync(page(low, [3, { BOOK: 99 }]), 3);
  for (const now of [10801, 10802]) {
    const expected = now === 10801 ? review(3, 99) : empty;
    const late = sync(quiet[3], 3, now);
    assert.deepEqual(
      receive(start, entry, late, peek(3, now)).at(-1),
      expected,
    );
    assert.deepEqual(
      receive(start, entry, quiet, late, take(3, now)).slice(-2),
      [replay, expected],
    );
  }
  const oldRise = sync(
    page(high, [12, { BOOK: 130 }], [11000, { BOOK: 90 }]),
    11000,
  );
  assert.deepEqual(receive(start, oldRise, take(11000)).at(-1), empty);
});

test("different raw page at the same end conflicts even if the observed SKU matches", () => {
  const alternate = sync(page(high, [2, { BOOK: 99, PEN: 2 }]), 2);
  const later = sync(page(low, [3, { BOOK: 98 }]), 3);
  for (const [closing, status] of [
    [alternate, "conflict"],
    [["withdraw"], "withdrawn"],
    [sync(entry[3], 2, watch.stop), "expired"],
  ]) {
    assert.deepEqual(
      receive(start, entry, closing, later, take(3), ["withdraw"]).slice(2),
      [{ status }, { status }, { status }, { status: "withdrawn" }],
    );
    assert.deepEqual(
      inspect({ watch, events: [start, entry, closing, sync("[", 3)] }),
      rejection,
    );
  }
});

test("a new page must begin exactly at the prior close and include genuine watched changes", () => {
  for (const events of [
    [entry],
    [start, sync(page(low), 2)],
    [start, sync(page(low, [3, { BOOK: 80 }]), 3)],
    [start, entry, sync(page(high, [3, { BOOK: 80 }]), 3)],
    [start, entry, sync(start[3], 1, 3)],
    [start, sync(body(1, 2, [[2, [["BOOK", 120]]]]), 2)],
    [
      start,
      sync(
        body(1, 3, [
          [2, [["BOOK", null]]],
          [3, [["BOOK", null]]],
        ]),
        3,
      ),
    ],
    [
      start,
      sync(
        body(1, 3, [
          [2, [["BOOK", 99]]],
          [3, [["BOOK", 99]]],
        ]),
        3,
      ),
    ],
    [start, entry, peek(1, 2)],
    [start, sync(entry[3], 2, 1)],
    [start, sync(entry[3], 3)],
    [start, peek(1, 3), entry],
    [start, entry, peek(2, 3), entry],
  ])
    assert.deepEqual(inspect({ watch, events }), rejection);
});

test("malformed edits, noncanonical values and corrupted other products reject the entire case", () => {
  const valid = [[2, [["BOOK", 99]]]];
  for (const raw of [
    "",
    "  ",
    "[]",
    entry[3] + " ",
    entry[3].replace("99", "99.0"),
    entry[3].replace("99", "9.9e1"),
    entry[3].replace(series, "Other"),
    entry[3].replace("Pages-1", "Pages-2"),
    body(0, 2, []),
    body(0, 2, [[1, []]]),
    body(0, 2, [[2, [["BOOK", null]]]]),
    body(1, 2, [[1, []]]),
    body(1, 2, [[2, []]]),
    body(1, 2, [...valid, ...valid]),
    body(1, 2, [[3, [["BOOK", 99]]]]),
    body(1, 2, [
      [
        2,
        [
          ["PEN", 99],
          ["BOOK", 99],
        ],
      ],
    ]),
    body(1, 2, [
      [
        2,
        [
          ["BOOK", 99],
          ["BOOK", 98],
        ],
      ],
    ]),
    body(1, 2, [
      [
        2,
        [
          ["BOOK", 99],
          ["PEN", 0],
        ],
      ],
    ]),
    body(1, 2, [
      [
        2,
        [
          ["BOOK", 99],
          ["pen", 2],
        ],
      ],
    ]),
    body(1, 2, [[2, [["PEN", true]]]]),
    body(false, 2, valid),
    body(-1, 2, valid),
    body(2, 2, valid),
    body(1, 2, {}),
    body(1, 2, [[2, [["PEN"]]]]),
    body(1, 2, [[2, [["PEN", 10, 11]]]]),
    body(1, 2, [[2, [["X".repeat(51), 2]]]]),
    body(1, 2, [[2, [["PEN", 1_000_000_000_000]]]]),
    " ".repeat(2 * 1024 * 1024 + 1),
  ])
    assert.deepEqual(
      inspect({ watch, events: [start, entry, sync(raw, 2)] }),
      rejection,
    );
});

test("publisher rejects invalid snapshots and identifiers including the baseline", () => {
  for (const sku of ["Book", "_BOOK", "한글", "A ", "A".repeat(51)]) {
    assert.throws(() => page([1, { [sku]: 120 }], low));
    assert.deepEqual(
      inspect({ watch: { ...watch, sku }, events: [start] }),
      rejection,
    );
  }
  for (const invalid of [
    {},
    { series, tables: [high], extra: 1 },
    { series: "2x", tables: [high] },
    { series: "X".repeat(49), tables: [high] },
    { series, tables: [] },
  ])
    assert.throws(() => publish(invalid));
  for (const tables of [
    [high, high],
    [low, high],
    [[0, {}]],
    [[10_000_000_000, {}]],
    [[1, []]],
    [[1, null]],
    [[1, {}, 1]],
    [[1, new Date()]],
    ...[0, null, -1, NaN, 1.1, "2", true, 1_000_000_000_000].map((v) => [
      [1, { BOOK: v }],
    ]),
  ])
    assert.throws(() => page(...tables));
  assert.doesNotThrow(() =>
    page([9_999_999_999, { ["X".repeat(50)]: 999_999_999_999 }]),
  );
});

test("seller and consumer enforce snapshot, time and overall edit bounds, counting removals", () => {
  const items = (prefix, n) =>
    Object.fromEntries(
      Array.from({ length: n }, (_, i) => [
        prefix + String(i).padStart(4, "0"),
        i + 1,
      ]),
    );
  const a = items("A", 2000),
    b = items("B", 2000);
  const opening = sync(page([1, a]), 1);
  const tables = [
    [1, a],
    [2, b],
    [3, a],
    [4, {}],
  ];
  const allowed = page(...tables);
  assert.deepEqual(receive(opening, sync(allowed, 4)), [stored, stored]);
  assert.throws(() => page(...tables, [5, { BOOK: 100 }]));
  assert.throws(() => page([1, items("A", 2001)]));
  const rows = JSON.parse(allowed)[4];
  const times = Array.from({ length: 129 }, (_, i) => [i + 1, { BOOK: i + 1 }]);
  assert.doesNotThrow(() => page(...times.slice(0, 128)));
  assert.throws(() => page(...times));
  for (const events of [
    [sync(body(0, 1, [[1, Object.entries(items("A", 2001))]]), 1)],
    [opening, sync(body(1, 2, [[2, Object.entries(items("C", 4001))]]), 2)],
    [opening, sync(body(1, 5, [...rows, [5, [["BOOK", 1]]]]), 5)],
    [
      opening,
      sync(
        body(
          1,
          129,
          times.slice(1).map(([t]) => [t, [["PEN", t]]]),
        ),
        129,
      ),
    ],
  ])
    assert.deepEqual(inspect({ watch, events }), rejection);
});

test("only exact bounded calls are accepted", () => {
  const valid = { watch, events: [start] };
  for (const bad of [
    null,
    {},
    [],
    { ...valid, extra: 0 },
    { ...valid, watch: { ...watch, cap: 0 } },
    { ...valid, watch: { ...watch, stop: 1 } },
    { ...valid, watch: { ...watch, extra: 0 } },
    ...[
      [],
      Array(129).fill(start),
      [take(1)],
      [["withdraw"]],
      [start, ["take", 1, 1, 0]],
      [start, ["other"]],
    ].map((events) => ({ watch, events })),
  ])
    assert.deepEqual(inspect(bad), rejection);
  assert.equal(receive(...Array(128).fill(start)).length, 128);
});

test("the offline browser interface and CommonJS agree on the two public operations", () => {
  const window = {};
  for (const name of ["reader", "carry", "pages"]) {
    const path = require.resolve("../docs/catch-" + name + ".js");
    runInNewContext(readFileSync(path, "utf8"), { window, TextEncoder });
  }
  assert.deepEqual(Object.keys(window.CatchPages).sort(), [
    "inspect",
    "publish",
  ]);
  assert.equal(
    window.CatchPages.publish({ series, tables: [high, low] }),
    entry[3],
  );
  const call = { watch, events: [start, entry, take(2)] };
  assert.equal(
    JSON.stringify(window.CatchPages.inspect(call)),
    JSON.stringify(inspect(call)),
  );
});
