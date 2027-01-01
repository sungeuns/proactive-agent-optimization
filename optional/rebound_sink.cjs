"use strict";
// Disposable local receiver for controlled, known sender inputs.
// Each database represents one fixed shop, zone and set of synthetic grants.
const assert = require("node:assert/strict");
const { fork } = require("node:child_process");
const { once } = require("node:events");
const path = require("node:path");
const { DatabaseSync } = require("node:sqlite");

function table(rows) {
  return (
    "<table><tbody>" +
    rows.map(([id, p]) => "<tr><th>" + id + "</th><td>" + p + "</td></tr>").join("") +
    "</tbody></table>"
  );
}
function decode(method, text) {
  const rows =
    method === "html"
      ? Array.from(text.matchAll(/<tr><th>(X[0-9]{2})<\/th><td>([0-9]+)<\/td><\/tr>/g), (m) => [
          m[1],
          +m[2],
        ])
      : JSON.parse(text);
  assert.equal(method === "html" ? table(rows) : JSON.stringify(rows), text);
  assert(Array.isArray(rows) && rows.length <= 48);
  let last = "";
  for (const row of rows) {
    assert(Array.isArray(row) && row.length === 2);
    const [id, total] = row;
    assert(typeof id === "string" && /^X[0-4][0-9]$/.test(id) && id <= "X47" && id > last);
    assert(Number.isSafeInteger(total) && total > 0 && total < 20000);
    last = id;
  }
  return rows;
}

function receiver(file, fast) {
  const types = fast ? ["fast"] : ["low", "two", "html", "pull", "all"];
  const db = new DatabaseSync(file);
  db.exec(
    "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS inbox(rev INTEGER PRIMARY KEY,body TEXT NOT NULL) STRICT; CREATE TABLE IF NOT EXISTS used(mode TEXT,item TEXT,rev INTEGER,amount INTEGER,shown INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(mode,item)) STRICT",
  );
  const count = () => [
    db.prepare("SELECT count(*) n FROM inbox").get().n,
    db.prepare("SELECT count(*) n FROM used").get().n,
  ];
  const existing = db.prepare("SELECT body FROM inbox WHERE rev=?");
  const latest = () => db.prepare("SELECT max(rev) n FROM inbox").get().n ?? 0;
  function transaction(f) {
    db.exec("BEGIN IMMEDIATE");
    try {
      const v = f();
      db.exec("COMMIT");
      return v;
    } catch (e) {
      db.exec("ROLLBACK");
      throw e;
    }
  }
  function handle(cmd, now = Date.now()) {
    if (cmd.op === "ready") return { state: count(), head: latest() };
    if (cmd.op === "save") {
      const { rev, start, end, bodies } = cmd.note;
      const body = JSON.stringify(cmd.note);
      assert(
        Number.isSafeInteger(rev) &&
          rev > 0 &&
          Number.isSafeInteger(start) &&
          start >= 0 &&
          end === start + 4000,
      );
      assert.deepEqual(Object.keys(bodies), types);
      const duplicate = transaction(() => {
        const old = existing.get(rev);
        if (old) {
          assert.equal(old.body, body);
          return true;
        }
        assert(rev === latest() + 1 && start <= now && now < end);
        for (const key of types) decode(key, bodies[key]);
        db.prepare("INSERT INTO inbox(rev,body) VALUES(?,?)").run(rev, body);
        return false;
      });
      return { duplicate, state: count(), head: latest() };
    }
    const { rev, approved } = cmd;
    assert(Number.isSafeInteger(rev) && rev > 0 && latest() === rev);
    const { start, end, bodies } = JSON.parse(existing.get(rev).body);
    const viable = approved === true && now >= start && now < end - 60;
    if (cmd.op === "reserve") {
      const result = {};
      if (viable)
        transaction(() => {
          const insert = db.prepare(
            "INSERT OR IGNORE INTO used(mode,item,rev,amount) VALUES(?,?,?,?)",
          );
          for (const k of types)
            for (const [item, amount] of decode(k, bodies[k])) {
              if (amount <= 10000 && insert.run(k, item, rev, amount).changes === 1)
                (result[k] ??= []).push(item);
            }
        });
      return { jobs: result, state: count() };
    }
    assert.equal(cmd.op, "finish");
    const { mode, rows } = cmd;
    assert(types.includes(mode));
    const good = [];
    // Never re-open a personal cart. Consume a reserved slot even on a negative result.
    transaction(() => {
      const seal = db.prepare(
        "UPDATE used SET shown=? WHERE mode=? AND item=? AND rev=? AND shown=0 RETURNING amount",
      );
      for (const [id, receipt] of Object.entries(rows)) {
        const line = db
          .prepare("SELECT amount FROM used WHERE mode=? AND item=? AND rev=? AND shown=0")
          .get(mode, id, rev);
        if (!line) continue;
        const total = receipt?.[2];
        const valid =
          viable &&
          Array.isArray(receipt) &&
          receipt.length === 3 &&
          receipt.every((x) => Number.isSafeInteger(x) && x >= 0) &&
          total === line.amount &&
          total <= 10000 &&
          total === 9700 + Number(id.slice(1)) + receipt[0] + receipt[1];
        assert(seal.get(valid ? 1 : -1, mode, id, rev));
        if (valid) good.push([mode + "." + id, total]);
      }
    });
    return { good };
  }
  return { handle, close: () => db.close() };
}

async function launch(dir, id) {
  assert(/^[AB][01]$/.test(id));
  const child = fork(__filename, [], {
    execArgv: ["--no-warnings"],
    stdio: ["ignore", "ignore", "inherit", "ipc"],
  });
  const exit = once(child, "exit");
  async function rpc(message) {
    const reply = once(child, "message");
    child.send(message);
    return Promise.race([
      reply.then(([value]) => value),
      exit.then(() => {
        throw Error("Receiver stopped before replying");
      }),
    ]);
  }
  const opened = await rpc({ dir, id });
  async function close(kill = false) {
    if (kill) assert(child.kill("SIGKILL"));
    else child.disconnect();
    const [status, signal] = await exit;
    assert.deepEqual([status, signal], kill ? [null, "SIGKILL"] : [0, null]);
    return signal ?? status;
  }
  return { rpc, opened, close };
}
module.exports = { launch, receiver, table, decode };
if (require.main === module) {
  assert(typeof process.send === "function");
  let sink;
  process.on("message", (m) => {
    if (!sink) {
      assert(/^[AB][01]$/.test(m.id));
      sink = receiver(path.join(m.dir, m.id + ".sqlite"), m.id.endsWith("1"));
      process.send(sink.handle({ op: "ready" }));
    } else process.send(sink.handle(m));
  });
  process.on("disconnect", () => sink?.close());
}
