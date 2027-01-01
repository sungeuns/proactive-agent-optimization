"use strict";
// Synthetic carts only. Start under the isolated supervisor.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const { receiver } = require("./receiver.cjs");
const [mode, campaign, phase] = process.argv.slice(2);
assert.equal(__filename, "/lab/optional/dispatch_host/run.cjs");
assert.equal(process.cwd(), "/tmp/lab");
assert(
  ["ram", "immediate", "disk"].includes(mode) && ["A", "B"].includes(campaign),
);
assert(
  ["first", "sale", "resume", "repeat", "updated", "late"].includes(phase),
);
assert.equal(require("node-red/package.json").version, "5.0.12");
const RED = require("node-red");
const db = new DatabaseSync("private.db", { readOnly: false });
db.exec("PRAGMA synchronous=FULL");
const record = db.prepare("INSERT INTO carts VALUES (?,?,?,?,?,?)");

function cart(id, request, signal) {
  signal.throwIfAborted();
  const i = Number(id.slice(1)),
    grp = i % 8;
  const p = 9700 + 500 * ((i + Number(campaign === "B")) % 7);
  const fee = grp === 0 ? 300 : grp === 3 ? 301 : 299;
  const row =
    grp === 2
      ? [request.item, null, null, null]
      : [request.item, p, p + fee, fee];
  const observedAt = Date.now();
  assert.equal(request.item, "P" + (i + 1));
  assert.equal(request.rev, 3);
  record.run(id, ...row, observedAt);
  return { forRequest: request, row, observedAt };
}
const receive = receiver({
  db,
  campaign,
  durable: mode === "disk",
  immediate: mode === "immediate",
  cart,
  afterSave(id, done) {
    if (id === "A127" && done && phase === "sale") process.exit(71);
  },
});
let reads = 0;
let calls = 0;
function fail(e) {
  console.error(e);
  process.exit(2);
}
function complete(counts) {
  setImmediate(async () => {
    try {
      await RED.stop();
      db.close();
      fs.writeFileSync(
        "observation.json",
        JSON.stringify({ counts, reads, calls, ended: Date.now() }),
      );
      process.exit(0);
    } catch (err) {
      fail(err);
    }
  });
}
fs.copyFileSync(__dirname + "/flow.json", "flows.json");
RED.init({
  userDir: process.cwd(),
  flowFile: "flows.json",
  httpAdminRoot: false,
  httpNodeRoot: false,
  disableEditor: true,
  functionExternalModules: false,
  functionGlobalContext: {
    complete,
    receive(text) {
      assert.equal(++calls, 1);
      fs.writeFileSync(
        "source.json",
        JSON.stringify({ reads, calls, text, at: Date.now() }),
      );
      return receive(text);
    },
  },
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
setTimeout(() => fail(Error("Node-RED did not finish")), 14000);
RED.start().catch(fail);
