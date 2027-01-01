"use strict";
// Isolated Node-RED. Only the Python supervisor chooses the mode and fault points.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const crypto = require("node:crypto");
const { DatabaseSync } = require("node:sqlite");
const RED = require("node-red");
const [method, number, boot] = process.argv.slice(2);
const port = Number(number);
assert.equal(__filename, "/lab/ack.cjs");
assert(["early", "file", "commit"].includes(method));
assert.equal(process.cwd(), "/tmp/lab/" + method);
assert.equal(process.env.HOME, "/tmp/home");
assert.equal(require("node-red/package.json").version, "5.0.12");
assert(Number.isInteger(port) && port > 1023 && port <= 65535);
assert(["first", "retry", "resume", "blocked", "repaired"].includes(boot));
const deny = boot === "blocked";
const db = method === "commit" ? new DatabaseSync("inbox.db") : null;
if (db) {
  db.exec(
    "PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, body TEXT NOT NULL)",
  );
  if (deny) db.exec("PRAGMA query_only = ON");
}
const mark = (kind) => fs.appendFileSync("marks", kind + "\n");
const fingerprint = (line) =>
  crypto
    .createHash("sha256")
    .update(line + "\n")
    .digest("hex");
function save(line) {
  const id = fingerprint(line);
  try {
    db.exec("BEGIN IMMEDIATE");
    db.prepare(
      "INSERT INTO inbox(id,body) VALUES(?,?) ON CONFLICT(id) DO NOTHING",
    ).run(id, line);
    assert.equal(
      db.prepare("SELECT body FROM inbox WHERE id=?").get(id).body,
      line,
    );
    db.exec("COMMIT");
    return true;
  } catch (err) {
    if (db.isTransaction) db.exec("ROLLBACK");
    mark("error:" + (err.errstr || err.code));
    return false;
  }
}
function fn(id, func, next) {
  return { id, z: "main", type: "function", func, outputs: 1, wires: [next] };
}
const flow = [
  { id: "main", type: "tab", label: "Local receipt only" },
  {
    id: "receive",
    z: "main",
    type: "tcp in",
    server: "client",
    host: "127.0.0.1",
    port: number,
    datamode: "stream",
    datatype: "utf8",
    newline: "\\n",
    trim: false,
    wires: [method === "early" ? ["ack", "gate"] : ["gate"]],
  },
  fn(
    "gate",
    `
    if(global.get("paused")()) {
      global.get("mark")("queued");
      setTimeout(()=>node.send(msg), 10000);
      return;
    }
    return msg;`,
    ["store"],
  ),
  method === "commit"
    ? fn("store", 'return global.get("save")(msg.payload) ? msg : null;', [
        "ack",
      ])
    : {
        id: "store",
        type: "file",
        z: "main",
        filenameType: "str",
        filename: process.cwd() + (deny ? "/directory" : "/inbox.jsonl"),
        appendNewline: true,
        overwriteFile: "false",
        createDir: false,
        encoding: "utf8",
        wires: [method === "early" ? [] : ["ack"]],
      },
  {
    id: "errors",
    type: "catch",
    z: "main",
    scope: ["store"],
    uncaught: false,
    wires: [["failed"]],
  },
  fn(
    "failed",
    'global.get("mark")("error:"+(msg.error.code||msg.error.message.match(/EISDIR/)?.[0]||"caught"));return null;',
    [],
  ),
  fn(
    "ack",
    'msg.payload = JSON.stringify({ack:global.get("fingerprint")(msg.payload)})+"\\n"; return msg;',
    ["return-path"],
  ),
  {
    id: "return-path",
    z: "main",
    type: "tcp out",
    beserver: "reply",
    end: false,
    base64: false,
    wires: [],
  },
];
for (const [index, item] of flow.entries())
  if (item.z) {
    item.x = 200 * index;
    item.y = 160;
  }
fs.writeFileSync("flows.json", JSON.stringify(flow));
RED.init({
  userDir: process.cwd(),
  flowFile: "flows.json",
  httpAdminRoot: false,
  httpNodeRoot: false,
  functionGlobalContext: {
    mark,
    paused: () => fs.existsSync("pause"),
    fingerprint,
    save,
  },
  disableEditor: true,
  functionExternalModules: false,
  telemetry: { enabled: false, locked: true },
  externalModules: {
    autoInstall: false,
    modules: { allowInstall: false },
    palette: { allowInstall: false },
  },
  logging: { console: { level: "error", metrics: false, audit: false } },
});
process.once("SIGTERM", async () => {
  try {
    await RED.stop();
    db?.close();
    process.exit(0);
  } catch (e) {
    console.error(e);
    process.exit(1);
  }
});
RED.start().catch((err) => {
  console.error(err);
  process.exit(1);
});
