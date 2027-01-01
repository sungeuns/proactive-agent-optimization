// Disposable local Node-RED instance. Built-in nodes, no editor and no script from messages.
"use strict";
const fs = require("node:fs");
const assert = require("node:assert/strict");
const port = Number(process.argv[2]);
assert.equal(__filename, "/lab/bridge.cjs");
assert.equal(process.cwd(), "/tmp/lab");
assert.equal(process.env.HOME, "/tmp/home");
assert(Number.isInteger(port) && port >= 1024 && port <= 65535);
const RED = require("node-red");
assert.equal(require("node-red/package.json").version, "5.0.12");
const flow = [
  { id: "main", type: "tab", label: "Local events" },
  {
    id: "receive",
    type: "tcp in",
    z: "main",
    server: "client",
    host: "127.0.0.1",
    port: String(port),
    datamode: "stream",
    datatype: "utf8",
    newline: "\\n",
    trim: false,
    wires: [["append"]],
  },
  {
    id: "append",
    type: "file",
    z: "main",
    filenameType: "str",
    filename: "/tmp/lab/events.jsonl",
    appendNewline: true,
    overwriteFile: "false",
    createDir: false,
    encoding: "utf8",
    wires: [[]],
  },
];
fs.writeFileSync("flows.json", JSON.stringify(flow));
RED.init({
  userDir: "/tmp/lab",
  flowFile: "flows.json",
  httpAdminRoot: false,
  httpNodeRoot: false,
  disableEditor: true,
  functionExternalModules: false,
  telemetry: { enabled: false, locked: true },
  externalModules: {
    autoInstall: false,
    modules: { allowInstall: false },
    palette: { allowInstall: false },
  },
  logging: { console: { level: "warn", metrics: false, audit: false } },
});
process.once("SIGTERM", async () => {
  try {
    await RED.stop();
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
