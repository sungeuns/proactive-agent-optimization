"use strict";

// Optional offline integration check. Never installs packages or contacts a server.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const sdk = path.join(
  root,
  "artifacts/mcp/node_modules/@modelcontextprotocol/client/package.json",
);
if (!fs.existsSync(sdk)) {
  console.log("SKIP local @modelcontextprotocol/client unavailable");
  process.exit(0);
}
const local = createRequire(path.join(root, "artifacts/mcp/package.json"));
const { Client } = local("@modelcontextprotocol/client");
const { StdioClientTransport } = local("@modelcontextprotocol/client/stdio");
const uri = "offerwatch://local/board";
const opts = { timeout: 4000 };
const dir = fs.realpathSync(
  fs.mkdtempSync(path.join(os.tmpdir(), "origin-client-")),
);
const filename = path.join(dir, "published.json");
const kit = process.argv[2] && path.resolve(process.argv[2]);

function publish(at, episode, extra = {}) {
  const board = {
    at,
    version: 1,
    store: "SHOP",
    currency: "KRW",
    channel: "mobile",
    offers: [
      { sku: "P1", price: 99000, active: true, start: 50, end: 200, episode },
    ],
    ...extra,
  };
  fs.writeFileSync(filename + ".next", JSON.stringify(board), { flag: "wx" });
  fs.renameSync(filename + ".next", filename);
  return board;
}

async function exercise(current) {
  const version = current ? "2026-07-28" : "2025-11-25";
  const first = publish(100, "E1");
  const transport = new StdioClientTransport({
    command: "python3",
    args: kit
      ? ["-I", "-B", "-S", kit, "mcp", filename]
      : ["-B", "-S", "-m", "tools.offerwatch_catch_origin", "mcp", filename],
    cwd: kit ? dir : root,
    env: {},
  });
  const client = new Client(
    { name: "board-reader", version: "1.0.0" },
    { versionNegotiation: { mode: current ? { pin: version } : "legacy" } },
  );
  const events = [];
  let subscriptionId;
  const send = transport.send.bind(transport);
  transport.send = (message, ...rest) => {
    assert.doesNotMatch(
      JSON.stringify(message),
      /published\.json|private|P1|99000|"sku"|"episode"|\.db/,
    );
    if (message.method === "subscriptions/listen") subscriptionId = message.id;
    return send(message, ...rest);
  };
  client.setNotificationHandler(
    "notifications/resources/updated",
    ({ params }) => events.push(params),
  );
  async function read(expected) {
    const result = await client.readResource({ uri }, opts);
    const [content] = result.contents;
    assert.equal(result.contents.length, 1);
    assert.equal(content.uri, uri);
    assert.equal(content.mimeType, "application/json");
    assert.deepEqual(JSON.parse(content.text), expected);
    assert.ok(!JSON.stringify(result).includes(dir));
  }
  try {
    await client.connect(transport, opts);
    assert.equal(client.getNegotiatedProtocolVersion(), version);
    assert.deepEqual(client.getServerCapabilities(), {
      resources: { subscribe: true },
    });
    const list = await client.listResources({}, opts);
    assert.deepEqual(
      list.resources.map((r) => r.uri),
      [uri],
    );
    let connection;
    if (current) {
      const filter = { resourceSubscriptions: [uri] };
      connection = await client.listen(filter, opts);
      assert.deepEqual(connection.honoredFilter, filter);
      assert.notEqual(subscriptionId, undefined);
    } else await client.subscribeResource({ uri }, opts);
    await read(first);
    publish(101, "E1", { private: "hidden" });
    await assert.rejects(
      client.readResource({ uri }, opts),
      (e) => e.code === -32603,
    );
    await delay(260);
    assert.deepEqual(events, []);
    const second = publish(102, "E2");
    const end = Date.now() + 3500;
    while (!events.length && Date.now() < end) await delay(15);
    const params = current
      ? {
          uri,
          _meta: { "io.modelcontextprotocol/subscriptionId": subscriptionId },
        }
      : { uri };
    assert.deepEqual(events, [params]);
    await read(second);
    publish(102, "E2");
    await delay(250);
    assert.equal(events.length, 1);
    if (current) {
      await connection.close();
      assert.equal(await connection.closed, "local");
    } else await client.unsubscribeResource({ uri }, opts);
    await read(second);
    const third = publish(103, "E3");
    await delay(260);
    await read(third);
    assert.equal(events.length, 1);
    assert.deepEqual(fs.readdirSync(dir), ["published.json"]);
    return { version, updates: events.length, reads: 4, rejected: 1 };
  } finally {
    await client.close();
  }
}

(async () => {
  try {
    const clients = [await exercise(false), await exercise(true)];
    console.log(
      JSON.stringify({ sdk: require(sdk).version, kit: Boolean(kit), clients }),
    );
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
