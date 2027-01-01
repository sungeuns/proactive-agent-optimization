"use strict";
// Run with an installed SDK and a trusted OfferWatch-Reconnect.zip. Local fixtures only.
const assert = require("node:assert/strict");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const pkg = path.resolve(
  process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp"),
);
const load = createRequire(path.join(pkg, "package.json"));
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(pkg, "node_modules/@modelcontextprotocol/client/package.json"),
  ),
).version;
assert.equal(sdk, "2.6.0");
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const kit = path.resolve(
  process.argv[2] || path.join(root, "artifacts/OfferWatch-Reconnect.zip"),
);
const python = process.env.RENEW_PYTHON || "python3";
const flags = ["-I", "-B", "-S"];
const uri = "offerwatch://local/regular-prices";
const opts = { timeout: 5000 };
const execute = promisify(execFile);

// The seller never receives the chosen items or the watcher's cutoff over MCP.
async function local(args, input) {
  const task = execute(python, [...flags, ...args], opts);
  task.child.stdin.end(input);
  return (await task).stdout;
}
const select = `
import json, sys
sys.path.insert(0, sys.argv[1])
from tools.offerwatch_renew_lookup import from_packet
result = from_packet(
    sys.stdin.buffer.read(), since=1767225600100, slots=2, watched=["BAG", "BOX"]
)
print(json.dumps(result))
`;
async function read(client) {
  const { contents } = await client.readResource({ uri }, opts);
  assert.equal(contents.length, 1);
  assert.equal(contents[0].uri, uri);
  assert.equal(contents[0].mimeType, "application/json");
  const result = JSON.parse(await local(["-c", select, kit], contents[0].text));
  assert.equal(result.status, "candidates_only");
  return result;
}

async function run(version, change, home, rows) {
  const modern = version === "2026-07-28";
  const file = path.join(home, "prices.csv");
  const state = path.join(home, "private", "ledger.sqlite");
  fs.mkdirSync(path.dirname(state), { mode: 0o700 });
  function publish(n) {
    fs.writeFileSync(file + ".next", rows.slice(0, n).join("\n") + "\n", {
      flag: "wx",
    });
    fs.renameSync(file + ".next", file);
  }
  const args = (cmd) => [kit, cmd, "Demo", file, state];
  publish(17);
  await local(args("init"));
  const events = [];
  async function session(work) {
    const client = new Client(
      { name: "offerwatch-reader", version: "1" },
      { versionNegotiation: { mode: modern ? { pin: version } : "legacy" } },
    );
    client.setNotificationHandler(
      "notifications/resources/updated",
      ({ params }) => events.push(params.uri),
    );
    const transport = new StdioClientTransport({
      command: python,
      args: [...flags, ...args("mcp")],
      cwd: home,
      env: {},
    });
    try {
      await client.connect(transport, opts);
      assert.equal(client.getNegotiatedProtocolVersion(), version);
      assert.equal(client.getServerCapabilities().resources.subscribe, true);
      return await work(client);
    } finally {
      // End the session while subscribed. A new process must establish its own subscription.
      await client.close();
    }
  }
  async function subscribe(client) {
    if (!modern) return client.subscribeResource({ uri }, opts);
    const filter = { resourceSubscriptions: [uri] };
    const handle = await client.listen(filter, opts);
    assert.deepEqual(handle.honoredFilter, filter);
  }
  async function baseline(client) {
    const early = await read(client);
    assert.equal(early.observed_ms[1], 1767657600100);
    assert.deepEqual(early.check, []);
    return early.check;
  }
  let cached;
  if (change === "offline") {
    cached = await session(async (client) => {
      await subscribe(client);
      return baseline(client);
    });
    publish(25);
  }
  return session(async (client) => {
    // This early read is the intentionally stale comparison, never the final decision.
    if (change === "before") {
      cached = await baseline(client);
      publish(25);
    }
    await subscribe(client);
    if (change === "after") publish(25);
    // On every connect, read *after* the acknowledgment, even if no event arrived.
    const fresh = await read(client);
    assert.equal(fresh.observed_ms[1], 1767916800100);
    assert.deepEqual(fresh.check, ["BAG"]);
    async function onUpdate() {
      const limit = Date.now() + 4000;
      while (events.length === 0 && Date.now() < limit) await delay(15);
      assert.deepEqual(events, [uri]);
      const result = await read(client);
      assert.deepEqual(events, [uri]);
      return result;
    }
    if (change === "after") {
      assert.deepEqual(await onUpdate(), fresh);
    } else {
      await delay(300);
      assert.deepEqual(events, []);
    }
    const summary = {
      version,
      change,
      cached,
      fresh: fresh.check,
      events: events.length,
    };
    // After reconnecting, prove the new subscription delivers the *next* change.
    if (change === "offline") {
      publish(33);
      const next = await onUpdate();
      assert.equal(next.observed_ms[1], 1768089600100);
      assert.deepEqual(next.check, ["BAG", "BOX"]);
      summary.nextEvents = events.length;
      summary.next = next.check;
    }
    return summary;
  });
}

(async () => {
  const csv = await local([
    "-c",
    'import sys, zipfile; sys.stdout.buffer.write(zipfile.ZipFile(sys.argv[1]).read("examples/renew-calendar/shift.csv"))',
    kit,
  ]);
  const rows = csv.split("\n");
  const cases = [];
  for (const version of ["2025-11-25", "2026-07-28"]) {
    for (const change of ["before", "after", "offline"]) {
      const home = fs.realpathSync(
        fs.mkdtempSync(path.join(os.tmpdir(), "ow-sdk-")),
      );
      try {
        cases.push(await run(version, change, home, rows));
      } finally {
        fs.rmSync(home, { recursive: true, force: true });
      }
    }
  }
  console.log(JSON.stringify({ sdk, cases }));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
