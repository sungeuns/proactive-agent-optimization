"use strict";
const assert = require("node:assert/strict");
const workspace = "/tmp/workspace";
const keys = [];

async function run() {
  assert.equal(__filename, "/lab/worker.cjs");
  assert.equal(process.cwd(), workspace);
  assert.equal(process.env.HOME, "/tmp/home");
  assert.equal(process.env.OPENCLAW_STATE_DIR, "/tmp/state");
  assert.equal(process.env.OPENCLAW_CONFIG_PATH, "/tmp/config.json");
  const { n: createReadTool } =
    await import("/lab/openclaw/dist/tools-Bm8a3Kze.mjs");
  const reader = createReadTool(workspace);
  const quotes = [];
  for (const [i, key] of keys.entries()) {
    assert.equal(key, "case" + i + ".json");
    const reply = await reader.execute("quote" + i, {
      path: workspace + "/skills/offerwatch/" + key,
    });
    assert.equal(reply.content.length, 1);
    assert.equal(reply.content[0].type, "text");
    quotes.push(JSON.parse(reply.content[0].text));
  }
  process.stdout.write(JSON.stringify({ node: process.versions.node, quotes }));
}
run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
