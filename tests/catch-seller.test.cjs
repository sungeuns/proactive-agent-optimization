"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const { Readable } = require("node:stream");
const { runInNewContext } = require("node:vm");
const seller = require.resolve("../docs/catch-seller.js");
const { publish, parseCSV } = require(seller);
const header = "second,sku,total\n";
const example = {
  series: "Store",
  tables: [
    [1, { BOOK: 99000 }],
    [2, { BOOK: 120000 }],
    [3, { PEN: 7000, BOOK: 99000 }],
  ],
};
const body =
  '["OfferWatch-Run-1","Store",[1,2,3],[["BOOK",[99000,120000,99000]],["PEN",[7000]]]]';

test("the browser and Node publish the same canonical bytes without transport framing", () => {
  const window = {};
  runInNewContext(readFileSync(seller, "utf8"), { window });
  assert.equal(publish(example), body);
  assert.equal(window.CatchSeller.publish(example), body);
  assert.equal(typeof window.CatchSeller.parseCSV, "function");
});

test("a gap ends only the missing SKU's suffix, and an empty snapshot ends every suffix", () => {
  const call = {
    series: "S",
    tables: [
      [1, { X: 3, Y: 5 }],
      [3, { Y: 6, Z: 2 }],
      [9, { X: 1, Y: 7 }],
    ],
  };
  assert.equal(
    publish(call),
    '["OfferWatch-Run-1","S",[1,3,9],[["X",[1]],["Y",[5,6,7]]]]',
  );
  call.tables.push([10, {}]);
  assert.equal(publish(call), '["OfferWatch-Run-1","S",[1,3,9,10],[]]');
  call.tables.push([12, { Y: 4 }]);
  assert.equal(
    publish(call),
    '["OfferWatch-Run-1","S",[1,3,9,10,12],[["Y",[4]]]]',
  );
});

test("CSV supports BOM, CRLF, unsorted SKU input and explicit empty observations", () => {
  const tables = parseCSV(
    "\uFEFFsecond,sku,total\r\n1,A,4\r\n2,,\r\n3,b,5\r\n3,A,6\r\n",
  );
  assert.deepEqual(tables, [
    [1, { A: 4 }],
    [2, {}],
    [3, { A: 6, b: 5 }],
  ]);
  assert.equal(
    publish({ series: "S", tables }),
    '["OfferWatch-Run-1","S",[1,2,3],[["A",[6]],["b",[5]]]]',
  );
  assert.deepEqual(parseCSV(header + "1,,"), [[1, {}]]);
});

test("ASCII ordering handles numeric and inherited property names", () => {
  const tables = parseCSV(
    header + "1,2,7\n2,toString,3\n2,constructor,4\n2,Z,5\n2,2,8\n2,10,1",
  );
  assert.equal(
    publish({ series: "S-1.z_2", tables }),
    '["OfferWatch-Run-1","S-1.z_2",[1,2],[["10",[1]],["2",[7,8]],["Z",[5]],["constructor",[4]],["toString",[3]]]]',
  );
});

test("invalid calls, snapshots and discarded prices all reject", () => {
  for (const call of [
    null,
    [],
    {},
    { ...example, cap: 100000 },
    { tables: example.tables },
    { series: "S" },
  ]) {
    assert.throws(() => publish(call));
  }
  for (const series of ["", "1s", "A\n", "-S", "가", "S".repeat(49), null, 1]) {
    assert.throws(() => publish({ ...example, series }));
  }
  for (const tables of [
    null,
    {},
    [],
    [null],
    [[1]],
    [[1, {}, 0]],
    [[0, {}]],
    [[1.5, {}]],
    [["2", {}]],
    [[10000000000, {}]],
    [[1, []]],
    [[1, null]],
    [[1, new Map()]],
    [
      [1, {}],
      [1, {}],
    ],
    [
      [2, {}],
      [1, {}],
    ],
    [[1, { book: 5, BOOK: 3 }]],
    [
      [1, { book: 5 }],
      [2, {}],
      [3, { BOOK: 3 }],
    ],
    [[1, { "": 1 }]],
    [[1, { ".x": 1 }]],
    [[1, { "x\n": 1 }]],
    [[1, { ["a".repeat(51)]: 1 }]],
    Array.from({ length: 9 }, (_, i) => [i + 1, {}]),
    ...[null, false, "1", NaN, Infinity, -1, 0, 1.1, 1000000000000].map(
      (value) => [
        [1, { A: value }],
        [2, {}],
      ],
    ),
  ]) {
    assert.throws(() => publish({ series: "S", tables }));
  }
});

test("CSV rejects alternate syntax, duplicate rows and ambiguous snapshots", () => {
  for (const source of [
    "",
    header,
    "second,sku,total\r1,A,1",
    "second,total,sku\n1,1,A",
    "1,A,1",
    " " + header + "1,A,1",
    "\uFEFF\uFEFF" + header + "1,A,1",
    ...[
      "\n",
      "1,A",
      "1,A,1,",
      "1,A,1\n\n",
      "1,,1",
      "1,A,",
      '1,"A",1',
      "1,__proto__,1",
      "1,A,1\n1,A,1",
      "1,A,1\n1,a,2",
      "1,A,1\n2,a,2",
      "1,,\n1,,",
      "1,,\n1,A,1",
      "1,A,1\n1,,",
      "2,A,2\n1,B,3",
      "1,A,1\n2,,\n1,B,1",
      "10000000000,A,1",
      "1,A,1000000000000",
      ...[
        "0",
        "01",
        " 1",
        "1 ",
        "1.0",
        "1e1",
        "-1",
        "+1",
        "0xA",
        "NaN",
      ].flatMap((number) => [number + ",A,1", "1,A," + number]),
    ].map((rows) => header + rows),
  ])
    assert.throws(() => parseCSV(source));
});

test("limits apply to each observation and all maximum-size inputs are accepted", () => {
  const series = "A".repeat(48);
  const sku = "0".repeat(50);
  const rows = Array.from(
    { length: 2000 },
    (_, i) => String(i).padStart(50, "0") + ",999999999999",
  );
  const snapshots = Array.from({ length: 8 }, (_, i) =>
    rows.map((row) => 9999999992 + i + "," + row).join("\n"),
  );
  const csv = header + snapshots.join("\n") + "\n";
  const tables = parseCSV(csv);
  const [, , times, output] = JSON.parse(publish({ series, tables }));
  assert.equal(times.at(-1), 9999999999);
  assert.equal(output.length, 2000);
  assert.deepEqual(output[0], [sku, Array(8).fill(999999999999)]);
  assert.throws(() => parseCSV(csv + "9999999999,X,1"));
  assert.throws(() => parseCSV(csv + "x".repeat(2097152)));
  tables[0][1].X = 1;
  assert.throws(() => publish({ series, tables }));
});

test("CLI emits one raw packet or redacted rejection per line and continues", async () => {
  const line = JSON.stringify(example);
  const batch = [
    line,
    "invalid",
    "",
    JSON.stringify({ ...example, private: "test" }),
    line,
  ].join("\n");
  const main = { exports: {} };
  const stdin = Readable.from([Buffer.from(batch)]);
  const output = [];
  runInNewContext(readFileSync(seller, "utf8"), {
    Buffer,
    module: main,
    require: Object.assign((id) => require(id), { main }),
    process: { stdin, stdout: { write: (line) => output.push(line) } },
  });
  await once(stdin, "end");
  assert.equal(
    output.join(""),
    body + "\n" + '{"status":"reject"}\n'.repeat(3) + body + "\n",
  );
});
