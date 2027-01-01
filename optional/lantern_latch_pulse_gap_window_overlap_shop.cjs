"use strict";

// A temporary seller directory contains the kit's merchant.py and public data.
// One fresh stdio session reads one immutable packet. No watch enters this process.
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const {
  publish,
} = require("../tools/lantern_latch_pulse_gap_window_overlap.cjs");
const load = require("node:module").createRequire(
  path.resolve(__dirname, "../artifacts/mcp/package.json"),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");

async function main() {
  assert.equal(process.argv.length, 3);
  const shop = path.resolve(process.argv[2]);
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  assert.ok(Array.isArray(input) && input.length === 3);
  const packet = publish(...input);
  const filename = randomUUID() + ".json";
  fs.writeFileSync(path.join(shop, filename), packet, {
    flag: "wx",
    mode: 0o600,
  });

  const transport = new StdioClientTransport({
    command: "python3",
    args: ["-I", "-B", "-S", "merchant.py", filename],
    cwd: shop,
  });
  const reads = [];
  const send = transport.send.bind(transport);
  transport.send = (msg, ...args) => {
    if (msg.method === "resources/read")
      reads.push(JSON.parse(JSON.stringify(msg)).params);
    return send(msg, ...args);
  };
  const client = new Client(
    { name: "trail-shop-check", version: "0.1.0" },
    { versionNegotiation: { mode: "legacy" } },
  );
  try {
    await client.connect(transport, { timeout: 5000 });
    const protocol = client.getNegotiatedProtocolVersion();
    assert.equal(protocol, "2025-11-25");
    assert.deepEqual(client.getServerCapabilities(), { resources: {} });
    const uri = "offerwatch://local/prices";
    const result = await client.readResource({ uri }, { timeout: 5000 });
    assert.deepEqual(reads, [{ uri }]);
    assert.deepEqual(result.contents, [
      { uri, mimeType: "application/json", text: packet },
    ]);
    return { protocol, params: reads[0], body: result.contents[0].text };
  } finally {
    await client.close();
  }
}

main()
  .then((result) => process.stdout.write(JSON.stringify(result) + "\n"))
  .catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
