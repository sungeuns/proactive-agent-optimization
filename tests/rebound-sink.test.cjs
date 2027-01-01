"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { DatabaseSync } = require("node:sqlite");
const { receiver, decode, table } = require("../optional/rebound_sink.cjs");

const modes = ["low", "two", "html", "pull", "all"];
const ready = { op: "ready" };
const valid = [["X00", 9999]];
const receipt = { X00: [299, 0, 9999] };

function save(rev = 1, rows = valid, fast = false) {
  const start = 1000 + (rev - 1) * 4000;
  const json = JSON.stringify(rows);
  const markup =
    "<table><tbody>" +
    rows.map(([k, n]) => `<tr><th>${k}</th><td>${n}</td></tr>`).join("") +
    "</tbody></table>";
  const bodies = fast
    ? { fast: json }
    : { low: json, two: json, html: markup, pull: json, all: json };
  return { op: "save", note: { rev, start, end: start + 4000, bodies } };
}
const reserve = (rev = 1, approved = true) => ({ op: "reserve", rev, approved });
const finish = (mode = "low", rows = receipt, rev = 1, approved = true) => ({
  op: "finish",
  rev,
  approved,
  mode,
  rows,
});

function sandbox(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rebound-sink-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return path.join(dir, "isolated.sqlite");
}
function run(file, work, fast = false) {
  const sink = receiver(file, fast);
  try {
    work(sink.handle);
  } finally {
    sink.close();
  }
}
function states(file) {
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    return db
      .prepare("SELECT mode, item, rev, amount, shown FROM used ORDER BY mode,item")
      .all()
      .map((r) => [r.mode, r.item, r.rev, r.amount, r.shown]);
  } finally {
    db.close();
  }
}

test("Canonical price bodies reject malformed, duplicate, disordered and out-of-scope rows atomically", (t) => {
  const file = sandbox(t);
  const html = "<table><tbody><tr><th>X00</th><td>9999</td></tr></tbody></table>";
  assert.equal(table(valid), html);
  assert.deepEqual(decode("html", html), valid);
  run(file, (handle) => {
    const bad = [
      ["html", html + " "],
      ["html", html.replace("9999", "09999")],
      ["html", html.replace("X00", "X48")],
      ["all", "["],
      ["all", "null"],
      ["all", '[ ["X00",9999]]'],
      ["all", '[["X00",9.999e3]]'],
      ...[
        [["X00", 0]],
        [["X00", 20000]],
        [["X00", -1]],
        [["X00", 1.1]],
        [["X00", "9999"]],
        [["X00", null]],
        [["X00", 9999, 1]],
        [["X48", 8]],
        [["X000", 1]],
        [
          ["X01", 9999],
          ["X00", 9999],
        ],
        [...valid, ...valid],
      ].map((rows) => ["all", JSON.stringify(rows)]),
    ];
    for (const [mode, body] of bad) {
      const input = save();
      input.note.bodies[mode] = body;
      assert.throws(() => handle(input, 1100));
      assert.deepEqual(handle(ready), { state: [0, 0], head: 0 });
    }
    const missing = save();
    delete missing.note.bodies.two;
    assert.throws(() => handle(missing, 1100));
    assert.throws(() => handle(save(1, valid, true), 1100));
    assert.deepEqual(handle(save(1, []), 1100), { duplicate: false, state: [1, 0], head: 1 });
    assert.deepEqual(handle(reserve(), 1110), { jobs: {}, state: [1, 0] });
  });
});

test("A replay may acknowledge old bytes but cannot move the head or reuse an old claim", (t) => {
  const file = sandbox(t);
  const first = save(),
    second = save(2, [
      ["X00", 9998],
      ["X01", 10000],
    ]);
  run(file, (handle) => {
    for (const blind of [0, -1, 1.5, 3, Number.MAX_SAFE_INTEGER + 1]) {
      const bad = save();
      bad.note.rev = blind;
      assert.throws(() => handle(bad, 1000));
    }
    assert.throws(() => handle(second, 5000));
    assert.throws(() => handle(first, 999));
    assert.throws(() => handle(first, 5000));
    const bad = save();
    bad.note.end++;
    assert.throws(() => handle(bad, 1000));
    assert.equal(handle(first, 1000).duplicate, false);
    assert.equal(handle(first, 1001).duplicate, true);
    assert.throws(() => handle(save(1, [["X00", 9998]]), 1050));
    assert.throws(() => handle(reserve(2), 1100));
    assert.deepEqual(handle(reserve(), 1200).state, [1, 5]);
    assert.throws(() => handle(second, 4999));
    assert.deepEqual(handle(second, 5000), { state: [2, 5], head: 2, duplicate: false });
  });
  run(file, (handle) => {
    assert.deepEqual(handle(first, 5010), { state: [2, 5], head: 2, duplicate: true });
    assert.throws(() => handle(reserve(1), 5010));
    assert.throws(() => handle(finish(), 5010));
    const next = handle(reserve(2), 5020);
    assert.deepEqual(next.jobs, Object.fromEntries(modes.map((m) => [m, ["X01"]])));
    const both = { ...receipt, X01: [299, 0, 10000] };
    assert.deepEqual(handle(finish("low", both, 2), 5030).good, [["low.X01", 10000]]);
    assert.deepEqual(handle(finish("low", both, 2), 5040).good, []);
  });
  assert.equal(
    states(file).filter(([, item, rev, , shown]) => item === "X00" && rev === 1 && shown === 0)
      .length,
    5,
  );
});

test("Latest permission and the 60 ms guard apply at both reservation and completion", (t) => {
  const file = sandbox(t);
  run(file, (handle) => {
    handle(save(), 1000);
    for (const decision of [null, false, "yes", 1]) {
      assert.deepEqual(handle(reserve(1, decision), 1001), { jobs: {}, state: [1, 0] });
    }
    assert.deepEqual(handle(reserve(), 999).jobs, {});
    handle(reserve(), 1020);
    assert.deepEqual(handle(finish("low", receipt, 1, false), 1030).good, []);
    assert.deepEqual(handle(finish("low"), 1031).good, []);
    assert.deepEqual(handle(finish("two"), 4939).good, [["two.X00", 9999]]);
    assert.deepEqual(handle(finish("html"), 4940).good, []);
    assert.deepEqual(handle(finish("pull"), 5000).good, []);
    handle(save(2, [["X01", 9999]]), 5000);
    assert.deepEqual(handle(reserve(2), 8940), { jobs: {}, state: [2, 5] });
    assert.deepEqual(handle(reserve(2), 9100), { jobs: {}, state: [2, 5] });
  });
  assert.deepEqual(
    states(file).map(([mode, , , , shown]) => [mode, shown]),
    [
      ["all", 0],
      ["html", -1],
      ["low", -1],
      ["pull", -1],
      ["two", 1],
    ],
  );
});

test("Each claim is per mode and item, and wrong prices or invalid receipts consume it", (t) => {
  const file = sandbox(t);
  const under = Array.from({ length: 8 }, (_, i) => ["X0" + i, 10000]);
  const first = save(1, [...under, ["X47", 10001]]);
  first.note.bodies.low = "[]";
  run(file, (handle) => {
    handle(first, 1000);
    assert.deepEqual(handle(finish("two"), 1010), { good: [] });
    const jobs = handle(reserve(), 1020);
    assert.deepEqual(Object.keys(jobs.jobs), modes.slice(1));
    assert.deepEqual(jobs.state, [1, 32]);
    for (const items of Object.values(jobs.jobs))
      assert.deepEqual(
        items,
        under.map(([id]) => id),
      );
    assert.deepEqual(handle(reserve(), 1021).jobs, {});
    assert.throws(() => handle(finish("fast"), 1022));
    const facts = {
      X00: [299, 0, 9999],
      X01: [298, 0, 10000],
      X02: [299, -1, 10000],
      X03: ["297", 0, 10000],
      X04: null,
      X05: [295, 0],
      X06: [294, 0, 10000, 0],
      X07: [290, 3, 10000],
      X47: [253, 0, 10000],
    };
    assert.deepEqual(handle(finish("html", facts), 1030).good, [["html.X07", 10000]]);
  });
  run(file, (handle) => {
    const corrected = Object.fromEntries(under.map(([id, total], i) => [id, [300 - i, 0, total]]));
    assert.deepEqual(handle(finish("html", corrected), 1040).good, []);
    assert.deepEqual(handle(finish("low", corrected), 1040).good, []);
    assert.equal(handle(finish("all", corrected), 1040).good.length, 8);
  });
  assert.equal(states(file).filter((r) => r[4] === -1).length, 7);
});

test("Two fixed shop databases can claim the same item and revision independently", (t) => {
  const a = sandbox(t),
    b = sandbox(t);
  run(a, (h) => {
    h(save(), 1100);
    h(reserve(), 1110);
    assert.equal(h(finish(), 1120).good.length, 1);
  });
  run(
    b,
    (h) => {
      assert.deepEqual(h(ready), { state: [0, 0], head: 0 });
      assert.throws(() => h(save(), 1100));
      h(save(1, valid, true), 1100);
      assert.deepEqual(h(reserve(), 1110).jobs, { fast: ["X00"] });
      assert.deepEqual(h(finish("fast"), 1120).good, [["fast.X00", 9999]]);
    },
    true,
  );
  run(a, (h) => assert.deepEqual(h(finish(), 1200).good, []));
});

test("Abrupt process exit leaves an unconfirmed cart claim spent and a saved revision intact", (t) => {
  const file = sandbox(t);
  const child = spawnSync(
    process.execPath,
    [
      "--no-warnings",
      "-e",
      `
   const {receiver}=require(process.argv[1]);
   const {handle}=receiver(process.argv[2],false);
   handle(JSON.parse(process.argv[3]),1100);
   if(handle({op:"reserve",rev:1,approved:true},1120).state[1]===5)process.exit(71);
   process.exit(72);
 `,
      require.resolve("../optional/rebound_sink.cjs"),
      file,
      JSON.stringify(save()),
    ],
    { env: {}, stdio: "ignore", timeout: 5000 },
  );
  assert.ifError(child.error);
  assert.equal(child.status, 71);
  run(file, (h) => {
    assert.deepEqual(h(ready), { state: [1, 5], head: 1 });
    assert.equal(h(save(), 1210).duplicate, true);
    assert.deepEqual(h(reserve(), 1211).jobs, {});
    assert.deepEqual(h(save(2), 5010).state, [2, 5]);
    assert.deepEqual(h(reserve(2), 5011).jobs, {});
    assert.throws(() => h(finish(), 5012));
  });
  assert(states(file).every((r) => r[4] === 0));
});
