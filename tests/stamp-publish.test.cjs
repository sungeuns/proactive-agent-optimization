"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const Stamp = require("../tools/stamp.js");
const { recorder } = require("../tools/patrol.cjs");
const { publish } = require("../tools/stamp_publish.cjs");
const cli = require.resolve("../tools/stamp_publish.cjs");
const origin = 1800000000000;
const args = (file, zone = "special") => [
  "--allow-local",
  zone,
  "shop",
  "winter",
  String(origin),
  String(origin + 100),
  file,
];
function run(argv) {
  // Use private files instead of child-process pipes on restricted hosts.
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stamp-output-"));
  const paths = ["out", "err"].map((k) => path.join(dir, k));
  const files = [];
  try {
    for (const p of paths) files.push(fs.openSync(p, "wx", 0o600));
    const result = spawnSync(process.execPath, [cli, ...argv], {
      stdio: ["ignore", ...files],
      env: {},
      timeout: 10000,
    });
    assert.ifError(result.error);
    const [stdout, stderr] = paths.map((p) => fs.readFileSync(p, "utf8"));
    return { status: result.status, stdout, stderr };
  } finally {
    for (const fd of files) fs.closeSync(fd);
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
function input(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stamp-replay-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, "internal-private.json");
  const log = recorder();
  const items = [
    ["SECRET-A", "9700", "11000", false],
    ["SECRET-B", "9700", "11000", true],
    ["SECRET-C", null, null, false],
    ["SECRET-D", "9800", "11000", true],
  ];
  const raw = {
    items,
    zones: { 63122: [301, 0, 20000], default: [444, 444, 9701] },
  };
  log.push([1700000000000, 1700000000005, raw]);
  items[0][3] = true;
  items[1][3] = false;
  items[3] = ["SECRET-D", null, null, true];
  log.push([1700000000013, 1700000000020, raw]);
  items[0][1] = items[1][1] = "9701";
  items[2] = ["SECRET-C", "9699", "11000", false];
  log.push([1700000000060, 1700000000073, raw]);
  fs.writeFileSync(file, JSON.stringify(log.finish()) + "\n");
  return file;
}

test("Replay emits a single canonical public snapshot for the selected zone and confirmed item order", (t) => {
  const file = input(t);
  const original = fs.readFileSync(file);
  const expected = {
    special: [
      ["P1", 9701, 2],
      ["P2", 9701, 2],
      ["P3", 9699, 3],
      ["P4", null, 2],
    ],
    default: [
      ["P1", 9701, 3],
      ["P2", 9701, 3],
      ["P3", 9699, 3],
      ["P4", null, 2],
    ],
  };
  for (const zone of ["special", "default"]) {
    for (const method of ["stamp", "json"]) {
      const argv = args(file, zone);
      if (method === "stamp") argv.push("--html");
      const { status, stdout, stderr } = run(argv);
      assert.equal(status, 0);
      assert.equal(stderr, "");
      assert.equal(stdout, publish(argv));
      assert.deepEqual(Stamp.decode(stdout, method), [
        "stamp-1",
        "S",
        ["shop", "winter", "KRW", zone],
        3,
        origin + 60,
        origin + 100,
        expected[zone],
      ]);
      assert.doesNotMatch(
        stdout,
        /SECRET|private|63122|1700000000|9700|9800|444|301|11000|20000|\n/,
      );
    }
  }
  assert.deepEqual(fs.readFileSync(file), original);
  assert.deepEqual(fs.readdirSync(path.dirname(file)), [path.basename(file)]);
});

test("A missed fee change triggers a new quote only for the affected item at the next price", (t) => {
  const file = input(t);
  const log = recorder();
  const items = [
    ["PRIVATE-A", "9700", "11000", false],
    ["PRIVATE-B", "9700", "11000", false],
  ];
  const raw = { items, zones: { 63122: [301, 0, 20000], default: [301, 301, 20000] } };
  const read = () => {
    fs.writeFileSync(file, JSON.stringify(log.finish()));
    return Stamp.decode(publish(args(file)), "json");
  };
  log.push([10, 11, raw]);
  log.push([20, 21, raw]);
  const previous = read();
  items[0][3] = true;
  log.push([30, 31, raw]);
  items[0][1] = items[1][1] = "9701";
  log.push([40, 41, raw]);
  const resumed = read();
  const requests = resumed[6].map((row, j) => {
    const first = Stamp.decide("json", previous[6][j], previous[3], null, 10000);
    assert.equal(first.check, true);
    return Stamp.decide("json", row, resumed[3], { ...first, fee: 301 }, 10000).check;
  });
  assert.deepEqual(requests, [true, false]);
});

test("Explicit local approval, aliases, finite Unix milliseconds, whole read and one-day limits", (t) => {
  const argv = args(input(t));
  const turn = (i, x) => argv.map((a, j) => (j === i ? x : a));
  for (const bad of [
    argv.slice(1),
    [...argv, "--json"],
    [...argv, "--html", "--html"],
    [...argv, argv[6]],
    turn(0, "--allow"),
    turn(1, "63122"),
    turn(2, "<html>"),
    turn(3, "bad id"),
    turn(2, "x".repeat(101)),
    ...["", "0", "-1", "1.5", "1e12", " 1", "012", "9007199254740992"].map((s) => turn(4, s)),
    ...[0, 60, 72, 73, 86400001].map((offset) => turn(5, String(origin + offset))),
    turn(5, "8640000000000001"),
    turn(6, "--html"),
  ])
    assert.throws(() => publish(bad));
  for (const offset of [74, 86400000])
    assert.equal(JSON.parse(publish(turn(5, String(origin + offset))))[5], origin + offset);
});

test("Invalid records, extra records, files outside the size bound and non-regular inputs cannot yield partial output", (t) => {
  const file = input(t),
    dir = path.dirname(file);
  const text = fs.readFileSync(file, "utf8");
  assert.throws(() => publish(args(dir)));
  if (process.platform !== "win32") {
    const link = path.join(dir, "alias");
    fs.symlinkSync(file, link);
    assert.throws(() => publish(args(link)));
  }
  for (const bad of [
    "",
    text + text,
    text.replace("[0,5", "[1,5"),
    text.replace("[13,20", "[5,20"),
    text.replace("9700", "-1"),
    text.replace("301", "null"),
    text.replace("444", "1e2"),
    text.replace("301", "301,302"),
    Buffer.from([0xff]),
    text.padEnd(1400001),
  ]) {
    fs.writeFileSync(file, bad);
    assert.throws(() => publish(args(file)));
  }
  fs.writeFileSync(file, "SECRET METADATA");
  for (const argv of [args(file), args(file).slice(1), ["--help", file], args(file + "-missing")]) {
    const result = run(argv);
    assert.equal(result.status, 1);
    assert.equal(result.stdout, "");
    assert.match(result.stderr, /--help/);
    assert.doesNotMatch(result.stderr, /SECRET|private|shop|winter|METADATA|stamp-replay|ENOENT/);
  }
  const guide = run(["--help"]);
  assert.equal(guide.status, 0);
  assert.match(guide.stdout, /오프라인 재생 전용/);
  assert.match(guide.stdout, /START_MS UNTIL_MS FILE/);
});

test("All 100 items and 288 observations keep stable numbers through repeats, reversals and nulls", (t) => {
  const file = input(t);
  const trace = [
    "patrol-1",
    Array.from({ length: 288 }, (_, i) => [
      i * 2,
      i * 2 + 1,
      Array.from({ length: 100 }, (_, j) =>
        j === 1 ? null : [9000 + i, i === 1 && j === 0 ? 0 : 301, 444],
      ),
    ]),
  ];
  fs.writeFileSync(file, JSON.stringify(trace));
  const argv = args(file);
  argv[5] = String(origin + 576);
  const doc = Stamp.decode(publish(argv), "json");
  assert.deepEqual(doc.slice(3, 6), [288, origin + 574, origin + 576]);
  assert.deepEqual(doc[6][0], ["P1", 9287, 3]);
  assert.deepEqual(doc[6][1], ["P2", null, 1]);
  assert.deepEqual(doc[6][99], ["P100", 9287, 1]);
});
