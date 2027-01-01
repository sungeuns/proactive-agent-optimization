"use strict";
// One opted-in guest watch. Only authenticated local fixture input is in scope.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { DatabaseSync } = require("node:sqlite");

const scope = "OW-D/1/guest/KRW";
function fields(o, names) {
  assert(o && typeof o === "object" && !Array.isArray(o));
  assert.deepEqual(
    Object.keys(o).sort(),
    names.split(" ").filter(Boolean).sort(),
  );
}
function integer(x, lo = 0, hi = Number.MAX_SAFE_INTEGER - 5000) {
  assert(Number.isSafeInteger(x) && x >= lo && x <= hi);
  return x;
}
function config(o) {
  fields(o, "cap version");
  return {
    cap: integer(o.cap, 1, 119999),
    version: integer(o.version),
    seen: 0,
    offer: null,
    hold: false,
  };
}
function verify(q) {
  fields(q, "scope amount status version end until closed");
  assert.equal(q.scope, scope);
  integer(q.version, 1);
  integer(q.end, 1);
  integer(q.closed, q.end + 1, q.end + 5000);
  integer(q.until, q.end, q.closed);
  if (q.status === 201) integer(q.amount, 95000, 145000);
  else {
    assert.equal(q.status, 400);
    assert.equal(q.amount, null);
  }
  return q;
}
function evidence(w) {
  const q = w.offer;
  return q && !w.hold && q.amount !== null && q.amount <= w.cap ? q : null;
}
function view(w, now, guard = 50) {
  const q = evidence(w);
  if (
    !q ||
    now < w.seen ||
    now < q.end ||
    now >= q.until - integer(guard, 0, 5000)
  )
    return { status: "hidden" };
  return {
    status: "show",
    amount: q.amount,
    until: q.until - guard,
    version: q.version,
  };
}
function transition(w, op, input, now) {
  if (op === "retire") {
    fields(input, "");
    for (const key of Object.keys(w)) delete w[key];
  }
  if (!w.cap) return { status: "retired" };
  if (integer(now, 1) < w.seen) {
    w.hold = true;
    return { status: "hidden" };
  }
  w.seen = now;
  if (op === "quote") {
    try {
      const q = verify(input);
      if (q.version < w.version) return { status: "superseded" };
      if (q.version === w.version) {
        assert(w.offer);
        assert.deepEqual(q, w.offer);
      } else {
        assert(
          q.end <= now &&
            q.end > w.enrolled &&
            (!w.offer || q.end >= w.offer.end),
        );
        w.offer = q;
        w.version = q.version;
        w.hold = false;
      }
    } catch {
      w.hold = true;
      return { status: "hidden" };
    }
  } else {
    assert(["view", "withdraw"].includes(op));
    fields(input, "");
    if (op === "withdraw") w.hold = true;
  }
  return view(w, now);
}
function act(file, op, input = {}, clock = Date.now) {
  const name = path.resolve(file);
  assert.equal(fs.realpathSync(path.dirname(name)), path.dirname(name));
  if (op === "enroll") {
    config(input);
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
    const now = integer(clock(), 1);
    let watch, answer;
    if (op === "enroll") {
      watch = { ...config(input), seen: now, enrolled: now };
      db.exec(
        "CREATE TABLE watch(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)",
      );
      db.prepare("INSERT INTO watch VALUES(1,?)").run(JSON.stringify(watch));
      answer = { status: "watching" };
    } else {
      watch = JSON.parse(
        db.prepare("SELECT data FROM watch WHERE id=1").get().data,
      );
      answer = transition(watch, op, input, now);
      db.prepare("UPDATE watch SET data=? WHERE id=1").run(
        JSON.stringify(watch),
      );
    }
    db.exec("COMMIT");
    return { answer, watch };
  } finally {
    db.close();
  }
}
function demo() {
  const dir = fs.mkdtempSync(path.join(process.cwd(), ".droplease-"));
  const file = path.join(dir, "watch.db");
  const steps = [];
  function call(at, op, o) {
    steps.push({ at, op, ...act(file, op, o, () => at).answer });
  }
  const q = {
    scope,
    version: 1,
    amount: 105000,
    status: 201,
    end: 1010,
    until: 1690,
    closed: 2810,
  };
  try {
    call(1000, "enroll", { cap: 110000, version: 0 });
    call(1020, "quote", q);
    call(1510, "view");
    call(1639, "view");
    call(1640, "view");
    call(1720, "quote", q);
    call(1840, "quote", {
      ...q,
      version: 2,
      amount: 110001,
      end: 1820,
      until: 2200,
    });
    call(2210, "retire");
    call(2240, "view");
    return steps;
  } finally {
    fs.rmSync(dir, { force: true, recursive: true });
  }
}
module.exports = { act, scope, verify, evidence, view, demo };
if (require.main === module) {
  try {
    const [op, file] = process.argv.slice(2);
    if (op === "demo" && process.argv.length === 3) {
      for (const row of demo()) console.log(JSON.stringify(row));
    } else {
      assert(process.argv.length === 4 && file);
      const input = ["quote", "enroll"].includes(op)
        ? JSON.parse(fs.readFileSync(0, "utf8"))
        : {};
      console.log(JSON.stringify(act(file, op, input).answer));
    }
  } catch {
    process.exitCode = 1;
    console.log(JSON.stringify({ status: "hidden" }));
  }
}
