"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path"),
  { spawn, spawnSync } = require("node:child_process");
const local = fs.existsSync(path.join(__dirname, "offerwatch_renew_bank.js"));
const root = local ? __dirname : path.join(__dirname, "..");
const tools = local ? root : path.join(root, "tools");
const example = local ? root : path.join(root, "examples/renew-bank");
const bank = require(path.join(tools, "offerwatch_renew_bank.js")),
  app = require(path.join(example, "replay.js"));
const cli = path.join(tools, "offerwatch_renew_bank.cjs");
const id = { shop: "Pilot", zone: "63122", currency: "KRW" };
const watch = {
  ...id,
  days: 16,
  items: ["Mug"],
  limit: 100000,
  consent: true,
  mode: "save",
};
const packet = (day, p = 98000) => ({ ...id, day, rows: [["Mug", 105000, p]] });
const wire = (day, p, format = "json") => bank.encode(packet(day, p), format);
const bill = {
  ...id,
  day: 8,
  sku: "Mug",
  available: true,
  total: 98000,
  quantity: 1,
};
function fixture(source) {
  return fs.readFileSync(path.join(example, "woo", source + ".csv"), "utf8");
}
const expected = {
  early: [
    [17, 21, 1, 2, 1],
    [21, 28, 1, 5, 1],
    [21, 30, 2, 6, 1],
    [24, 32, 2, 6, 0],
  ],
  settled: [
    [18, 19, 1, 0, 0],
    [25, 26, 1, 0, 0],
    [27, 29, 2, 0, 0],
    [30, 32, 2, 0, 0],
  ],
};
function quick() {
  for (const key of ["early", "settled"]) {
    const csv = fixture(key);
    bank.modes.forEach((mode, i) => {
      const j = app.replay(csv, mode),
        h = app.replay(csv, mode, "html");
      for (const r of [h, j]) {
        assert.equal(r.episodes, 37);
        assert.equal(r.grants, 32);
        assert.deepEqual(
          [r.found, r.checks, r.refused, r.mismatch, r.repeats],
          expected[key][i],
        );
        assert(r.timeline.every((t) => t.spent + t.balance <= t.grants));
        for (const day of r.timeline)
          assert.equal(bank.decode(day.text).day, day.day);
      }
      assert.deepEqual(
        h.timeline.map((t) => t.marks),
        j.timeline.map((t) => t.marks),
      );
      assert(h.bytes > j.bytes);
    });
    for (const invalid of [
      csv.replace("day,", "day0,"),
      csv.replace("1,SKU-001", "1,CL-101"),
      csv.replace("1,SKU-002", "0,SKU-002"),
      csv.replace("CL-101", "<a>"),
      csv + "29,A,1,1\n",
    ])
      assert.throws(() => app.parse(invalid, 100000));
  }
  const s = bank.start(watch);
  for (const change of [
    { consent: false },
    { consent: 1 },
    { limit: 0 },
    { items: ["X", "X"] },
    { days: -1 },
    { days: 400 },
    { mode: "none" },
    { zone: 63122 },
  ])
    assert.throws(() => bank.start({ ...watch, ...change }));
  for (const format of ["json", "html"]) {
    const text = wire(8, 98000, format);
    assert.deepEqual(bank.decode(text), packet(8));
    for (const bad of [
      text + " ",
      text.replace("Mug", "<svg>"),
      text.replace("Mug", "<"),
      text.replace("98000", "0"),
      text.replace("Pilot", "Other"),
      text.replace("63122", "00001"),
      text.replace("KRW", "USD"),
      text.replace("OfferBank1", "Trial"),
    ])
      assert.throws(() => bank.step(s, 8, bad));
    const a = bank.step(s, 8, text);
    assert.equal(a.status, "inspect");
    assert.equal(s.spent, 0);
    assert.equal(bank.step(a.state, 8, text).status, "replay");
    assert.equal(bank.step(a.state, 7, text).status, "replay");
    assert.throws(() => bank.step(s, 9, text));
    assert.equal(bank.finish(a.state, 9, [bill]).status, "late");
    for (const b of [
      { ...bill, total: 98001 },
      { ...bill, quantity: 2 },
      { ...bill, available: 1 },
      { ...bill, available: false },
    ]) {
      const f = bank.finish(a.state, 8, [b]);
      assert.equal(f.status, "hold");
      assert.equal(bank.finish(f.state, 8, [bill]).status, "hold");
    }
    for (const key of ["zone", "shop", "day", "currency", "sku"])
      assert.throws(() => bank.finish(a.state, 8, [{ ...bill, [key]: "bad" }]));
    assert.equal(bank.finish(bank.stop(a.state), 8, [bill]).status, "hold");
    assert.equal(bank.finish(a.state, 8, [bill]).candidates[0].total, 98000);
  }
  const last = bank.step(s, 16, wire(16));
  assert.equal(last.state.grants, 2);
  assert.equal(last.status, "inspect");
  assert.equal(
    bank.step(bank.start({ ...watch, mode: "expire" }), 16, wire(16)).status,
    "quiet",
  );
  assert.equal(bank.step(s, 17, wire(17)).status, "ended");
  assert.equal(bank.step(s, 8, wire(8, 100001)).status, "quiet");
}
async function persisted() {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "검산 시험 "));
  const file = path.join(folder, "기기.sqlite");
  function call(obj, fail = false) {
    const a = spawnSync(process.execPath, [cli, file], {
      input: JSON.stringify(obj),
      timeout: 8000,
      encoding: "utf8",
    });
    if (a.error) throw a.error;
    if (fail) {
      assert.equal(a.status, 2);
      assert.equal(a.stdout, "");
      return;
    }
    assert.equal(a.status, 0, a.stderr);
    assert(!a.stdout.includes('"limit"'));
    return JSON.parse(a.stdout);
  }
  function many(command) {
    return Promise.all(
      Array.from(
        { length: 5 },
        () =>
          new Promise((resolve, reject) => {
            const p = spawn(process.execPath, [cli, file], { timeout: 8000 }),
              buf = [];
            p.once("error", reject);
            p.stdout.on("data", (v) => buf.push(v));
            p.on("close", (code) =>
              code
                ? reject(Error("child exited " + code))
                : resolve(JSON.parse(Buffer.concat(buf))),
            );
            p.stdin.end(JSON.stringify(command));
          }),
      ),
    );
  }
  try {
    assert.equal(call({ op: "start", watch }).status, "watching");
    call({ op: "start", watch }, true);
    call({ op: "offer", today: 8, text: wire(7) }, true);
    const offers = await many({
      op: "offer",
      today: 8,
      text: wire(8, 98000, "html"),
    });
    assert.equal(offers.flatMap((x) => x.requests).length, 1);
    assert.equal(offers.filter((x) => x.status === "replay").length, 4);
    const carts = await many({ op: "cart", today: 8, bills: [bill] });
    assert.equal(carts.flatMap((x) => x.candidates).length, 1);
    assert.equal(
      call({ op: "offer", today: 10, text: wire(10) }).status,
      "inspect",
    );
    assert.equal(
      call({ op: "offer", today: 10, text: wire(10) }).status,
      "replay",
    );
    assert.equal(
      call({ op: "offer", today: 12, text: wire(12) }).events[0].status,
      "empty",
    );
    assert.equal(call({ op: "cart", today: 12, bills: [bill] }).status, "hold");
    assert.equal(call({ op: "stop" }).status, "off");
    assert.equal(
      call({ op: "offer", today: 13, text: wire(13) }).status,
      "off",
    );
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
if (require.main === module) {
  quick();
  console.log(
    "Daily HTML and JSON matched 16 store replays, cap, expiry and amount controls.",
  );
  if (!process.argv.includes("--data-only"))
    persisted()
      .then(() =>
        console.log(
          "SQLite restart, interruption, concurrent claims and revocation passed.",
        ),
      )
      .catch((e) => {
        console.error(e);
        process.exitCode = 1;
      });
}
