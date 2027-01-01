"use strict";

// Local protocol test on bundled fixtures. The reader's watch and database
// never enter the stdio server's request, command line or working directory.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const cp = require("node:child_process");
const load = require("node:module").createRequire(
  path.resolve(__dirname, "../artifacts/mcp/package.json"),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const dir = path.resolve(process.argv[2]);
const shop = path.join(dir, "seller");
const device = path.join(dir, "agent");
const uri = "offerwatch://local/prices";
const protocol = "2025-11-25";
const stats = {
  protocol,
  sessions: 0,
  read: 0,
  refused: 0,
  local: 0,
  checks: 0,
  empty: 0,
  replay: 0,
  withdrawn: 0,
  observed: [],
};
async function obtain(name) {
  const handle = name + ".json";
  const transport = new StdioClientTransport({
    command: "python3",
    args: ["-I", "-B", "-S", "merchant.py", handle],
    cwd: shop,
  });
  const sent = [];
  const write = transport.send.bind(transport);
  transport.send = (msg, ...args) => {
    sent.push(JSON.stringify(msg));
    return write(msg, ...args);
  };
  const client = new Client(
    { name: "trail-local-check", version: "0.1.0" },
    { versionNegotiation: { mode: "legacy" } },
  );
  try {
    await client.connect(transport, { timeout: 5000 });
    stats.sessions++;
    assert.equal(client.getNegotiatedProtocolVersion(), protocol);
    assert.deepEqual(client.getServerCapabilities(), { resources: {} });
    const { resources } = await client.listResources({}, { timeout: 5000 });
    assert.equal(resources.length, 1);
    assert.equal(resources[0].uri, uri);
    const file = fs.readFileSync(path.join(shop, handle), "ascii");
    let received;
    for (let j = 0; j < 2; j++) {
      const response = await client.readResource({ uri }, { timeout: 5000 });
      assert.deepEqual(response.contents, [
        { uri, mimeType: "application/json", text: file },
      ]);
      assert.deepEqual(JSON.parse(sent.at(-1)).params, { uri });
      stats.read++;
      received = response.contents[0].text;
    }
    assert.ok(
      !/BOOK|PEN|cursor|priceLimit|budget|100000|102000|\\.db/.test(
        sent.join(""),
      ),
    );
    for (const [params, code] of [
      [{ uri: "offerwatch://local/order" }, -32002],
      [{ uri, unexpected: 1 }, -32602],
    ]) {
      const calls = sent.length;
      await assert.rejects(
        client.readResource(params, { timeout: 5000 }),
        (err) => err.code === code,
      );
      assert.equal(sent.length, calls + 1);
      stats.refused++;
    }
    const after = await client.readResource({ uri }, { timeout: 5000 });
    assert.equal(after.contents[0].text, received);
    assert.deepEqual(JSON.parse(sent.at(-1)).params, { uri });
    stats.read++;
    return after.contents[0].text;
  } finally {
    await client.close();
  }
}
function local(user, op, t, input, expect) {
  const when = String(1700000000 + t);
  const args = ["-I", "-B", "-S", "watch.py", op, user + ".db"];
  if (op === "init") args.push(user + ".json");
  if (op !== "withdraw") args.push(when, when);
  // Use a bounded, immutable regular file like the documented shell redirection.
  // The CLI rejects trailing bytes and consumes EOF before accepting the snapshot.
  let fd, result;
  try {
    if (input !== null) {
      const file = path.join(device, "sample-" + stats.local + ".json");
      fs.writeFileSync(file, input, { flag: "wx", mode: 0o600 });
      fd = fs.openSync(file, "r");
    }
    result = JSON.parse(
      cp.execFileSync("python3", args, {
        cwd: device,
        stdio: [fd ?? "ignore", "pipe", "pipe"],
        timeout: 5000,
      }),
    );
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
  assert.equal(result.status, expect);
  for (const key of ["sent", "may_display", "scheduled"])
    assert.equal(result[key], false);
  stats.local++;
  if (["replay", "empty", "withdrawn"].includes(expect)) stats[expect]++;
  if (expect === "review") {
    assert.equal(result.total, 99000);
    stats.observed.push(result.over_at);
    stats.checks++;
  }
}
async function main() {
  const first = await obtain("first"),
    second = await obtain("second"),
    latest = await obtain("latest");
  const repeated = await obtain("repeated"),
    end = await obtain("final");
  local("early", "init", 200, first, "started");
  local("early", "sync", 300, second, "advanced");
  local("early", "take", 300, null, "review");
  local("early", "take", 300, null, "empty");
  // Same SKU, different last read or private budget.
  local("later", "init", 300, second, "started");
  local("higher", "init", 300, second, "started");
  local("closed", "init", 300, second, "started");
  local("closed", "withdraw", 0, null, "withdrawn");
  local("closed", "sync", 500, latest, "withdrawn");
  for (const user of ["early", "later", "higher"]) {
    local(user, "sync", 500, latest, "advanced");
    local(user, "sync", 500, latest, "replay");
    local(user, "take", 500, null, user === "higher" ? "empty" : "review");
    local(user, "sync", 500, latest, "replay");
    local(user, "take", 500, null, "empty");
    local(user, "sync", 600, repeated, "advanced");
    local(user, "take", 600, null, "empty");
    local(user, "sync", 700, end, "advanced");
    local(user, "take", 700, null, "empty");
  }
  assert.deepEqual(stats.observed, [1700000200, 1700000400, 1700000400]);
  process.stdout.write(JSON.stringify(stats) + "\n");
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
