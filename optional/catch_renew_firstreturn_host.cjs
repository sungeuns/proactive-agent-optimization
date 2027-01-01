"use strict";
// Fixed local file, no model invocation, only a read-only resource.
const fs = require("node:fs");
const assert = require("node:assert/strict");
async function observe() {
  const name = process.argv[2];
  assert(/^[a-z]+$/.test(name));
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  const cfg = {
    mcp: {
      servers: {
        shop: {
          enabled: true,
          command: "/usr/bin/python3",
          args: ["-I", "-B", "-S", "/lab/ReturnMCP.py", "/tmp/public.json"],
        },
      },
    },
  };
  fs.writeFileSync("/tmp/config.json", JSON.stringify(cfg));
  const { createSessionMcpRuntime } =
    await import("/lab/openclaw/dist/agents/agent-bundle-mcp-runtime.js");
  const rt = await createSessionMcpRuntime({
    sessionId: "return-" + name,
    cfg,
    workspaceDir: "/tmp/workspace",
    manifestRegistry: { plugins: [] },
  });
  try {
    const catalog = await rt.getCatalog();
    assert.deepEqual(Object.keys(catalog.servers), ["shop"]);
    assert.equal(catalog.servers.shop.title, "offerwatch-firstreturn");
    assert.deepEqual(catalog.tools, []);
    const resources = await rt.listResources("shop", {});
    const uri = "offerwatch://local/first-return";
    assert.deepEqual(
      resources.map((r) => r.uri),
      [uri],
    );
    const result = await rt.readResource("shop", uri);
    const text = result.contents[0].text;
    assert.deepEqual(result, {
      contents: [{ uri, mimeType: "application/json", text }],
    });
    fs.writeFileSync(
      "/tmp/" + name + ".json",
      JSON.stringify({
        text,
        tools: catalog.tools.length,
        resources: resources.length,
      }),
      { flag: "wx" },
    );
  } finally {
    await rt.dispose();
    await rt.joinCleanup?.();
  }
}
observe()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
