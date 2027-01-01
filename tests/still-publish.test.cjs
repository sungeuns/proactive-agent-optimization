"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { spawnSync } = require("node:child_process");
const Still = require("../tools/still.cjs");
const { publish } = require("../tools/still_publish.cjs");
const cli = require.resolve("../tools/still_publish.cjs");
const sample = require.resolve("../examples/still/observations.json");
const start = 1800000000000;
const until = start + 10000;
const args = (group = "1", file = sample, zone = "special") => [
  "--allow-local",
  zone,
  "demo",
  "sale1",
  String(start),
  String(until),
  file,
  group,
  "--accept-inference",
];

function dir(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "still-replay-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

function invoke(t, argv) {
  const root = dir(t);
  const paths = ["stdout", "stderr"].map((name) => path.join(root, name));
  const fds = [];
  try {
    for (const p of paths) fds.push(fs.openSync(p, "wx", 0o600));
    const child = spawnSync(process.execPath, [cli, ...argv], {
      cwd: root,
      env: {},
      stdio: ["ignore", ...fds],
      timeout: 10000,
    });
    assert.ifError(child.error);
    const [text, error] = paths.map((p) => fs.readFileSync(p, "utf8"));
    return { status: child.status, text, error };
  } finally {
    for (const fd of fds) fs.closeSync(fd);
  }
}

test("The real replay path agrees with hand-counted versions in both destinations and both formats", (t) => {
  const initial = fs.readFileSync(sample);
  const expected = [
    ["P1", 9700, 10000],
    ["P2", 9699, 10000],
    ["P3", 9699, 10000],
    ["P4", 9550, 10000],
    ["P5", 9699, 10000],
    ["P6", 9600, 10000],
  ];
  for (const [zone, singles, pairs] of [
    ["special", [2, 1, 4, 4, 5, 1], [2, 4, 5]],
    ["default", [1, 1, 1, 4, 5, 1], [1, 4, 5]],
  ]) {
    for (const [group, size, markers] of [
      ["1", 1, singles],
      ["2", 2, pairs],
      ["all", 6, [5]],
    ]) {
      const doc = [
        "still-1",
        ["demo", "sale1", "KRW", zone],
        5,
        start + 400,
        until,
        size,
        expected,
        markers,
      ];
      for (const format of ["json", "html"]) {
        const argv = args(group, sample, zone);
        if (format === "html") argv.push("--html");
        const { status, text, error } = invoke(t, argv);
        assert.equal(status, 0);
        assert.match(error, /역산/);
        assert.equal(text, publish(argv));
        assert.deepEqual(Still.decode(text, format), doc);
        if (format === "json") assert.equal(text, JSON.stringify(doc));
        else assert(text.endsWith("<p>LastChange " + markers.join(" ") + "</p>"));
        assert.doesNotMatch(text, /patrol-1|\b(275|299|300|301)\b|\n/);
      }
    }
  }
  assert.deepEqual(fs.readFileSync(sample), initial);
});

test("Visible ceilings return unchanged but the real receiver refuses a restored fee and scopes unrelated edits", (t) => {
  const oldFile = path.join(dir(t), "first-two.json");
  const [tag, frames] = JSON.parse(fs.readFileSync(sample));
  fs.writeFileSync(oldFile, JSON.stringify([tag, frames.slice(0, 2)]));
  for (const group of ["1", "2", "all"]) {
    const text = publish(args(group, oldFile));
    const current = publish(args(group));
    const before = Still.decode(text, "json");
    const after = Still.decode(current, "json");
    assert.deepEqual(before[6][2], after[6][2]);
    assert.deepEqual(before[6][3], ["P4", null, null]);
    assert.deepEqual(after[6][3], ["P4", 9550, 10000]);
    const review = (j, complete = true) => {
      const [unit, fee] = frames[1][2][j];
      const item = "P" + (j + 1);
      const grant = {
        grant: "local",
        approved: true,
        item,
        market: before[1],
        budget: 10000,
        at: start,
        until,
        keep: 1000,
      };
      const saved = Still.keep({
        grant,
        text,
        format: "json",
        quote: [item, unit, unit + fee, fee],
        checked: start + 140,
      });
      return Still.review({ grant, saved, current, head: 5, complete, now: start + 440 });
    };
    assert.equal(review(2), "changed");
    assert.equal(review(5), group === "1" ? "ready" : "changed");
    assert.equal(review(1), group === "all" ? "changed" : "ready");
    assert.equal(review(1, false), "unverified");
  }
});

test("A one-won change, rounded boundary, stock transitions, odd tail and exact component changes are distinct", (t) => {
  const file = path.join(dir(t), "internal.json");
  const write = (rows) =>
    fs.writeFileSync(
      file,
      JSON.stringify(["patrol-1", rows.map((row, i) => [2 * i, 2 * i + 1, row])]),
    );
  const first = [[9700, 299, 0], [9700, 300, 0], null, [9700, 300, 0], [10000, 0, 0]];
  const second = [
    [9700, 300, 0],
    [9700, 301, 0],
    [9800, 0, 0],
    [9701, 299, 0],
    [10000, 0, 0],
  ];
  write([first, first, second, second]);
  const doc = JSON.parse(publish(args("1", file)));
  assert.deepEqual(doc[6], [
    ["P1", 9700, 10000],
    ["P2", 9700, 10500],
    ["P3", 9800, 10000],
    ["P4", 9701, 10000],
    ["P5", 10000, 10000],
  ]);
  assert.deepEqual(doc[7], [3, 3, 3, 3, 1]);
  assert.deepEqual(JSON.parse(publish(args("2", file)))[7], [3, 3, 1]);
  write([first, first, second, first]);
  assert.deepEqual(JSON.parse(publish(args("1", file)))[7], [4, 4, 4, 4, 1]);
  assert.deepEqual(JSON.parse(publish(args("all", file)))[7], [4]);
});

test("Both acknowledgements, a single canonical format, safe aliases and a bounded complete trace are mandatory", (t) => {
  const argv = args();
  const change = (i, v) => argv.map((x, j) => (i === j ? v : x));
  for (const bad of [
    argv.slice(1),
    argv.slice(0, -1),
    argv.concat("--json"),
    argv.concat("--html", "--html"),
    change(0, "--allow"),
    change(1, "63122"),
    change(2, "<html>"),
    change(3, "private user"),
    change(4, "0"),
    change(5, String(start + 440)),
    change(5, String(start + 86400001)),
    change(8, "--accept"),
    ...["0", "01", "3", "ALL", "1.5", " 1"].map((g) => change(7, g)),
  ])
    assert.throws(() => publish(bad));
  const file = path.join(dir(t), "private.json");
  const original = fs.readFileSync(sample, "utf8");
  for (const invalid of [
    original + original,
    original.replace("[100,140", "[40,140"),
    original.replace("9700", "-1"),
    original.replace("9700", "9.7e3"),
    "PRIVATE NAME",
  ]) {
    fs.writeFileSync(file, invalid);
    assert.throws(() => publish(args("1", file)));
  }
  for (const bad of [
    args("1", file),
    args("1", file).slice(0, -1),
    args("all", file + "-missing"),
  ]) {
    const reply = invoke(t, bad);
    assert.equal(reply.status, 1);
    assert.equal(reply.text, "");
    assert.match(reply.error, /--help/);
    assert.doesNotMatch(reply.error, /PRIVATE|private|demo|sale1|ENOENT|still-replay/);
  }
  const help = invoke(t, ["--help"]);
  assert.equal(help.status, 0);
  assert.match(help.text, /오프라인 재생 전용/);
  assert.match(help.text, /--accept-inference/);
});

test("The independent walk rejects an otherwise canonical document with stale markers or a changed ceiling", (t) => {
  const original = Still.publish;
  t.after(() => {
    Still.publish = original;
  });
  for (const change of [
    (doc) => {
      doc[7][0] = 1;
    },
    (doc) => {
      doc[6][1][2] += 500;
    },
  ]) {
    Still.publish = (...argv) => {
      const doc = JSON.parse(original(...argv));
      change(doc);
      const altered = JSON.stringify(doc);
      Still.decode(altered, "json");
      return altered;
    };
    assert.throws(() => publish(args()), /변경 판/);
  }
});
