"use strict";
// Local experiment only. Input comes from the operator's trusted fixture, never an open feed.
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const api = require("./offerwatch_renew_dropwave.cjs");
const codec = require("./offerwatch_renew_dropwave_codec.cjs");
const fmt = "number-short";
function safe(v, min = 1, max = Number.MAX_SAFE_INTEGER) {
  assert(Number.isSafeInteger(v) && v >= min && v <= max);
  return v;
}
function start(config, now) {
  assert.deepEqual(Object.keys(config).sort(), ["cap", "rev"]);
  return {
    cap: safe(config.cap, 1, 119999),
    rev: safe(config.rev, 0),
    since: safe(now),
    seen: now,
    head: null,
    marked: false,
  };
}
function next(state, operation, input, now) {
  const result = (status) => ({ status });
  if (operation === "retire") {
    for (const k of Object.keys(state)) delete state[k];
    return result("retired");
  }
  if (!state.cap) return result("retired");
  if (operation === "status") return result("watching");
  assert(safe(now) >= state.seen);
  let proof = null;
  if (operation === "receive") {
    const row = codec.decode(fmt, input);
    const { terms, rev, html, open, until } = row;
    const head = { terms, rev, html, open, until };
    assert(open <= now && api.valid(row) < 120000);
    if (rev === state.rev) assert.deepEqual(state.head, head);
    else {
      assert(rev > state.rev);
      if (state.head) assert(open >= state.head.until);
      state.head = head;
      state.rev = rev;
      state.marked = false;
    }
    proof = row.quote || null;
  } else {
    assert.equal(operation, "quote");
    assert(state.head && input);
    proof = codec.expand(fmt, state.head, input);
  }
  state.seen = now;
  const h = state.head;
  if (state.marked || h.open <= state.since) return result("quiet");
  const status = api.check(h, state.cap, proof, now);
  if (status === "high" || status === "late") return result(status);
  if (proof) assert(proof.end <= now);
  if (!proof || status === "expired") return { status: "check", rev: h.rev };
  assert.equal(status, "ok");
  state.marked = true;
  return {
    status: "reserved",
    rev: h.rev,
    sku: "OW-D",
    amount: proof.amount,
    until: Math.min(h.until, proof.end + 1000),
  };
}
function act(file, operation, input, clock = Date.now) {
  const name = path.resolve(file);
  assert.equal(fs.realpathSync(path.dirname(name)), path.dirname(name));
  const enroll = operation === "enroll";
  if (enroll) {
    start(input, 1);
    fs.closeSync(fs.openSync(name, "wx", 0o600));
  }
  const info = fs.lstatSync(name);
  assert(info.isFile() && info.nlink === 1 && (info.mode & 0o077) === 0);
  const db = new DatabaseSync(name, { timeout: 4000, allowExtension: false });
  try {
    db.exec(
      "PRAGMA trusted_schema=OFF; PRAGMA secure_delete=ON; PRAGMA synchronous=FULL;",
    );
    assert.equal(
      db.prepare("PRAGMA journal_mode").get().journal_mode,
      "delete",
    );
    db.exec("BEGIN IMMEDIATE");
    const now = clock();
    let reply;
    if (enroll) {
      const s = start(input, now);
      db.exec(
        "CREATE TABLE watch(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)",
      );
      db.prepare("INSERT INTO watch VALUES(1,?)").run(JSON.stringify(s));
      reply = { status: "watching" };
    } else {
      const s = JSON.parse(
        db.prepare("SELECT body FROM watch WHERE id=1").get().body,
      );
      assert(s && typeof s === "object" && !Array.isArray(s));
      if (Object.keys(s).length) {
        assert.deepEqual(Object.keys(s).sort(), [
          "cap",
          "head",
          "marked",
          "rev",
          "seen",
          "since",
        ]);
        safe(s.cap, 1, 119999);
        safe(s.rev, 0);
        safe(s.seen, safe(s.since));
        assert.equal(typeof s.marked, "boolean");
        if (s.head) {
          assert.equal(s.head.rev, s.rev);
          api.valid(s.head);
        }
      }
      reply = next(s, operation, input, now);
      db.prepare("UPDATE watch SET body=? WHERE id=1").run(JSON.stringify(s));
    }
    if (reply.status === "reserved") {
      const t = clock();
      assert(now <= t && t < reply.until);
    }
    db.exec("COMMIT");
    if (reply.status === "reserved") {
      const t = clock();
      if (t < now || t >= reply.until) return { status: "expired" };
    }
    return reply;
  } finally {
    db.close();
  }
}
function sample() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "dropwave-"));
  const file = path.join(fs.realpathSync(dir), "watch.db");
  try {
    const t = 1780000000000;
    const a = (op, data, delta) => act(file, op, data, () => t + delta);
    const msg = {
      terms: api.terms,
      rev: 1,
      amount: 105000,
      open: t + 100,
      until: t + 3000,
    };
    const fresh = [1, 2, 105000, 1400];
    return [
      a("enroll", { cap: 110000, rev: 0 }, 0),
      a("receive", msg, 160),
      a("quote", [1, 1, 105000, 15], 1230),
      a("quote", fresh, 1510),
      a("quote", fresh, 1520),
      a("receive", { ...msg, rev: 2, open: t + 3200, until: t + 4700 }, 3300),
      a("retire", null, 3400),
      a("quote", [2, 1, 105000, 50], 3500),
    ];
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
async function run(args) {
  const emit = (x) => console.log(JSON.stringify(x));
  if (args.length === 1 && args[0] === "demo") return sample().forEach(emit);
  const [op, name] = args;
  assert(
    args.length === 2 &&
      ["enroll", "receive", "quote", "status", "retire"].includes(op),
  );
  if (op === "status" || op === "retire") return emit(act(name, op));
  let bytes = "";
  for await (const s of process.stdin) {
    bytes += s.toString("utf8");
    assert(bytes.length <= 4096);
  }
  const line = bytes.trim();
  const obj = JSON.parse(line);
  assert(JSON.stringify(obj) === line);
  emit(act(name, op, obj));
}
if (require.main === module)
  run(process.argv.slice(2)).catch(() => {
    console.error("hold");
    process.exitCode = 2;
  });
module.exports = { start, next, act, sample };
