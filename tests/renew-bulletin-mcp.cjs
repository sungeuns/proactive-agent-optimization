"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { createRequire } = require("node:module");
const { spawnSync } = require("node:child_process");
const wait = require("node:timers/promises").setTimeout;
const root = path.resolve(__dirname, "..");
const load = createRequire(
  path.resolve(
    process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp"),
    "package.json",
  ),
);
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const sdk = load(
  "./node_modules/@modelcontextprotocol/client/package.json",
).version;
const kit = process.argv[2] ? path.resolve(process.argv[2]) : null;
const uri = "offerwatch://local/board";
const prefix = kit
  ? ["-I", "-B", "-S", kit]
  : ["-B", "-S", "-m", "tools.offerwatch_renew_bulletin_host"];
async function one(version) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "ow-bulletin-test-"));
  const file = path.join(d, "notice.json");
  const run = (args) => {
    const p = spawnSync("python3", [...prefix, ...args], {
      cwd: kit ? d : root,
      encoding: "utf8",
      timeout: 8000,
    });
    assert.equal(p.status, 0, p.stderr);
    return p.stdout;
  };
  const config = kit
    ? JSON.parse(run(["config", d])).mcpServers["offerwatch-bulletin"]
    : { command: "python3", args: [...prefix, "serve", d] };
  const client = new Client(
    { name: "bulletin-rehearsal", version: "1" },
    {
      versionNegotiation: {
        mode: version === "2026-07-28" ? { pin: version } : "legacy",
      },
    },
  );
  const transport = new StdioClientTransport({
    ...config,
    cwd: kit ? d : root,
    env: {},
    stderr: "inherit",
    maxBufferSize: 131072,
  });
  let updates = 0;
  client.setNotificationHandler("notifications/resources/updated", (msg) => {
    assert.equal(msg.params.uri, uri);
    updates++;
  });
  async function changed(n) {
    const stop = Date.now() + 6000;
    while (updates < n && Date.now() < stop) await wait(10);
    assert.equal(updates, n);
  }
  async function read() {
    const v = JSON.parse(
      (await client.readResource({ uri }, { timeout: 2000 })).contents[0].text,
    );
    assert.deepEqual(
      Object.keys(v).sort(),
      v.state === "quiet" ? ["state"] : ["atMs", "state", "untilMs"],
    );
    return v;
  }
  try {
    await client.connect(transport, { timeout: 4000 });
    assert.equal(client.getNegotiatedProtocolVersion(), version);
    assert.deepEqual(
      (await client.listResources()).resources.map((x) => x.uri),
      [uri],
    );
    await assert.rejects(client.readResource({ uri: uri + "?secret=1" }));
    assert.equal((await read()).state, "quiet");
    if (version === "2026-07-28") {
      const h = await client.listen(
        { resourceSubscriptions: [uri] },
        { timeout: 3000 },
      );
      assert(h.honoredFilter.resourceSubscriptions.includes(uri));
    } else await client.subscribeResource({ uri });

    const start = Date.now();
    run(["signal-demo", d]);
    await changed(1);
    const candidate = await read();
    const lagMs = Date.now() - candidate.atMs;
    assert.equal(candidate.state, "candidate");
    assert(
      candidate.atMs >= start && candidate.untilMs - candidate.atMs <= 2000,
    );
    await changed(2);
    assert.equal((await read()).state, "quiet");
    fs.writeFileSync(
      file,
      JSON.stringify({
        ...candidate,
        untilMs: Date.now() + 10000,
        sku: "SECRET",
      }),
      { mode: 0o600 },
    );
    await wait(250);
    assert.equal(updates, 2);
    assert.deepEqual(await read(), { state: "quiet" });
    return { version, updates, lagMs };
  } finally {
    await client.close();
    fs.rmSync(d, { recursive: true, force: true });
  }
}
Promise.all(["2025-11-25", "2026-07-28"].map(one))
  .then((results) => console.log(JSON.stringify({ sdk, results })))
  .catch((e) => {
    console.error(e);
    process.exit(1);
  });
