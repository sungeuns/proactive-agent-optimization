"use strict";
// Standalone in-memory check. Inject an error between enqueue and acknowledgement.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const { DatabaseSync } = require("node:sqlite");
const { watch } = require("../../tools/stamp_agent.cjs");
const { recover } = require("./receiver.cjs");
const market = ["fixture", "A", "KRW", "one"];
const config = {
  localId: "g",
  market,
  approved: true,
  registered: 10,
  until: 9999,
  item: "P1",
  method: "rung-1/totalJSON/500",
  checks: 1,
  budget: 10000,
  reserve: 10,
  maxAge: 1000,
  feeAge: 1000,
};
const quote = (rev, at) =>
  JSON.stringify([
    "rung-1",
    "T",
    market,
    rev,
    at,
    9999,
    [["P1", 9700, 10000]],
    500,
  ]);
const nonce = "c".repeat(32);
const wrap = (offer) =>
  JSON.stringify({ nonce, complete: true, offer, changed: [1] });
async function test() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(0, "utf8"));
  const text = quote(1, 100),
    original = wrap(text),
    latest = wrap(quote(2, 220));
  db.prepare("INSERT INTO edition VALUES(1,?,?,?)").run(
    nonce,
    original,
    original,
  );
  db.exec("INSERT INTO authority VALUES(1,2)");
  db.prepare("INSERT INTO grants(id,campaign,policy) VALUES('g','A',?)").run(
    JSON.stringify(config),
  );
  let calls = 0;
  const status = await watch(config).accept({
    text,
    signal: new AbortController().signal,
    clock: () => 210,
    save(snapshot) {
      const pending = snapshot.state.done
        ? createHash("sha256").update(text).digest("hex")
        : null;
      db.prepare("UPDATE grants SET checkpoint=?,pending=?").run(
        JSON.stringify(snapshot),
        pending,
      );
    },
    quote(request) {
      calls++;
      return {
        forRequest: request,
        row: ["P1", 9700, 9999, 299],
        observedAt: 210,
      };
    },
    report() {},
  });
  assert.equal(status, "reported");
  Date.now = () => 250;
  db.exec(
    "CREATE TRIGGER fail BEFORE UPDATE OF pending ON grants BEGIN SELECT RAISE(ABORT,'cut'); END",
  );
  assert.throws(() => recover(db, latest), /cut/);
  assert.equal(db.prepare("SELECT count(*) n FROM inbox").get().n, 0);
  assert.notEqual(db.prepare("SELECT pending FROM grants").get().pending, null);
  assert.equal(db.prepare("SELECT head FROM edition").get().head, original);
  db.exec("DROP TRIGGER fail");
  assert.equal(recover(db, latest).added, 1);
  assert.equal(recover(db, latest).added, 0);
  assert.deepEqual(recover(db, latest).visible, ["g"]);
  db.exec("UPDATE authority SET revision=3");
  assert.deepEqual(recover(db, latest).visible, []);
  db.exec("UPDATE authority SET revision=2");
  Date.now = () => 1100;
  assert.deepEqual(recover(db, latest).visible, []);
  assert.equal(calls, 1);
  db.close();
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
