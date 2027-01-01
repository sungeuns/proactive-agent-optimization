"use strict";
// A single trusted local fixture. The caller owns the display and performs I/O.
const fs = require("node:fs");
const path = require("node:path");
const { DatabaseSync } = require("node:sqlite");
const assert = require("node:assert/strict");
const api = require("./offerwatch_renew_dropgate.js");
const { delay } = require("./offerwatch_renew_dropgate_recovery.js");

function integer(x, low = 0) {
  assert(
    Number.isSafeInteger(x) && x >= low && x <= Number.MAX_SAFE_INTEGER - 2048,
  );
  return x;
}
function fields(input, keys) {
  assert(input && typeof input === "object" && !Array.isArray(input));
  assert.deepEqual(
    Object.keys(input).sort(),
    keys.split(" ").filter(Boolean).sort(),
  );
}
function enroll(input, now) {
  fields(input, "version cap");
  const state = api.initial("pause", input.cap, integer(input.version));
  return { state, time: integer(now, 1), due: null, ticket: null };
}
function advance(w, op, input, now) {
  if (op === "retire") {
    fields(input, "");
    if (w.state) api.revoke(w.state);
    for (const k of Object.keys(w)) delete w[k];
  }
  const s = w.state;
  if (!s) return { status: "retired" };
  assert(integer(now, 1) >= w.time);
  w.time = now;
  const { version } = input;
  if (w.conflict) {
    if (!["pending", "commit"].includes(op) || integer(version, 1) <= s.version)
      return { status: "hold", version: s.version, checkAt: null };
    delete w.conflict;
  }
  function pending() {
    return { status: "hold", version: s.version, checkAt: w.due };
  }
  function request() {
    if (s.waiting) return pending();
    if (!s.stock || s.price > s.cap) return { status: "quiet" };
    const t = api.begin(s);
    assert(t);
    w.ticket = { ...t, since: now };
    return { status: "check", version: t.version, attempt: t.attempt };
  }
  if (op === "pending") {
    fields(input, "version retry");
    const ms = delay("hint", input.retry, 0);
    if (integer(version, 1) > s.version) {
      api.pause(s, version);
      w.ticket = null;
      w.retry = input.retry;
      w.next = 0;
      w.due = now + ms;
    }
  } else if (op === "poll") {
    fields(input, "");
    if (s.waiting && w.due !== null && now >= w.due) {
      const attempt = w.next++;
      const ms = delay("hint", w.retry, w.next);
      w.due = ms === null ? null : now + ms;
      return { status: "current", version: s.version, attempt, checkAt: w.due };
    }
  } else if (op === "commit") {
    fields(input, "version price stock");
    integer(version, 1);
    if (api.commit(s, input)) {
      w.ticket = null;
      w.due = null;
      return request();
    }
    if (version === s.version && !s.waiting) {
      if (input.price !== s.price || input.stock !== s.stock) {
        w.conflict = true;
        w.ticket = null;
        s.amount = null;
        s.until = 0;
        return { status: "hold", version: s.version, checkAt: null };
      }
    }
  } else if (op === "refresh") {
    fields(input, "");
    return request();
  } else if (op === "quote") {
    fields(input, "version attempt amount status end");
    integer(input.attempt, 1);
    const t = w.ticket;
    if (!t || t.attempt !== input.attempt) return { status: "superseded" };
    w.ticket = null;
    const ok =
      version === s.version &&
      Number.isSafeInteger(input.end) &&
      input.end >= t.since &&
      input.end <= now &&
      ((input.status === 201 &&
        Number.isSafeInteger(input.amount) &&
        input.amount >= s.price &&
        input.amount <= 145000) ||
        (input.status === 400 && input.amount === null));
    const result = api.settle(s, t, ok ? input : { version: null }, now);
    if (result !== "show") return { status: result };
  } else {
    assert.equal(op, "view");
    fields(input, "");
  }
  if (s.waiting) return pending();
  const amount = api.view(s, now);
  if (amount !== null)
    return { status: "show", version: s.version, amount, until: s.until };
  if (w.ticket && now - w.ticket.since < 1000)
    return { status: "checking", version: s.version };
  return { status: "quiet" };
}
function act(file, op, input = {}, clock = Date.now) {
  const name = path.resolve(file);
  assert.equal(fs.realpathSync(path.dirname(name)), path.dirname(name));
  if (op === "enroll") {
    enroll(input, 1);
    fs.closeSync(fs.openSync(name, "wx", 0o600));
  }
  const st = fs.lstatSync(name);
  assert(st.isFile() && st.nlink === 1 && (st.mode & 0o077) === 0);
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
    let r;
    if (op === "enroll") {
      db.exec(
        "CREATE TABLE gate(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)",
      );
      db.prepare("INSERT INTO gate VALUES(1,?)").run(
        JSON.stringify(enroll(input, now)),
      );
      r = { status: "watching" };
    } else {
      const w = JSON.parse(
        db.prepare("SELECT value FROM gate WHERE id=1").get().value,
      );
      r = advance(w, op, input, now);
      db.prepare("UPDATE gate SET value=? WHERE id=1").run(JSON.stringify(w));
    }
    db.exec("COMMIT");
    return r;
  } finally {
    db.close();
  }
}
function demo() {
  const dir = fs.mkdtempSync(path.join(process.cwd(), ".dropgate-"));
  const file = path.join(dir, "watch.db");
  const result = [];
  const step = (at, op, input) =>
    result.push({ at, op, ...act(file, op, input, () => at) });
  try {
    step(1000, "enroll", { version: 0, cap: 110000 });
    step(1010, "commit", { version: 1, price: 105000, stock: 1 });
    step(1020, "quote", {
      version: 1,
      attempt: 1,
      status: 201,
      end: 1019,
      amount: 105000,
    });
    step(1030, "refresh");
    step(1035, "pending", { version: 2, retry: 65 });
    step(1040, "quote", {
      version: 1,
      attempt: 2,
      status: 201,
      end: 1033,
      amount: 105000,
    });
    step(1099, "view");
    step(1100, "poll");
    step(1105, "commit", { version: 2, price: 105000, stock: 1 });
    step(1120, "quote", {
      version: 2,
      attempt: 3,
      status: 201,
      end: 1118,
      amount: 110001,
    });
    step(1121, "view");
    step(1130, "retire");
    step(1140, "refresh");
    return result;
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
module.exports = { act, demo };
if (require.main === module) {
  try {
    const [op, file] = process.argv.slice(2);
    if (op === "demo" && process.argv.length === 3) {
      for (const row of demo()) console.log(JSON.stringify(row));
    } else {
      assert(file && process.argv.length === 4 && op !== "demo");
      const data = ["view", "refresh", "poll", "retire"].includes(op)
        ? {}
        : JSON.parse(fs.readFileSync(0, "utf8"));
      console.log(JSON.stringify(act(file, op, data)));
    }
  } catch {
    console.log(JSON.stringify({ status: "hold" }));
    process.exitCode = 1;
  }
}
