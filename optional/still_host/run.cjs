"use strict";
const { DatabaseSync } = require("node:sqlite");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { recover, controlForLab } = require("./receiver.cjs");
const { createHash } = require("node:crypto");
assert.equal(process.cwd(), "/tmp/lab");
assert.equal(__filename, "/lab/optional/still_host/run.cjs");
assert.equal(require("node-red/package.json").version, "5.0.12");
const RED = require("node-red");
let reads = 0,
  calls = 0;
function fail(error) {
  console.error(error);
  process.exit(2);
}
async function receive(text) {
  assert.equal(++calls, 1);
  const log = {
    at: Date.now(),
    body: createHash("sha256").update(text).digest("hex"),
    results: {},
  };
  for (const mode of ["whole", "rounded", "continuous"]) {
    const db = new DatabaseSync(mode + ".db");
    try {
      db.exec("PRAGMA synchronous=FULL");
      log.results[mode] =
        mode === "continuous"
          ? recover(db, text)
          : controlForLab(db, text, mode);
    } finally {
      db.close();
    }
  }
  return log;
}
function complete(log) {
  setImmediate(async () => {
    try {
      await RED.stop();
      fs.writeFileSync(
        "observation.json",
        JSON.stringify({ ...log, reads, calls, ended: Date.now() }),
      );
      process.exit(0);
    } catch (e) {
      fail(e);
    }
  });
}
fs.copyFileSync("/lab/optional/dispatch_host/flow.json", "flows.json");
RED.init({
  userDir: process.cwd(),
  flowFile: "flows.json",
  httpAdminRoot: false,
  httpNodeRoot: false,
  disableEditor: true,
  functionExternalModules: false,
  functionGlobalContext: { complete, receive },
  telemetry: { enabled: false, locked: true },
  externalModules: {
    autoInstall: false,
    modules: { allowInstall: false },
    palette: { allowInstall: false },
  },
  logging: { console: { level: "error", metrics: false, audit: false } },
});
RED.hooks.add("onSend", (events) => {
  for (const event of events) if (event.source.node.type === "file in") reads++;
});
setTimeout(() => fail(Error("No local result")), 14000);
RED.start().catch(fail);
