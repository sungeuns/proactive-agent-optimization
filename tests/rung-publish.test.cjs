"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { recorder } = require("../tools/patrol.cjs");
const { publish } = require("../tools/rung_publish.cjs");
const Rung = require("../tools/rung.js");
const cli = require.resolve("../tools/rung_publish.cjs");
const start = 1800000000000;
function dir(t) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "rung-test-"));
  t.after(() => fs.rmSync(d, { recursive: true, force: true }));
  return d;
}
function run(t, argv) {
  const d = dir(t);
  const out = path.join(d, "out"),
    error = path.join(d, "err");
  const a = fs.openSync(out, "wx", 0o600),
    b = fs.openSync(error, "wx", 0o600);
  try {
    const result = spawnSync(process.execPath, [cli, ...argv], {
      stdio: ["ignore", a, b],
      env: {},
      timeout: 10000,
    });
    assert.ifError(result.error);
    return {
      status: result.status,
      text: fs.readFileSync(out, "utf8"),
      error: fs.readFileSync(error, "utf8"),
    };
  } finally {
    fs.closeSync(a);
    fs.closeSync(b);
  }
}
function example(t) {
  const file = path.join(dir(t), "confidential.json");
  const log = recorder();
  const raw = {
    items: [
      ["PRIVATE-A", "9700", "11000", false],
      ["PRIVATE-B", "9700", "11000", true],
      ["PRIVATE-C", "9699", "11000", true],
      ["PRIVATE-D", "9777", "11000", true],
      ["PRIVATE-E", "10000", "11000", false],
    ],
    zones: { 63122: [301, 301, 10000], default: [275, 275, 10000] },
  };
  log.push([8100, 8109, raw]);
  raw.zones["63122"][1] = 300;
  raw.items[3] = ["PRIVATE-D", null, null, true];
  log.push([8170, 8180, raw]);
  fs.writeFileSync(file, JSON.stringify(log.finish()) + "\n");
  return [
    "--allow-local",
    "special",
    "shop",
    "winter",
    String(start),
    String(start + 81),
    file,
    "500",
    "--accept-inference",
  ];
}

test("One approved replay publishes 9,999 / 10,000 / 10,001 ceilings, nulls, and no hidden identifiers", (t) => {
  const argv = example(t);
  const original = fs.readFileSync(argv[6]);
  for (const step of [100, 500, 1000]) {
    argv[7] = String(step);
    for (const format of ["totalJSON", "totalSafe"]) {
      const args = format === "totalSafe" ? [...argv, "--html"] : argv;
      const reply = run(t, args);
      assert.equal(reply.status, 0);
      assert.match(reply.error, /역산/);
      assert.equal(reply.text, publish(args));
      assert.doesNotMatch(reply.text, /PRIVATE|confidential|63122|9777|10001|9999|\n/);
      const decoded = Rung.decode(reply.text, Rung.spec(format, step));
      assert.deepEqual(decoded, [
        "rung-1",
        "T",
        ["shop", "winter", "KRW", "special"],
        2,
        start + 70,
        start + 81,
        [
          ["P1", 9700, 10000 + step],
          ["P2", 9700, 10000],
          ["P3", 9699, 10000],
          ["P4", null, null],
          ["P5", 10000, 10000],
        ],
        step,
      ]);
      // The unit and ceiling can prove shipping is exactly zero.
      assert.deepEqual(Rung.interval("T", step, ...decoded[6][4].slice(1)), [10000, 10000]);
    }
  }
  assert.deepEqual(fs.readFileSync(argv[6]), original);
  assert.deepEqual(fs.readdirSync(path.dirname(argv[6])), [path.basename(argv[6])]);
});

test("Zone selection uses projected totals, and identical ceilings cannot separate 9,999 from 10,000", (t) => {
  const argv = example(t);
  const option = Rung.spec("totalJSON", 500);
  const special = Rung.decode(publish(argv), option);
  argv[1] = "default";
  const local = Rung.decode(publish(argv), option);
  assert.equal(local[2][3], "default");
  assert.deepEqual(local[6][0], ["P1", 9700, 10000]);
  assert.deepEqual(special[6][0], ["P1", 9700, 10500]);
  for (const r of special[6].slice(1, 3)) {
    assert.equal(Rung.decide(option, r, 2, null, 9999).check, false);
    assert.equal(Rung.decide(option, r, 2, null, 10000).check, true);
  }
});

test("Both approvals, exact step choice, aliases, file count and clock bounds are mandatory", (t) => {
  const args = example(t);
  const set = (i, value) => args.map((v, j) => (i === j ? value : v));
  for (const bad of [
    args.slice(1),
    args.slice(0, -1),
    [...args, "--accept-inference"],
    [...args, "--html", "--html"],
    [...args, args[6]],
    set(0, "--approve"),
    set(1, "63122"),
    set(2, "not public"),
    set(3, "<winter>"),
    set(4, "0"),
    set(4, "1.8e12"),
    set(5, String(start + 80)),
    set(5, String(start + 86400001)),
    set(8, "--html"),
    set(8, "--accept"),
    ...["1", "0", "200", "00500", "500.0", "-1000", "", 500].map((x) => set(7, x)),
  ])
    assert.throws(() => publish(bad));
  assert.equal(JSON.parse(publish(set(5, String(start + 86400000))))[5], start + 86400000);
  const file = args[6];
  assert.throws(() => publish(set(6, path.dirname(file))));
  if (process.platform !== "win32") {
    fs.symlinkSync(file, file + "-link");
    assert.throws(() => publish(set(6, file + "-link")));
  }
  fs.appendFileSync(file, "PRIVATE");
  assert.throws(() => publish(args));
});

test("Help and rejected CLI calls warn about inference with no partial document or path leak", (t) => {
  const guide = run(t, ["--help"]);
  assert.equal(guide.status, 0);
  assert.match(guide.text, /역산/);
  assert.match(guide.text, /--accept-inference/);
  const args = example(t);
  for (const bad of [
    args.slice(1),
    args.slice(0, -1),
    ["--help", args[6]],
    args.map((a, j) => (j === 6 ? a + ".missing" : a)),
  ]) {
    const reply = run(t, bad);
    assert.equal(reply.status, 1);
    assert.equal(reply.text, "");
    assert.match(reply.error, /--accept-inference/);
    assert.doesNotMatch(reply.error, /PRIVATE|confidential|rung-test|shop|winter|ENOENT/);
  }
});

test("Seller chooses one shifted or paired grid for the entire approved edition", (t) => {
  const argv = example(t);
  for (const style of ["--below", "--paired"]) {
    for (const html of [true, false]) {
      const args = [...argv, style, ...(html ? ["--html"] : [])];
      const text = publish(args);
      const opt = Rung.spec(style.slice(2) + (html ? "" : "JSON"), 500);
      const doc = Rung.decode(text, opt);
      assert.deepEqual(
        doc[6].map((row) => row[2]),
        [
          10499,
          style === "--below" ? 10499 : 10000,
          9999,
          null,
          style === "--below" ? 10499 : 10000,
        ],
      );
      assert.throws(() => Rung.decode(text, Rung.spec(html ? "totalSafe" : "totalJSON", 500)));
      assert.throws(() => publish([...args, "--extra"]));
    }
  }
  for (const suffix of [
    ["--html", "--below"],
    ["--extra", "--html"],
    ["--below", "--paired"],
  ])
    assert.throws(() => publish([...argv, ...suffix]));
});
