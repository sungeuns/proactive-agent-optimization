"use strict";
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert/strict");
const { promisify } = require("node:util");
const exec = promisify(require("node:child_process").execFile);
const app = require("../tools/offerwatch_renew_dropwave_reader.cjs");
const api = require("../tools/offerwatch_renew_dropwave.cjs");
const codec = require("../tools/offerwatch_renew_dropwave_codec.cjs");
const reader = require.resolve("../tools/offerwatch_renew_dropwave_reader.cjs");
const fmt = "number-short";
const terms = api.terms;
function sample() {
  const n = 1780000000000;
  const msg = { terms, rev: 1, amount: 101000, open: n + 10, until: n + 2000 };
  const confirm = [1, 1, 101000, 30];
  const cap = 110000;
  const start = () => app.start({ cap, rev: 0 }, n);
  const receive = (s, m, t) => app.next(s, "receive", m, t);
  const quote = (s, q, t) => app.next(s, "quote", q, t);
  const s = start();
  assert.equal(receive(s, msg, n + 20).status, "check");
  for (const q of [
    [1, 1, 101000, 31],
    [2, 1, 101000, 30],
    [1, 0, 101000, 30],
    [1, 1, 101001, 30],
    [1, 1, 101000, -1],
    [],
    [1, 1, true, 30],
  ]) {
    assert.throws(() => quote(structuredClone(s), q, n + 40));
  }
  assert.equal(quote(structuredClone(s), confirm, n + 1039).status, "reserved");
  assert.equal(quote(structuredClone(s), confirm, n + 1040).status, "check");
  assert.equal(quote(structuredClone(s), confirm, n + 2000).status, "late");
  assert.equal(
    receive(start(), { ...msg, quote: confirm }, n + 50).status,
    "reserved",
  );
  assert.equal(
    receive(app.start({ cap, rev: 0 }, n + 10), msg, n + 11).status,
    "quiet",
  );
  for (const v of [
    { rev: 0 },
    { amount: 100000 },
    { rev: 2 },
    { terms: "other" },
    { cap },
    { open: n + 60 },
    { amount: 100000.1 },
    { amount: 120000 },
    { until: msg.until - 1 },
  ]) {
    assert.throws(() => receive(structuredClone(s), { ...msg, ...v }, n + 40));
  }
  const timing = structuredClone(s);
  assert.throws(() => receive(timing, msg, n + 19));
  assert.equal(quote(s, confirm, n + 40).status, "reserved");
  assert.equal(quote(s, confirm, n + 90).status, "quiet");
  const next = { ...msg, rev: 3, open: n + 2100, until: n + 3000 };
  assert.equal(receive(s, next, n + 2150).status, "check");
  assert.throws(() => quote(s, confirm, n + 2160));
  assert.equal(quote(s, [3, 1, 101000, 100], n + 2210).status, "reserved");
  app.next(s, "retire", null, n + 2220);
  assert.deepEqual(s, {});
  assert.equal(quote(s, confirm, n + 2221).status, "retired");
}
function all() {
  const data = JSON.parse(
    fs.readFileSync(
      path.join(
        __dirname,
        "../results/measured/catch-renew-dropwave-stream.json",
      ),
    ),
  );
  let total = 0,
    accepted = 0;
  for (const x of data.runs) {
    for (const r of x.readers) {
      const a = app.start({ cap: r.cap, rev: 0 }, x.open - 1);
      let out = app.next(
        a,
        "receive",
        { terms, rev: x.rev, amount: x.price, open: x.open, until: x.until },
        r.woke,
      );
      if (out.status === "check" && r.quote !== null) {
        const q = x.quotes[r.quote - 1];
        const proof = [q.rev, q.id, q.amount, q.end - x.open];
        out = app.next(a, "quote", proof, r.done);
        if (out.status === "reserved") {
          assert.equal(out.amount, x.price);
          assert(out.until > r.done);
          assert.equal(app.next(a, "quote", proof, r.done).status, "quiet");
          accepted++;
        }
      }
      assert.equal(out.status, r.status === "ok" ? "reserved" : r.status);
      total++;
    }
  }
  assert.equal(total, 4800);
  assert.equal(accepted, 2760);
  console.log({ total, accepted });
}
async function pool() {
  const row = codec.decode(fmt, {
    terms,
    rev: 1,
    open: 1,
    until: 3000,
    amount: 100000,
  });
  for (const [mode, n] of [
    ["own", 40],
    ["keep1000", 1],
    ["merge", 1],
    ["keep100", 1],
    ["attach", 1],
  ]) {
    let calls = 0,
      t = 100;
    const b = api.broker(
      row,
      mode,
      async (id) => {
        await Promise.resolve();
        calls++;
        return { terms, rev: 1, id, amount: 100000, end: t };
      },
      () => t,
    );
    const qs = await Promise.all(Array.from({ length: 40 }, () => b.request()));
    assert.equal(calls, n);
    assert.equal(new Set(qs.map((q) => q.id)).size, n);
    t = 199;
    const early = await b.request();
    assert.equal(early.id, mode === "merge" || mode === "own" ? n + 1 : 1);
    t = 200;
    const boundary = await b.request();
    if (mode === "keep100") assert.equal(boundary.id, 2);
    t = 1100;
    if (mode === "keep1000" || mode === "attach")
      assert.equal((await b.request()).id, 2);
    t = 3000;
    assert.equal(await b.request(), null);
    b.stop();
  }
  let finish;
  const b = api.broker(
    row,
    "keep1000",
    () => new Promise((ok) => (finish = ok)),
    () => 100,
  );
  const p = b.request();
  await Promise.resolve();
  b.stop();
  finish({ terms, rev: 1, id: 1, amount: 100000, end: 100 });
  assert.equal(await p, null);
}
async function concurrent(dir) {
  const f = path.join(dir, "agent.db");
  const tool = (op, ...extra) =>
    exec(process.execPath, [reader, op, f, ...extra], { timeout: 10000 });
  const t = Date.now(),
    clock = () => t - 100;
  assert.throws(() => app.act(f, "enroll", { cap: 0, rev: 0 }, clock));
  assert(!fs.existsSync(f));
  app.act(f, "enroll", { cap: 110000, rev: 0 }, clock);
  assert.throws(() => app.act(f, "enroll", { cap: 110000, rev: 0 }, clock));
  const now = Date.now;
  const opened = t;
  app.act(
    f,
    "receive",
    { terms, rev: 7, amount: 105000, open: opened, until: t + 10000 },
    now,
  );
  const script = `const a=require(process.argv[1]);const t=Number(process.argv[3]);console.log(a.act(process.argv[2],"quote",[7,1,105000,10],()=>t+100).status)`;
  const actions = await Promise.all(
    Array.from({ length: 8 }, () =>
      exec(process.execPath, ["-e", script, reader, f, String(t)], {
        timeout: 12000,
      }),
    ),
  );
  assert.equal(actions.filter((a) => a.stdout.trim() === "reserved").length, 1);
  assert.equal(actions.filter((a) => a.stdout.trim() === "quiet").length, 7);
  assert.equal(JSON.parse((await tool("retire")).stdout).status, "retired");
  assert.equal(JSON.parse((await tool("status")).stdout).status, "retired");
}
async function main() {
  sample();
  all();
  await pool();
  const dir = fs.realpathSync(
    fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-dropwave-test-")),
  );
  try {
    if (process.argv[2] !== "--data-only") await concurrent(dir);
    else
      assert.deepEqual(
        app.sample().map((v) => v.status),
        [
          "watching",
          "check",
          "check",
          "reserved",
          "quiet",
          "check",
          "retired",
          "retired",
        ],
      );
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
  console.log(
    "Guest proof checks, age, duplicate, clock, stop passed.",
    process.argv[2] === "--data-only" ? "SQLite demo" : "8 processes",
  );
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
