"use strict";
const assert = require("node:assert/strict");
const path = require("node:path"),
  fs = require("node:fs");
const { spawn, execFileSync } = require("node:child_process");
const { once } = require("node:events");
const fileName = path.join(
  __dirname,
  "../tools/offerwatch_renew_dropstart_watch.cjs",
);
const api = require("../tools/offerwatch_renew_dropstart.cjs");
const app = require(fileName);
const { DatabaseSync } = require("node:sqlite");
const base = {
  version: 1,
  scope: api.scope,
  total: 105000,
  stock: 1,
  open: 1500,
  close: 2120,
  fixed: true,
};
const dir = fs.mkdtempSync(path.join(process.cwd(), ".start-check-"));
const db = path.join(dir, "watch.db");
function evaluate(t, op, row = {}) {
  return api.act(db, op, row, () => t);
}
const consume = (t, op = "alarm", row = {}) =>
  app.consume(db, op, row, () => t);
const save = (p, allow = true, t = 1000) => app.guarded(db, p, allow, () => t);
function local() {
  assert.deepEqual(
    app.demo().map((x) => [x.first.status, x.later.status]),
    [
      ["alert", "quiet"],
      ["quiet", "alert"],
      ["quiet", "quiet"],
      ["retired", "retired"],
    ],
  );
  assert.equal(evaluate(900, "enroll", { cap: 110000 }).status, "watching");
  assert.equal(fs.statSync(db).mode & 0o077, 0);
  assert.throws(() => evaluate(901, "enroll", { cap: 110000 }));
  const wrong = path.join(dir, "linked");
  fs.symlinkSync(db, wrong);
  assert.throws(() => api.act(wrong, "timer"));
  const page = app.publish(base);
  assert.deepEqual(api.parse(page.html), page.json);
  assert.throws(() => api.parse(page.html.replace("105000원", "105001원")));
  for (const extra of [
    { version: 0 },
    { open: 2500 },
    { total: 1 },
    { stock: 2 },
    { fixed: 1 },
    { scope: "other" },
    { url: "x" },
  ]) {
    assert.throws(() => api.verify({ ...base, ...extra }));
  }
  assert.equal(save(page.html).wake, 1520);
  assert.equal(save(page.json).status, "duplicate");
  assert.equal(save({ ...base, total: 105001 }).status, "hold");
  assert.equal(evaluate(1001, "timer").status, "hold");
  const next = { ...base, version: 2 };
  assert.equal(save(next, true, 1010).status, "armed");
  assert.equal(save(base, true, 1020).status, "old");
  assert.equal(evaluate(1019, "timer").status, "hold");
  assert.equal(evaluate(1025, "timer").status, "hold");
  assert.equal(save({ ...base, version: 3 }, true, 1100).status, "armed");
  assert.equal(
    save({ ...page, html: page.html.replace("원", "$") }, true, 1120).status,
    "hold",
  );
  assert.equal(save({ ...base, version: 4 }, true, 1130).status, "armed");
  assert.equal(consume(1519).status, "quiet");
  assert.equal(consume(1520).amount, 105000);
  assert.equal(consume(1521).status, "quiet");
  assert.equal(
    consume(1560, "cart", {
      version: 4,
      status: 201,
      at: 1540,
      end: 1550,
      amount: 105000,
    }).status,
    "quiet",
  );
  const later = { ...base, version: 5, open: 3000, close: 4000 };
  assert.equal(save(later, false, 2200).status, "armed");
  assert.equal(consume(3020).status, "quiet");
  const q = { version: 5, status: 201, at: 3020, end: 3030, amount: 110000 };
  assert.equal(consume(3040, "cart", { ...q, version: 4 }).status, "hold");
  assert.equal(consume(3280, "cart", q).status, "hold");
  assert.equal(
    consume(3300, "cart", { ...q, at: 3280, end: 3290 }).until,
    3540,
  );
  const final = { ...later, version: 6, open: 5000, close: 5620 };
  assert.equal(save(final, true, 4300).status, "armed");
  assert.equal(consume(5620).status, "quiet");
  assert.equal(evaluate(5621, "withdraw").status, "hold");
  assert.equal(consume(5622).status, "hold");
  assert.equal(evaluate(1, "retire").status, "retired");
  assert.equal(save({ ...final, version: 7 }, true, 5630).status, "retired");
  const read = new DatabaseSync(db, { readOnly: true });
  try {
    assert.equal(read.prepare("SELECT data FROM start").get().data, "{}");
  } finally {
    read.close();
  }
  const raw = JSON.parse(
    fs.readFileSync(
      path.join(__dirname, "../results/measured/catch-renew-dropstart.json"),
    ),
  );
  let decisions = 0;
  for (const r of raw.runs) {
    for (const c of r.cases) {
      const f = path.join(dir, "replay-" + decisions + ".db");
      api.act(f, "enroll", { cap: 110000 }, () => c.worker[0].at);
      const action = app.guarded(
        f,
        c.packet.markup,
        c.fixed,
        () => c.worker[1].at,
      );
      assert.equal(action.status, "armed");
      const { begin, ...cart } = c.fresh;
      for (const w of c.worker.slice(-2)) {
        const sent = w.result.added.firm;
        const time = sent?.at ?? w.at;
        const answer = app.consume(
          f,
          w.op,
          w.op === "cart" ? cart : {},
          () => time,
        );
        assert.equal(answer.status, sent ? "alert" : "quiet");
        if (sent) assert.equal(answer.amount, sent.amount);
        decisions++;
      }
    }
  }
  assert.equal(decisions, 120);
}
function call(args, input) {
  const inputPath = path.join(dir, "stdin.json"),
    outputPath = path.join(dir, "stdout.json");
  fs.writeFileSync(inputPath, JSON.stringify(input ?? {}), { mode: 0o600 });
  const src = fs.openSync(inputPath, "r"),
    dest = fs.openSync(outputPath, "w", 0o600);
  try {
    execFileSync(process.execPath, [fileName, ...args], {
      stdio: [src, dest, "inherit"],
      timeout: 4000,
    });
  } finally {
    fs.closeSync(src);
    fs.closeSync(dest);
  }
  return JSON.parse(fs.readFileSync(outputPath, "utf8"));
}
const running = new Set();
let sequence = 0;
function watch(file) {
  const outputPath = path.join(dir, "worker-" + ++sequence + ".json");
  const dest = fs.openSync(outputPath, "wx", 0o600);
  const child = spawn(process.execPath, [fileName, "wait", file], {
    stdio: ["ignore", dest, "inherit"],
  });
  fs.closeSync(dest);
  running.add(child);
  const done = once(child, "close").then(([code, signal]) => {
    running.delete(child);
    if (signal) return signal;
    assert.equal(code, 0);
    return JSON.parse(fs.readFileSync(outputPath, "utf8"));
  });
  return { child, done };
}
async function races() {
  const file = path.join(dir, "race.db");
  call(["enroll", file], { cap: 110000 });
  const now = Date.now(),
    p = { ...base, open: now + 1500, close: now + 4500 };
  const bundle = call(["publish"], p);
  call(["remember", file, "--accept-local-promise"], bundle);
  const old = watch(file);
  await new Promise((resolve) => setTimeout(resolve, 200));
  assert.equal(call(["timer", file]).wake, p.open + 20);
  old.child.kill("SIGKILL");
  assert.equal(await old.done, "SIGKILL");
  const replies = await Promise.all(
    Array.from({ length: 5 }, () => watch(file).done),
  );
  const alerts = replies.filter((r) => r.status === "alert");
  assert.equal(alerts.length, 1);
  assert.equal(replies.filter((r) => r.status === "quiet").length, 4);
  assert(alerts[0].at >= p.open + 20 && alerts[0].at < p.close);
  assert.equal(call(["retire", file]).status, "retired");
  assert.equal(call(["wait", file]).status, "retired");
  console.log(
    "DropStart SQLite: 120 receipt decisions, hard restart, one of five simultaneous readers alerted.",
  );
}
async function run() {
  try {
    local();
    if (process.argv.length === 2) await races();
    else {
      assert.deepEqual(process.argv.slice(2), ["--data-only"]);
      console.log("DropStart SQLite replay: 120 receipt decisions passed.");
    }
  } finally {
    for (const child of running) child.kill("SIGKILL");
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
