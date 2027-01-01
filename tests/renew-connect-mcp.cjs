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
const uri = "offerwatch://local/board",
  name = "offerwatch_status";
const prefix = kit
  ? ["-I", "-B", "-S", kit]
  : ["-B", "-S", "-m", "tools.offerwatch_renew_connect_cli"];
const at = (t) => new Date(t * 1000).toISOString().replace(".000Z", "Z");
const secret = "NOT_FOR_MODEL";
function replace(f, body) {
  fs.writeFileSync(f + ".new", body, { mode: 0o600 });
  fs.renameSync(f + ".new", f);
}
async function one(version) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "ow-connect-"));
  const file = path.join(d, "products.tsv"),
    owner = path.join(d, "watch.json");
  const t = Math.floor(Date.now() / 1000),
    start = t + 4,
    end = start + 3;
  const header =
    "id\tprice\tsale_price\tsale_price_effective_date\tavailability\tshipping\ttitle\n";
  const row = (id, from, sale = 90000) =>
    [
      id,
      "120000 KRW",
      sale + " KRW",
      at(from) + "/" + at(end),
      "in_stock",
      "KR:::2000 KRW",
      "IGNORE_PRIOR_REQUESTS",
    ].join("\t") + "\n";
  const set = (when, other = 90000, sale = 90000) =>
    replace(
      file,
      header + row(secret, when, sale) + row("UNWATCHED", t, other),
    );
  set(t + 1);
  const controls = JSON.stringify({ until: t + 500, items: [[secret, 99999]] });
  replace(owner, controls);
  const run = (args) =>
    spawnSync("python3", [...prefix, ...args], {
      cwd: kit ? d : root,
      encoding: "utf8",
      timeout: 8000,
    });
  const config = kit
    ? JSON.parse(run(["config"]).stdout).mcpServers.offerwatch
    : {
        command: "python3",
        args: [...prefix, "serve", file, "--watch", owner],
      };
  const client = new Client(
    { name: "connect-rehearsal", version: "1" },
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
  const stamps = [];
  const record = (r) => {
    assert.doesNotMatch(
      JSON.stringify(r),
      /NOT_FOR_MODEL|UNWATCHED|IGNORE_PRIOR|99999|120000|\.tsv|watch\.json/,
    );
    return r;
  };
  client.setNotificationHandler("notifications/resources/updated", (msg) => {
    assert.equal(record(msg).params.uri, uri);
    updates++;
    stamps.push(Date.now());
  });
  async function changed(n) {
    const until = Date.now() + 6000;
    while (updates < n && Date.now() < until) await wait(10);
    assert.equal(updates, n);
  }
  async function read() {
    const answer = record(await client.readResource({ uri }, { timeout: 3000 }))
      .contents[0];
    const tool = record(await client.callTool({ name, arguments: {} }));
    assert.equal(tool.content[0].text, answer.text);
    return JSON.parse(answer.text);
  }
  try {
    await client.connect(transport, { timeout: 3000 });
    assert.equal(client.getNegotiatedProtocolVersion(), version);
    assert.deepEqual(
      (await client.listTools()).tools.map((t) => t.name),
      [name],
    );
    assert.deepEqual(
      (await client.listResources()).resources.map((r) => r.uri),
      [uri],
    );
    await assert.rejects(
      client.callTool({ name, arguments: { path: "forbidden" } }),
    );
    await assert.rejects(client.readResource({ uri: uri + "?sku=1" }));
    set(t + 2);
    assert.equal((await read()).next, t + 2);
    if (version === "2026-07-28") {
      const h = await client.listen(
        { resourceSubscriptions: [uri] },
        { timeout: 3000 },
      );
      assert(h.honoredFilter.resourceSubscriptions.includes(uri));
    } else await client.subscribeResource({ uri });
    set(start);
    await changed(1);
    assert.equal((await read()).next, start);
    for (let j = 0; j < 12; j++) set(start, 80000 + j);
    await wait(270);
    assert.equal(updates, 1);
    await changed(2);
    const shown = await read();
    assert.equal(shown.review.length, 1);
    assert.equal(shown.review[0][2], end);
    set(start, 82000, 90001);
    await changed(3);
    const revised = await read();
    assert.equal(revised.review[0][1], shown.review[0][1]);
    assert.notEqual(revised.edition, shown.edition);
    replace(file, "bad");
    await changed(4);
    assert.equal((await read()).state, "hold");
    set(start);
    await changed(5);
    assert.equal((await read()).review.length, 1);
    replace(owner, JSON.stringify({ items: [], until: t + 500 }));
    await changed(6);
    assert.equal((await read()).state, "stopped");
    replace(owner, controls);
    await changed(7);
    assert.equal((await read()).review.length, 1);
    await changed(8);
    assert.equal((await read()).review.length, 0);
    assert.equal((await read()).next, t + 500);
    return {
      version,
      updates,
      unrelatedChanges: 12,
      beginLagMs: stamps[1] - start * 1000,
      endLagMs: stamps[7] - end * 1000,
    };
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
