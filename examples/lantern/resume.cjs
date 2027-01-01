"use strict";
// Standalone stdio exercise for one fixed synthetic merchant. No account or network.
const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { join } = require("node:path");
const { parse } = require("../../tools/bookmark.cjs");
const { plan, decide } = require("../../tools/lantern_binding.cjs");
const token = () => randomBytes(16).toString("hex");
const now = () => Math.floor(Date.now() / 1000);
const merchant = "https://offerwatch.invalid";

// Simulate restoring a trusted host's records. Only the host records approval.
function restore(start) {
  const saved = ["end", "global", "unsure", "revoked", "otherStore"].map(
    (name) => ({
      name,
      grant: {
        watch: token(),
        merchant,
        label: "LAB-LIGHTS",
        purpose: ["revoked", "otherStore"].includes(name) ? "global" : name,
        approved: name !== "unsure",
        start,
        end: start + 3600,
        at: start + 1800,
        early: true,
        lead: 60,
      },
    }),
  );
  return parse(JSON.stringify(saved));
}

async function resume() {
  const records = restore(now());
  const child = spawn(
    "python3",
    ["-I", "-B", join(__dirname, "directory.py"), "--sample", "ko"],
    { timeout: 10000 },
  );
  const closed = once(child, "close");
  const lines = createInterface({ input: child.stdout })[
    Symbol.asyncIterator
  ]();
  let id = 0,
    publicReads = 0;
  function send(message) {
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", ...message }) + "\n");
  }
  async function request(method, params = {}) {
    if (method === "tools/call") publicReads++;
    send({ method, params, id: ++id });
    const reply = parse((await lines.next()).value);
    assert.equal(reply.jsonrpc, "2.0");
    assert.equal(reply.id, id);
    assert.ok(reply.result && !reply.error);
    return reply.result;
  }
  try {
    const version = "2025-11-25";
    const hello = await request("initialize", {
      protocolVersion: version,
      capabilities: {},
      clientInfo: { name: "roster-stdio-example", version: "1.0.0" },
    });
    assert.equal(hello.protocolVersion, version);
    send({ method: "notifications/initialized" });
    const { tools } = await request("tools/list");
    const check = token();
    const pending = [];
    const states = {};
    for (const { name, grant } of records) {
      const session = {
        merchant: name === "otherStore" ? "https://other.invalid" : merchant,
        watch: grant.watch,
        trusted: true,
        active: name !== "revoked",
        tools,
      };
      const action = plan(grant, session, check, now());
      if (!action) states[name] = "no_request";
      else pending.push({ name, grant, session, action });
    }
    assert.deepEqual(
      pending.map((p) => p.name),
      ["end", "global"],
    );
    const [{ action }, second] = pending;
    assert.deepEqual(action, second.action);
    // This one public observation contains no individual watch identifier.
    const observation = await request("tools/call", action);
    for (const { name, grant, session } of pending)
      states[name] = decide(grant, session, check, observation, now()).state;
    assert.equal(states.end, "later");
    assert.equal(states.global, "now");
    return { publicReads, nextCheck: states };
  } finally {
    child.stdin.end();
    await lines.return();
    const [code] = await closed;
    assert.equal(code, 0);
  }
}
module.exports = { resume };
if (require.main === module)
  resume().then((report) => console.log(JSON.stringify(report, null, 2)));
