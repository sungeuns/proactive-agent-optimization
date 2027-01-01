"use strict";

const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { Readable } = require("node:stream");
const { createGunzip } = require("node:zlib");
const fs = require("node:fs");
const script = require.resolve("../tools/offerwatch_renew_compact.cjs");
const { read, Reconnect } = require(script);

const T = 1800000000;
const keep = ": keepalive\n\n",
  hold = "event: hold\ndata: {}\n\n";
const row = (id, price = 95000) => [
  id,
  "CL-" + id,
  120000,
  price,
  5000,
  true,
  price,
  T - 1,
  T + 30,
];
const event = (data) => "data: " + JSON.stringify(data) + "\n\n";
const full = (items, seq = 1, at = T) => event([1, seq, at, null, items]);
const change = (gone, edits, seq = 2, base = 1) =>
  event([2, seq, T, null, base, gone, edits]);
const first = full([row(1), row(2)]);

// The harness owns the clock and chunks. Neither is controlled by wire messages.
function* split(bytes, steps) {
  let pos = 0,
    n = 0;
  while (pos < bytes.length) {
    const count = steps[n++ % steps.length];
    assert(Number.isSafeInteger(count) && count > 0);
    yield bytes.subarray(pos, pos + count);
    pos += count;
  }
}
async function collect(
  bytes,
  steps = [65536],
  dates = [],
  consume = () => {},
  gzip = false,
) {
  const hash = createHash("sha256");
  let frames = 0,
    views = 0,
    holds = 0,
    size = 0;
  await assert.rejects(async () => {
    const chunks = split(Buffer.from(bytes), steps);
    const input = gzip ? Readable.from(chunks).pipe(createGunzip()) : chunks;
    const stream = read(input, {
      clock: () => dates[views] ?? T * 1000 + 100,
      onFrame: () => frames++,
    });
    for await (const value of stream) {
      if (value.status === "hold") holds++;
      else views++;
      const line = JSON.stringify(value) + "\n";
      size += Buffer.byteLength(line);
      hash.update(line);
      consume(value);
    }
  }, Reconnect);
  return { frames, views, holds, size, hash: hash.digest("hex") };
}

async function interop() {
  const series = JSON.parse(fs.readFileSync(0, "utf8"));
  const out = [];
  for (const trial of series)
    out.push(
      await collect(
        Buffer.from(trial.wire, "base64"),
        trial.steps,
        trial.dates,
        undefined,
        trial.gzip,
      ),
    );
  console.log(JSON.stringify(out));
}

async function main() {
  const seq =
    first +
    keep +
    change([1], [row(2, 92000), row(3)], 9) +
    change([3], [], 11, 9) +
    hold +
    full([], 15);
  const good = [
    { v: 1, at: T, items: [row(1), row(2)], next: null, more: false },
    { v: 1, at: T, items: [row(2, 92000), row(3)], next: null, more: false },
    { v: 1, at: T, items: [row(2, 92000)], next: null, more: false },
    { status: "hold" },
    { v: 1, at: T, items: [], next: null, more: false },
  ];
  for (let i = 1; i <= seq.length; i++) {
    const got = [];
    const result = await collect(seq, [i, seq.length], [], (v) => got.push(v));
    assert.deepEqual(got, good);
    assert.equal(result.frames, 6);
  }
  const got = [];
  await collect(seq, [1], [], (v) => got.push(v));
  assert.deepEqual(got, good);
  const stable = [];
  await collect(first + change([], []), [1], [], (v) => {
    stable.push(JSON.stringify(v));
    assert.throws(() => {
      v.items[0][3] = 1;
    }, TypeError);
    v.items.length = 0;
  });
  assert.equal(stable[0], stable[1]);
  // A broken stream cannot regain authority with a later full frame.
  let rejects = 0;
  async function refuse(bad, prefix = first, frames = 1, dates = []) {
    const result = await collect(
      Buffer.concat([
        Buffer.from(prefix),
        Buffer.from(bad),
        Buffer.from(full([], 999)),
      ]),
      [3, 29, 127],
      dates,
    );
    assert.equal(result.frames, frames, "negative case " + (rejects + 1));
    rejects++;
  }
  await refuse(change([], []), "", 0);
  await refuse(change([], []), first + hold, 2);
  await refuse(full([], 1), first + hold, 2);
  await refuse(full([], 2, T - 1));
  await refuse(change([], [], 3, 2));
  await refuse(change([], [], 1));
  await refuse(change([], [], 2147483648));
  await refuse(change([3], []));
  await refuse(change([1, 1], []));
  await refuse(change([2, 1], []));
  await refuse(change([1], [row(1)]));
  await refuse(change([], [row(4), row(3)]));
  await refuse(change([], [row(3), row(3)]));
  await refuse(change([], [row(3).with(1, "cl-1")]));
  const many = Array.from({ length: 1000 }, (_, i) => row(i + 1));
  await refuse(change([], [row(1001)]), full(many));
  await refuse(full([...many, row(1001)], 2));
  const atLimit = await collect(full(many) + change([1], [row(1001)]));
  assert.equal(atLimit.views, 2);
  await refuse(full([row(1), row(1)], 2));
  await refuse(full([row(1).slice(0, 8)], 2));
  for (const [index, bad] of [
    [0, "1"],
    [0, 0],
    [0, 2147483648],
    [0, true],
    [1, "a\n"],
    [1, "a".repeat(51)],
    [1, "_x"],
    [1, "가"],
    [2, 1000000000000],
    [2, 95000],
    [3, 110000],
    [4, -1],
    [4, 999999999999],
    [5, 1],
    [6, null],
    [6, 0],
    [7, T + 1],
    [8, T],
    [8, 4102444801],
  ]) {
    await refuse(full([row(1).with(index, bad)], 2));
  }
  for (const bad of [
    [1, 2, T, T, []],
    [1, 2, T, 4102444800, []],
    [1, 2, T, null, [], 1, 2],
    [true, 2, T, null, []],
    [1, 2, T, null, {}],
    [2, 2, T, null, 1, {}, []],
    [2, 2, T, null, 1, [], {}],
    [2, 2, T, null, 1, [false], []],
  ])
    await refuse(event(bad));
  for (const malformed of [
    "event: hold\ndata: {1}\n\n",
    "data: {}\n\n",
    "id: 8\n\n",
    ": keepalive\r\n\r\n",
    "data: []\ndata: []\n\n",
    full([], 2).replace(",2,", ",2.0,"),
    full([], 2).replace(",2,", ",2e0,"),
    full([], 2).replace(",2,", ", 2,"),
    full([], 2).replace(",2,", ",2.00000000000000001,"),
    "data: " + " ".repeat(262145) + "\n\n",
    Buffer.from([255, 10, 10]),
  ])
    await refuse(malformed);
  await refuse(first, "", 0, [T * 1000 - 1]);
  await refuse(first, "", 0, [T * 1000 + 3001]);
  assert.equal((await collect(first, [10], [T * 1000 + 3000])).views, 1);
  await refuse(change([], []), first, 1, [T * 1000 + 2, T * 1000 + 1]);
  await refuse(change([], []), full([row(1).with(8, T + 1)]), 1, [
    T * 1000,
    T * 1000 + 1000,
  ]);
  await refuse(first.slice(0, -1), "", 0);
  for (let i = 0; i < first.length; i++)
    assert.equal((await collect(first.slice(0, i))).views, 0);
  console.log(
    JSON.stringify({
      splitPoints: seq.length,
      truncated: first.length,
      refused: rejects,
    }),
  );
}

(process.argv[2] === "--interop" ? interop() : main()).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
