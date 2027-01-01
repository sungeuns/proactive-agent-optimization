"use strict";
// Isolated stdio timing harness. The controller requests only the full public list.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");
const { createInterface } = require("node:readline");
const root = path.resolve(__dirname, "..");
const local = createRequire(path.join(root, "artifacts/mcp/package.json"));
const { Client } = local("@modelcontextprotocol/client");
const { StdioClientTransport } = local("@modelcontextprotocol/client/stdio");
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(
      root,
      "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json",
    ),
  ),
).version;
assert.equal(sdk, "2.6.0");
const [python, version, csv, state, mode] = process.argv.slice(2);
assert.ok(["old", "new"].includes(mode));
const uri = "offerwatch://local/regular-prices";
const opts = { timeout: 2000 };
const channel = new StdioClientTransport({
  command: python,
  args: [
    "-B",
    "-S",
    "-m",
    ...(mode === "old"
      ? ["tools.offerwatch_renew_lookup_mcp", csv]
      : ["tools.offerwatch_renew_checkpoint", "mcp", "Store", csv, state]),
  ],
  cwd: root,
  env: {},
  stderr: "pipe",
});
const transcript = [];
const send = channel.send.bind(channel);
channel.send = (message, ...rest) => {
  assert.doesNotMatch(
    JSON.stringify(message),
    /WX-|\.csv|\.sqlite|100000|95000|registered|cap_ms|\/tmp/,
  );
  transcript.push(message.method);
  return send(message, ...rest);
};
const client = new Client(
  { name: "price-panel", version: "0.1.0" },
  {
    versionNegotiation: {
      mode: version === "2025-11-25" ? "legacy" : { pin: version },
    },
  },
);
function emit(row) {
  process.stdout.write(JSON.stringify(row) + "\n");
}
async function main() {
  await client.connect(channel, opts);
  assert.equal(client.getNegotiatedProtocolVersion(), version);
  const resources = await client.listResources({}, opts);
  assert.deepEqual(
    resources.resources.map((x) => x.uri),
    [uri],
  );
  const reader = createInterface({ input: process.stdin, terminal: false });
  for await (const line of reader) {
    if (line === "exit") break;
    assert.equal(line, "read");
    const start = Date.now();
    const result = await client.readResource({ uri }, opts);
    const end = Date.now();
    assert.equal(result.contents.length, 1);
    const [card] = result.contents;
    assert.equal(card.uri, uri);
    assert.equal(card.mimeType, "application/json");
    emit({ start, end, text: card.text, version, sdk, calls: [...transcript] });
  }
  reader.close();
}
main()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => client.close());
