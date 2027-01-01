"use strict";
// Local SDK and disposable seller CSV. An optional argv[2] selects a trusted zipapp.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: wait } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const pkg = path.resolve(
  process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp"),
);
const load = createRequire(path.join(pkg, "package.json"));
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(pkg, "node_modules/@modelcontextprotocol/client/package.json"),
  ),
).version;
assert.equal(sdk, "2.6.0");
const target = process.argv[2]
  ? [path.resolve(process.argv[2]), "public"]
  : [
      "-c",
      "import sys; sys.path.insert(0,sys.argv.pop(1)); from tools.offerwatch_renew_sentry_mcp import main; raise SystemExit(main())",
      root,
    ];
const uri = "offerwatch://local/delivered-price";
const header =
  "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms";
const scope = ["PocketLab", "CL-101", "04524"];
const opts = { timeout: 5000 };
function row(version, stock = true) {
  return [version, 100000 + version, 96000, 4000, stock, 130000];
}
function csv(...rows) {
  return [
    header,
    ...rows.map(([v, t, u, f, a, e]) =>
      [...scope, v, t, u, f, +a, e].join(","),
    ),
    "",
  ].join("\n");
}

async function run(version, home) {
  const modern = version === "2026-07-28";
  const file = path.join(home, "prices.csv");
  const changes = [];
  const apply = (text) => {
    if (text === null) return fs.unlinkSync(file);
    fs.writeFileSync(file + ".next", text, { flag: "wx" });
    fs.renameSync(file + ".next", file);
  };
  async function session(test) {
    const client = new Client(
      { name: "offerwatch-sentry-test", version: "1" },
      { versionNegotiation: { mode: modern ? { pin: version } : "legacy" } },
    );
    const events = [];
    client.setNotificationHandler(
      "notifications/resources/updated",
      ({ params }) => events.push(params.uri),
    );
    const transport = new StdioClientTransport({
      command: process.env.RENEW_PYTHON || "python3",
      args: ["-I", "-B", "-S", ...target, file],
      cwd: home,
      env: {},
    });
    async function read(expected) {
      const result = await client.readResource({ uri }, opts);
      assert.equal(result.contents.length, 1);
      const body = result.contents[0];
      assert.equal(body.uri, uri);
      assert.equal(body.mimeType, "application/json");
      assert.deepEqual(JSON.parse(body.text), { scope, price: expected });
    }
    async function update(label, raw, expected) {
      apply(raw);
      const deadline = Date.now() + 5000;
      while (events.length === 0 && Date.now() < deadline) await wait(10);
      assert.deepEqual(events.splice(0), [uri], label);
      if (expected) await read(expected);
      else
        await assert.rejects(
          client.readResource({ uri }, opts),
          (error) => error.code === -32603 && !error.message.includes(home),
        );
      changes.push(label);
    }
    try {
      await client.connect(transport, opts);
      assert.equal(client.getNegotiatedProtocolVersion(), version);
      assert.deepEqual(client.getServerCapabilities(), {
        resources: { subscribe: true },
      });
      const { resources } = await client.listResources({}, opts);
      assert.deepEqual(
        resources.map((r) => r.uri),
        [uri],
      );
      if (modern) {
        const filter = { resourceSubscriptions: [uri] };
        const listener = await client.listen(filter, opts);
        assert.deepEqual(listener.honoredFilter, filter);
      } else await client.subscribeResource({ uri }, opts);
      await test(read, update);
      await wait(220);
      assert.deepEqual(events, []);
    } finally {
      await client.close();
    }
  }
  apply(csv(row(1), row(2)));
  await session(async (read, update) => {
    await read(row(2));
    await update("held", csv(row(3, false)), row(3, false));
    await update("broken", "broken\n");
    await update("restored", csv(row(3, false)), row(3, false));
    await update("missing", null);
    await update("released", csv(row(4)), row(4));
    await update("rollback", csv(row(2)));
    await update("restored-again", csv(row(4)), row(4));
  });
  // A disconnected client receives no replay. Always read after re-subscribing.
  apply(csv(row(5, false)));
  await session(async (read, update) => {
    await read(row(5, false));
    await update("after-reconnect", csv(row(6)), row(6));
  });
  return { version, offlineRevision: 5, events: changes };
}
(async () => {
  const cases = [];
  for (const version of ["2025-11-25", "2026-07-28"]) {
    const home = fs.realpathSync(
      fs.mkdtempSync(path.join(os.tmpdir(), "ow-sentry-")),
    );
    try {
      cases.push(await run(version, home));
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
  console.log(JSON.stringify({ sdk, cases }));
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
