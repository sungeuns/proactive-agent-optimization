"use strict";
const path = require("node:path"),
  assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const root = path.resolve(__dirname, "..");
const load = require("node:module").createRequire(
  path.join(root, "artifacts/mcp/package.json"),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const T = require("../tools/lantern_timing.cjs");
async function main() {
  const mode = process.argv[2];
  assert.ok(["--sample", "--lab"].includes(mode));
  const args =
    mode === "--lab"
      ? ["-B", "-m", "optional.lantern_mcp", mode]
      : ["-I", "-B", "examples/lantern/merchant.py", mode];
  const transport = new StdioClientTransport({
    command: "python3",
    args,
    cwd: root,
    stderr: "inherit",
  });
  const client = new Client(
    { name: "lantern-local-probe", version: "0.2.0" },
    { versionNegotiation: { mode: "legacy" } },
  );
  const errors = [];
  client.onerror = (e) => errors.push(e.code);
  try {
    await client.connect(transport, { timeout: 60000 });
    assert.equal(client.getNegotiatedProtocolVersion(), "2025-11-25");
    const { tools } = await client.listTools();
    assert.equal(tools.length, 1);
    const [tool] = tools;
    assert.equal(tool.name, "get_coupon_timing");
    assert.equal(tool.annotations.readOnlyHint, true);
    assert.deepEqual(tool.inputSchema.required, ["check"]);
    const ask = (input) =>
      client.callTool({ name: tool.name, arguments: input });
    const check = randomBytes(16).toString("hex");
    const result = await ask({ check });
    assert.equal(result.isError, false);
    const d = result.structuredContent;
    assert.deepEqual(JSON.parse(result.content[0].text), d);
    assert.equal(d.check, check);
    assert.equal(d.last, true);
    assert.equal(d.expires, null);
    const now = Math.floor(Date.now() / 1000);
    const states = [];
    for (const [early, limited] of [
      [false, false],
      [true, false],
      [true, true],
    ]) {
      const doc = {
        now,
        at: now + 60,
        lead: 2,
        early,
        limited,
        label: "LAB-LIGHTS",
        check,
        format: "json",
        body: result.content[0].text,
      };
      states.push(T.run(JSON.stringify(doc)).state);
    }
    assert.deepEqual(states, ["later", "later", "now"]);
    for (const input of [
      { check },
      { check: "bad" },
      { check: randomBytes(16).toString("hex"), budget: 99000 },
      {},
    ]) {
      const res = await ask(input);
      assert.equal(res.isError, true);
      assert.equal(res.structuredContent, undefined);
    }
    const fresh = await ask({ check: randomBytes(16).toString("hex") });
    assert.equal(fresh.isError, false);
    assert.notEqual(fresh.structuredContent.check, check);
    assert.deepEqual(errors, []);
    console.log(
      JSON.stringify({
        mode,
        protocol: client.getNegotiatedProtocolVersion(),
        tool: tool.name,
        reads: 2,
        refused: 4,
        states,
      }),
    );
  } finally {
    await client.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
