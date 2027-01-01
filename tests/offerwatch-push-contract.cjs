"use strict";
// Exercise the literal OpenAPI examples against the unpacked server.
const { createHmac, randomBytes } = require("node:crypto");
const assert = require("node:assert/strict");
const { once } = require("node:events");
const { createServer } = require("node:http");
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { resolve, join } = require("node:path");
const { test } = require("node:test");
const root = process.argv[2]
  ? resolve(process.argv[2])
  : resolve(__dirname, "../integrations/push");
const { bridge } = require(join(root, "server.cjs"));
const { binding } = require(join(root, "binding.cjs"));
const { run, local } = require(join(root, "agent.cjs"));
const { now, openState } = require(join(root, "state.cjs"));
const spec = require("../docs/push.openapi.json");
const stream = spec["x-mcp"];
const event =
  spec.webhooks[stream.event].post.requestBody.content["application/json"]
    .example;
const [route, get] = Object.entries(spec.paths)[0];
const state = get.get.responses[200].content["application/json"].example;
function config(t) {
  const dir = mkdtempSync(join(tmpdir(), "push-check-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return {
    OW_STATE_DIR: dir,
    OW_SOURCE: "resource",
    OW_WATCH_ID: "first",
    OW_EXPIRES: String(now() + 120),
    OW_RULE: "state",
    OW_TARGET: state.status,
    OW_SUBJECT: event.subject,
    OW_RESOURCE_URL: "https://example.org" + route,
    OW_RESOURCE_SECRET: randomBytes(32).toString("hex"),
    OW_RESOURCE_READ_TOKEN: randomBytes(32).toString("hex"),
  };
}
test("published webhook and read examples map to the advertised MCP data", async (t) => {
  t.mock.method(Date, "now", () => event.timestamp * 1000);
  const env = config(t);
  const db = openState(env.OW_STATE_DIR);
  try {
    let response = { ...state, revision: 1, status: "queued" };
    const server = bridge(env, db, async (url) => {
      assert.equal(url, env.OW_RESOURCE_URL);
      return Response.json(response);
    });
    const contract = binding(env);
    assert.equal(contract.tool, stream.tool);
    assert.equal(contract.event, stream.event);
    assert.deepEqual(contract.args, stream.arguments);
    await server.read();
    response = state;
    const raw = Buffer.from(JSON.stringify(event));
    const name = spec.components.securitySchemes.signature.name.toLowerCase();
    const mac = createHmac("sha256", env.OW_RESOURCE_SECRET)
      .update(raw)
      .digest("hex");
    const hint = server.accept({ [name]: mac }, raw);
    assert.deepEqual(hint.data, stream.eventData);
    assert.deepEqual(JSON.parse(await server.read()), stream.readResult);
  } finally {
    db.close();
  }
});
test(
  "revocation wakes an idle listener without a second read",
  { timeout: 15000 },
  async (t) => {
    const env = config(t);
    let reads = 0;
    const api = createServer((req, res) => {
      reads++;
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ...state, status: "queued" }));
    });
    const reserve = createServer();
    for (const s of [api, reserve]) {
      s.listen(0, "127.0.0.1");
      await once(s, "listening");
    }
    env.OW_PORT = String(reserve.address().port);
    const labEnv = { OW_LAB_PORT: String(api.address().port) };
    await new Promise((resolve) => reserve.close(resolve));
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 10000);
    try {
      let revoked = false;
      const counts = await run(env, {
        entry: join(root, "lab-server.cjs"),
        labEnv,
        signal: abort.signal,
        report(msg) {
          if (msg.kind === "ready") revoked = local("revoke", env).revoked;
        },
      });
      assert.equal(abort.signal.aborted, false);
      assert.equal(revoked, true);
      assert.equal(reads, 1);
      assert.deepEqual(counts, { reads: 1, polls: 0, streams: 1 });
      assert.deepEqual(local("inbox", env), {
        status: "revoked",
        receipt: null,
      });
    } finally {
      clearTimeout(timer);
      api.close();
      api.closeAllConnections();
    }
  },
);
