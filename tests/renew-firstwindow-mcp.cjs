"use strict";
// Local stdio only. With an argument, exercise the trusted FirstWindow ZIP directly.
const assert = require("node:assert/strict");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const fs = require("node:fs");
const { createRequire } = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const root = path.resolve(__dirname, "..");
const installed = path.resolve(
  process.env.OW_MCP_DIR || path.join(root, "artifacts/mcp"),
);
const load = createRequire(path.join(installed, "package.json"));
const sdk = JSON.parse(
  fs.readFileSync(
    path.join(
      installed,
      "node_modules/@modelcontextprotocol/client/package.json",
    ),
  ),
).version;
assert.equal(sdk, "2.6.0");
const { Client } = load("@modelcontextprotocol/client");
const { StdioClientTransport } = load("@modelcontextprotocol/client/stdio");
const zip = process.argv[2] ? path.resolve(process.argv[2]) : null;
const python = process.env.RENEW_PYTHON || "python3";
const flags = ["-I", "-B", "-S"];
const bootstrap = "import sys; sys.path.insert(0,sys.argv.pop(1))";
const source =
  bootstrap +
  "; from tools import offerwatch_renew_firstwindow_mcp as m; sys.exit(m.main())";
const fixture =
  bootstrap +
  `
import json
from tools import offerwatch_renew_firstwindow_signal as s
doc=s.app.sample()
series=[s.publish(doc)]
for fee in [5001,5000]:
    i,at,price,_,until=doc["rows"][-1]
    doc["rows"].append([i+1,at,price,fee,until])
    series.append(s.publish(doc))
print(json.dumps(series))
`;
const execute = promisify(execFile);
const uri = "offerwatch://local/board";
const opts = { timeout: 5000 };

async function exercise(version, home, hints) {
  const file = path.join(home, "public.json");
  const modern = version === "2026-07-28";
  const events = [];
  function publish(value) {
    fs.writeFileSync(file + ".new", JSON.stringify(value), {
      flag: "wx",
      mode: 0o600,
    });
    fs.renameSync(file + ".new", file);
  }
  async function session(work) {
    const client = new Client(
      { name: "firstwindow-reader", version: "1" },
      { versionNegotiation: { mode: modern ? { pin: version } : "legacy" } },
    );
    client.setNotificationHandler(
      "notifications/resources/updated",
      ({ params }) => events.push(params.uri),
    );
    const args = zip ? [zip, "mcp", file] : ["-c", source, root, file];
    const transport = new StdioClientTransport({
      command: python,
      args: [...flags, ...args],
      cwd: home,
      env: {},
    });
    try {
      await client.connect(transport, opts);
      assert.equal(client.getNegotiatedProtocolVersion(), version);
      assert.equal(client.getServerCapabilities().resources.subscribe, true);
      const { resources } = await client.listResources({}, opts);
      assert.deepEqual(
        resources.map((r) => r.uri),
        [uri],
      );
      if (modern) {
        const filter = { resourceSubscriptions: [uri] };
        const handle = await client.listen(filter, opts);
        assert.deepEqual(handle.honoredFilter, filter);
      } else await client.subscribeResource({ uri }, opts);
      return await work(client);
    } finally {
      await client.close();
    }
  }
  async function read(client, i) {
    const { contents } = await client.readResource({ uri }, opts);
    assert.equal(contents.length, 1);
    assert.equal(contents[0].uri, uri);
    assert.equal(contents[0].mimeType, "application/json");
    const value = JSON.parse(contents[0].text);
    assert.deepEqual(value, hints[i]);
    assert.deepEqual(Object.keys(value).sort(), [
      "currency",
      "ends",
      "now",
      "recent",
      "sku",
    ]);
    return value.now[0];
  }
  publish(hints[0]);
  const before = await session((c) => read(c, 0));
  publish(hints[1]); // No subscriber while disconnected.
  return session(async (client) => {
    // Subscribe first, read immediately after the acknowledgment.
    const resumed = await read(client, 1);
    assert.equal(resumed, before + 1);
    await delay(230);
    assert.deepEqual(events, []);
    const replayedEvents = events.length;
    publish({ ...hints[2], cart: {}, limit: 99999 });
    await assert.rejects(
      client.readResource({ uri }, opts),
      (e) => e.code === -32603 && !String(e).includes("99999"),
    );
    await delay(230);
    assert.deepEqual(events, []);
    publish(hints[2]);
    const deadline = Date.now() + 4000;
    while (events.length === 0 && Date.now() < deadline) await delay(15);
    assert.deepEqual(events, [uri]);
    const next = await read(client, 2);
    assert.equal(next, resumed + 1);
    publish(hints[2]);
    await delay(230);
    assert.deepEqual(events, [uri]);
    return {
      version,
      before,
      resumed,
      replayedEvents,
      next,
      liveEvents: events.length,
      privateRejected: true,
    };
  });
}

(async () => {
  const raw = await execute(
    python,
    [...flags, "-c", fixture, zip || root],
    opts,
  );
  const hints = JSON.parse(raw.stdout);
  const cases = [];
  for (const version of ["2025-11-25", "2026-07-28"]) {
    const home = fs.realpathSync(
      fs.mkdtempSync(path.join(os.tmpdir(), "ow-window-")),
    );
    try {
      cases.push(await exercise(version, home, hints));
    } finally {
      fs.rmSync(home, { recursive: true, force: true });
    }
  }
  console.log(JSON.stringify({ sdk, cases }));
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
