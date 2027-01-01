"use strict";
// Read one local host command, commit any reservation, then expose requests.
// An interruption between commit and stdout can lose work. Never resend on replay.
const fs = require("node:fs"),
  { DatabaseSync } = require("node:sqlite"),
  bank = require("./offerwatch_renew_bank.js");
function check(v) {
  if (!v) throw Error("hold");
}
function main() {
  process.umask(0o077);
  const file = process.argv[2];
  check(
    process.argv.length === 3 && file.endsWith(".sqlite") && file.length > 7,
  );
  const chunks = [];
  let size = 0;
  while (true) {
    const b = Buffer.alloc(32768),
      n = fs.readSync(0, b, 0, b.length, null);
    if (!n) break;
    size += n;
    check(size <= 262144);
    chunks.push(b.subarray(0, n));
  }
  const command = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  const { op } = command;
  check(["start", "offer", "cart", "stop"].includes(op));
  const init = op === "start";
  if (init) {
    const state = bank.start(command.watch);
    check(state.items.length > 0);
    fs.closeSync(fs.openSync(file, "wx", 0o600));
  }
  const stat = fs.lstatSync(file);
  check(stat.isFile() && stat.nlink === 1);
  const db = new DatabaseSync(file, { timeout: 5000 });
  try {
    db.exec("PRAGMA trusted_schema=OFF; BEGIN IMMEDIATE;");
    if (init)
      db.exec(
        "CREATE TABLE ow_checks_v1(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL) STRICT",
      );
    const record = db.prepare("SELECT body FROM ow_checks_v1 WHERE id=1").get();
    check(init ? !record : !!record);
    const s = record && JSON.parse(record.body);
    let output;
    if (init) output = { state: bank.start(command.watch), status: "watching" };
    if (op === "offer") output = bank.step(s, command.today, command.text);
    if (op === "cart") output = bank.finish(s, command.today, command.bills);
    if (op === "stop") output = { state: bank.stop(s), status: "off" };
    const { state, ...reply } = output;
    if (init || state !== s)
      db.prepare(
        "INSERT OR REPLACE INTO ow_checks_v1(id,body) VALUES (1,?)",
      ).run(JSON.stringify(state));
    db.exec("COMMIT;");
    process.stdout.write(JSON.stringify(reply) + "\n");
  } finally {
    db.close();
  }
}
try {
  main();
} catch {
  process.stderr.write("hold\n");
  process.exitCode = 2;
}
