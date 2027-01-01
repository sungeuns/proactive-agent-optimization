"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { once } = require("node:events");
const { text } = require("node:stream/consumers");
const { Worker } = require("node:worker_threads");
const { runInNewContext } = require("node:vm");
const script = require.resolve("../docs/catch-reader.js");
const { inspect, parse, step } = require(script);

const watch = { series: "Store", sku: "BOOK", cap: 100, stop: 30_000 };
const wire = (times, rows, series = "Store") =>
  JSON.stringify(["OfferWatch-Run-1", series, times, rows]);
const sync = (times, prices, now = times.at(-1)) => [
  "sync",
  now,
  times.at(-1),
  wire(times, prices ? [["BOOK", prices]] : []),
];
const first = sync([1], [110]);
const next = sync([1, 2], [110, 100]);
const review = { status: "review", observed: 2, over_at: 1, total: 100 };
const reject = { status: "reject" };

function expect(events, ...replies) {
  assert.deepEqual(inspect({ watch, events }), {
    status: "ok",
    results: replies.map((r) => (typeof r === "string" ? { status: r } : r)),
  });
}

test("accepts the wire example and never offers a review on registration", () => {
  const body =
    '["OfferWatch-Run-1","Store",[1,2,3],[["BOOK",[99000,120000,99000]],["PEN",[7000]]]]';
  assert.deepEqual(
    inspect({
      watch: { stop: 120, cap: 100000, sku: "BOOK", series: "Store" },
      events: [
        ["sync", 3, 3, body],
        ["peek", 3, 3],
      ],
    }),
    { status: "ok", results: [{ status: "stored" }, { status: "empty" }] },
  );
});

test("replay preserves a review, take consumes it, and later replay cannot restore it", () => {
  expect(
    [
      first,
      next,
      ["peek", 2, 2],
      next,
      ["take", 3, 2],
      ["sync", 4, 2, next[3]],
      ["peek", 4, 2],
    ],
    "stored",
    "stored",
    review,
    "replay",
    review,
    "replay",
    "empty",
  );
});

test("waiting ends on first exact SKU presence, registered at the local clock", () => {
  expect(
    [
      ["sync", 1, 1, wire([1], [["book", [105]]])],
      sync([1, 2], null),
      sync([2, 3], [105], 5),
      sync([3, 4], [105, 90], 5),
      ["peek", 5, 4],
      sync([4, 5, 6], [90, 115, 95]),
      ["peek", 6, 6],
    ],
    "stored",
    "stored",
    "stored",
    "stored",
    "empty",
    "stored",
    { status: "review", observed: 6, over_at: 5, total: 95 },
  );
});

test("selects the latest qualifying high and clears it at every newer sync", () => {
  expect(
    [
      first,
      sync([1, 2, 3, 4, 5], [110, 90, 101, 100, 98]),
      ["peek", 5, 5],
      sync([3, 4, 5, 6], [101, 100, 98, 95]),
      ["take", 6, 6],
    ],
    "stored",
    "stored",
    { status: "review", observed: 5, over_at: 3, total: 98 },
    "stored",
    "empty",
  );
  expect(
    [first, next, sync([2, 3], [100, 115]), ["peek", 3, 3]],
    "stored",
    "stored",
    "stored",
    "empty",
  );
});

test("the age limit is inclusive at both creation and retrieval", () => {
  expect(
    [
      first,
      sync([1, 2], [110, 100], 10801),
      ["peek", 10801, 2],
      ["sync", 10802, 2, next[3]],
      ["take", 10802, 2],
    ],
    "stored",
    "stored",
    review,
    "replay",
    "empty",
  );
  expect(
    [first, sync([1, 2], [110, 100], 10802), ["peek", 10802, 2]],
    "stored",
    "stored",
    "empty",
  );
  expect([first, next, ["take", 10802, 2]], "stored", "stored", "empty");
});

test("disjoint history, absence and gaps never imply a crossing", () => {
  expect(
    [first, sync([2, 3], [110, 90]), ["take", 3, 3]],
    "stored",
    "stored",
    "empty",
  );
  expect(
    [first, sync([1, 2, 3], [90]), ["take", 3, 3]],
    "stored",
    "stored",
    "empty",
  );
  expect(
    [first, sync([1, 2], null), sync([2, 3, 4], [115, 95]), ["take", 4, 4]],
    "stored",
    "stored",
    "stored",
    "empty",
  );
  // An independently observed pair after a gap is right-aligned to times 3,4.
  expect(
    [first, sync([1, 2, 3, 4], [115, 95]), ["take", 4, 4]],
    "stored",
    "stored",
    { status: "review", observed: 4, over_at: 3, total: 95 },
  );
});

test("overlap checks exact shared timing and the complete carried price suffix", () => {
  const base = sync([2, 4, 6], [120, 110]);
  expect(
    [base, sync([2, 4, 6, 8], [120, 110, 100]), ["peek", 8, 8]],
    "stored",
    "stored",
    { status: "review", observed: 8, over_at: 6, total: 100 },
  );
  expect([base, sync([6, 8], [110, 100])], "stored", "stored");
  for (const event of [
    sync([1, 2, 4, 6, 8], [120, 110, 90]),
    sync([3, 4, 6, 8], [120, 110, 90]),
    sync([2, 6, 8], [110, 90]),
    sync([2, 4, 5, 6, 8], [120, 110, 90]),
    sync([4, 8], [120, 90]),
    sync([4, 6, 8], [119, 110, 90]),
    sync([2, 4, 6, 8], [130, 120, 110, 90]),
    sync([2, 4, 6, 8], [110, 90]),
    sync([4, 6, 8], [90]),
  ])
    assert.deepEqual(inspect({ watch, events: [base, event] }), reject);
  assert.deepEqual(inspect({ watch, events: [sync([1], null), next] }), reject);
});

test("malformed input cannot cause a conflict, and a valid change in any row can", () => {
  const state = step(null, watch, first).state;
  const before = JSON.stringify(state);
  assert.throws(
    () => step(state, watch, ["sync", 2, 1, first[3] + " "]),
    /^Error: Invalid input$/,
  );
  assert.equal(JSON.stringify(state), before);
  const changed = [
    "sync",
    1,
    1,
    wire(
      [1],
      [
        ["BOOK", [110]],
        ["PEN", [20]],
      ],
    ),
  ];
  assert.deepEqual(step(state, watch, changed), {
    state: { closed: "conflict" },
    reply: { status: "conflict" },
  });
  expect(
    [
      first,
      changed,
      ["sync", 2, 2, "?"],
      ["peek", 1, 1],
      ["withdraw"],
      ["withdraw"],
      next,
    ],
    "stored",
    "conflict",
    "conflict",
    "conflict",
    "withdrawn",
    "withdrawn",
    "withdrawn",
  );
});

test("expiration precedes packet and latest-observation checks, with outer validation retained", () => {
  expect(
    [first, ["sync", 30000, 2, "?"], ["take", 1, 1], ["withdraw"]],
    "stored",
    "expired",
    "expired",
    "withdrawn",
  );
  expect([next, ["peek", 30000, 1]], "stored", "expired");
  const closed = step(step(null, watch, first).state, watch, [
    "withdraw",
  ]).state;
  assert.deepEqual(closed, { closed: "withdrawn" });
  const limit = "é".repeat(1048576);
  assert.equal(
    step(closed, watch, ["sync", 1, 1, limit]).reply.status,
    "withdrawn",
  );
  for (const event of [
    ["sync", 1, 1, limit + "a"],
    ["sync", 1, 1, ""],
    ["sync", 1, 1, 3],
    ["peek", 1, 2],
    ["take", 1, 0],
    ["peek", 10000000000, 1],
    ["withdraw", 1],
    ["idle", 1, 1],
  ])
    assert.throws(() => step(closed, watch, event));
});

test("rejects the entire call on shape, range, clock or ordering errors", () => {
  const events = [first];
  for (const call of [
    null,
    [],
    {},
    { watch, events, extra: 0 },
    ...[
      { sku: "_item" },
      { sku: "x".repeat(51) },
      { series: "1Store" },
      { series: "S".repeat(49) },
      { cap: 0 },
      { cap: 1e12 },
      { stop: 1e10 },
      { stop: "10" },
      { stop: 1 },
      { extra: true },
    ].map((change) => ({ watch: { ...watch, ...change }, events })),
    ...[
      [],
      Array(129).fill(first),
      [["withdraw"]],
      [["peek", 1, 1]],
      [["take", 1, 1]],
      [[...first, 1]],
      [first, ["sync", 2, 3, next[3]]],
      [first, ["peek", 2, 2]],
      [first, ["peek", 3, 1], next],
      [next, ["sync", 3, 1, first[3]]],
      [first, ["sync", 2.5, 2, next[3]]],
      [first, ["take", 1, 1], ["withdraw"], ["peek", 0, 0]],
    ].map((events) => ({ watch, events })),
  ])
    assert.deepEqual(inspect(call), reject);
  assert.equal(
    inspect({ watch, events: Array(128).fill(first) }).results.length,
    128,
  );
});

test("strict packet bytes, limits, row ordering, and validation of unused rows", () => {
  const body = first[3];
  for (const invalid of [
    "",
    " ",
    "{",
    body + "\n",
    " " + body,
    body + "x",
    body.replace("BOOK", "B\\u004fOK"),
    ...[
      "110.0",
      "11e1",
      "0110",
      "110.000000000000001",
      "0",
      "-110",
      "1000000000000",
    ].map((n) => body.replace("110", n)),
    body.replace("Run-1", "Run-2"),
    body.slice(0, -1) + ",1]",
    wire([2], []),
    wire([], []),
    wire([0, 1], []),
    wire([1, 1], []),
    wire([2, 1], []),
    wire([1], [], "store"),
    ...[
      [
        ["BOOK", [110]],
        ["PEN", []],
      ],
      [
        ["BOOK", [110]],
        ["PEN", [0]],
      ],
      [
        ["BOOK", [110]],
        ["PEN", [1, 2]],
      ],
      [
        ["BOOK", [110]],
        ["PEN", [1], 2],
      ],
      [
        ["BOOK", [110]],
        ["PEN", [1]],
        ["book", [110]],
      ],
      [
        ["B", [1]],
        ["A", [1]],
      ],
      [
        ["A", [1]],
        ["A", [1]],
      ],
      [["한", [1]]],
      [[".A", [1]]],
      [["A".repeat(51), [1]]],
      [["BOOK", ["110"]]],
      null,
      {},
      Array.from({ length: 2001 }, (_, i) => [
        "A" + String(i).padStart(4, "0"),
        [1],
      ]),
    ].map((rows) => wire([1], rows)),
  ])
    assert.throws(() => parse(invalid, "Store", 1));
  assert.throws(() => parse(wire([1, 2, 3, 4, 5, 6, 7, 8, 9], []), "Store", 9));
  const series = "A".repeat(48);
  const rows = Array.from({ length: 2000 }, (_, i) => [
    String(i).padStart(50, "0"),
    [999999999999],
  ]);
  const max = wire([1, 2, 3, 4, 5, 6, 7, 9999999999], rows, series);
  assert.doesNotThrow(() => parse(max, series, 9999999999));
});

test("a handle cannot be forged or rebound to a different event, series or body", () => {
  const handle = parse(first[3], "Store", 1);
  assert.deepEqual(Object.keys(handle), []);
  assert.ok(Object.isFrozen(handle));
  assert.throws(() => step(null, watch, first, {}));
  assert.throws(() => step(null, watch, first, null));
  assert.throws(() => step(null, { ...watch, series: "Other" }, first, handle));
  assert.throws(() => step(null, watch, ["sync", 2, 2, first[3]], handle));
  assert.throws(() => step(null, watch, sync([1], [115]), handle));
  const saved = step(null, watch, first, handle).state;
  assert.throws(() => step(saved, watch, ["peek", 1, 1], handle));
  assert.throws(() => step(saved, { ...watch, cap: 90 }, next));
});

test("browser export reuses one parse across independent watches", () => {
  const window = {};
  let count = 0;
  runInNewContext(readFileSync(script, "utf8"), {
    window,
    TextEncoder,
    JSON: {
      stringify: JSON.stringify,
      parse(value) {
        count++;
        return JSON.parse(value);
      },
    },
  });
  const browser = window.CatchReader;
  const one = browser.parse(first[3], "Store", 1);
  const two = browser.parse(next[3], "Store", 2);
  for (let cap = 1; cap <= 150; cap++) {
    const local = { ...watch, cap };
    const saved = browser.step(null, local, first, one).state;
    const current = browser.step(saved, local, next, two).state;
    const { reply } = browser.step(current, local, ["take", 2, 2]);
    assert.equal(reply.status, cap >= 100 && cap < 110 ? "review" : "empty");
  }
  assert.equal(count, 2);
});

test("JSON state round-trips without mutating previous state or aliasing a peek reply", () => {
  const saved = step(null, watch, first).state;
  const current = JSON.parse(JSON.stringify(step(saved, watch, next).state));
  const before = JSON.stringify(current);
  const { reply } = step(current, watch, ["peek", 3, 2]);
  reply.total = 42;
  assert.throws(() => step(current, watch, sync([2, 3], [90, 105])));
  const consumed = step(current, watch, ["take", 4, 2]);
  assert.deepEqual(consumed.reply, review);
  assert.equal(JSON.stringify(current), before);
  assert.equal(
    step(consumed.state, watch, ["peek", 4, 2]).reply.status,
    "empty",
  );
});

test("stdin emits one compact reply per UTF-8 line and recovers after oversize and invalid bytes", async () => {
  const line = JSON.stringify({ watch, events: [first] });
  const max = 16 * 1024 * 1024;
  const cli = new Worker(script, {
    stdin: true,
    stdout: true,
    stderr: true,
  });
  const result = Promise.all([
    once(cli, "exit"),
    text(cli.stdout),
    text(cli.stderr),
  ]);
  cli.stdin.write(line.padEnd(max, " "));
  cli.stdin.write("\n" + line.padEnd(max + 1, " ") + "\n");
  cli.stdin.write(Buffer.from([0xff, 10]));
  cli.stdin.end("{\n" + line);
  const [[status], stdout, stderr] = await result;
  assert.equal(status, 0);
  assert.equal(stderr, "");
  const ok = '{"status":"ok","results":[{"status":"stored"}]}\n';
  assert.equal(stdout, ok + '{"status":"reject"}\n'.repeat(3) + ok);
});
